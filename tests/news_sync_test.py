import hashlib
import sqlite3
from contextlib import closing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.pipelines.news.discovery import sync_live as sync
from backend.pipelines.news.discovery.publish_roster import encode, install, receipt, read, publish
from infra.news.snapshot import snapshot
from infra.news.preflight import leases


class LiveRosterTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)/"pending"
        self.target = Path(tmp.name)/"receiver"
        self.live = "catalog-20261221T000001Z"
        self.ids = ["Q1","Q2","Q3"]
        self.responses = {}
        self.update()
        self.transport = self.mock("receiver", self.receive)
        self.fetch = self.mock("fetch", self.responses.__getitem__)
        self.screen = self.mock("screen", self.result)

    def mock(self, name, fn):
        obj = patch.object(sync, name, side_effect=fn)
        self.addCleanup(obj.stop)
        return obj.start()

    def update(self):
        folder = "/data/"+self.live
        path = folder+"/ranking.json"
        top = [{"id":qid,"names":{"en":"Published College", "zh":"示范大学"}} for qid in self.ids[:2]]
        raw = encode({"release":self.live, "universities":top})
        self.selection = {"qualityPassedCount":3, "limit":2, "ruleVersion":"higher-education-v2"}
        self.responses["/zh/"] = path.encode()
        self.responses[path] = raw
        self.responses[folder+"/manifest.json"] = encode({
            "release":self.live, "selection":self.selection, "universityCount":2, "sourceSnapshot":"20251201",
            "files":[{"path":path,"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()}]})

    def result(self, snapshot):
        return {"news":{"sourceSnapshot":snapshot,"ruleVersion":"higher-education-v2",
                        "universities":[{"id":q, "names":{"en":"College","zh":"示范大学"},
                                         "countryCode":"US","website":"https://example.edu"} for q in self.ids]},
                "audit":{"sourceSnapshot":snapshot, "selection":self.selection, "selectedIds":self.ids[:2],
                         "qualityFailures":[], "admissionDecisions":[{"id":q,"status":"eligible"} for q in self.ids]}}

    def receive(self, data=None):
        if data is not None:
            install(self.target, data)
        return receipt(self.target)

    def apply(self):
        return sync.reconcile(apply=True,cache=self.cache)[0]

    def test_dry_run_and_local_publish_never_call_receiver_even_with_old_env(self):
        with patch.dict(os.environ, NEWS_SYNC_227="1"):
            self.assertEqual(sync.reconcile(cache=self.cache)[0],"checked")
            self.assertFalse(self.cache.exists())
            self.transport.assert_not_called()
            with patch("backend.pipelines.news.discovery.publish_roster.subprocess.run") as remote:
                result = self.result("20251201")
                manifest,ranking = sync.published(self.live)
                roster = sync.assemble(self.live,manifest,ranking,dict(result["audit"],release=self.live),result["news"])
                publish(roster,self.cache)
                remote.assert_not_called()

    def test_failed_send_replays_original_bytes_then_version_change_adds_and_exits(self):
        self.transport.side_effect = [None, TimeoutError()]
        with self.assertRaises(TimeoutError):
            self.apply()
        pending = (self.cache/"roster.json").read_bytes()
        self.assertIsNone(receipt(self.target))
        self.transport.side_effect = self.receive
        self.screen.side_effect = AssertionError("retry touched 229")
        self.assertEqual(self.apply(),"confirmed")
        self.assertEqual((self.target/"roster.json").read_bytes(),pending)
        self.assertEqual(self.apply(),"current")
        self.screen.side_effect = self.result
        old = self.live
        self.live = "catalog-20261222T000002Z"
        self.ids = ["Q1","Q2","Q4"]
        self.update()
        self.assertEqual(self.apply(),"confirmed")
        self.assertEqual([x["id"] for x in read(self.target/"roster.json")["universities"]],self.ids)
        self.assertEqual(read(self.target/"roster.previous.json")["release"],old)
        self.live = old
        self.update()
        with self.assertRaisesRegex(ValueError,"older"):
            self.apply()
        self.assertNotEqual(receipt(self.target)["release"],old)

    def test_lost_ack_does_not_duplicate_delivery(self):
        def lost(data=None):
            result = self.receive(data)
            if data:
                raise TimeoutError()
            return result
        self.transport.side_effect = lost
        with self.assertRaises(TimeoutError):
            self.apply()
        self.assertEqual(self.apply(),"current")
        self.assertEqual(self.screen.call_count,1)
        self.assertEqual(sum(bool(call.args) for call in self.transport.call_args_list),1)

    def test_broken_transfer_files_are_recovered_without_resetting_previous(self):
        self.apply()
        before = (self.target/"roster.previous.json").read_bytes()
        (self.target/"roster.json").write_bytes(b"")
        (self.cache/"roster.json").write_bytes(b"bad")
        self.assertEqual(self.apply(),"confirmed")
        self.assertEqual((self.target/"roster.json").read_bytes(),before)
        self.assertEqual((self.target/"roster.previous.json").read_bytes(),before)

    def test_wal_backups_restore_independently_without_touching_shared_slots(self):
        self.apply()
        backup = self.cache/"backup"
        restored = self.cache/"restore"
        with closing(sqlite3.connect(self.target/"news.sqlite")) as news, \
                closing(sqlite3.connect(self.target/"discovery.sqlite")) as discovery, \
                closing(sqlite3.connect(self.target/"inference.sqlite")) as slots:
            news.executescript("PRAGMA journal_mode=WAL; CREATE TABLE news(title); INSERT INTO news VALUES('before');")
            discovery.executescript("""PRAGMA journal_mode=WAL; CREATE TABLE discovery(data);
                INSERT INTO discovery VALUES('{"leaseUntil":120,"nextRetry":140}');""")
            slots.executescript("CREATE TABLE slots(kind,expires); INSERT INTO slots VALUES('title',120),('vision',500);")
            self.assertEqual(leases(self.target,100),(1,1))
            self.assertEqual(leases(self.target,130),(0,0))
            snapshot(self.target,backup)
            news.executescript("INSERT INTO news VALUES('after');")
            self.assertEqual(news.execute("SELECT count(*) FROM news").fetchone(),(2,))
            with self.assertRaises(FileExistsError):
                snapshot(backup,self.target)
            snapshot(backup,restored)
        with closing(sqlite3.connect(restored/"news.sqlite")) as news:
            self.assertEqual(news.execute("SELECT * FROM news").fetchall(),[("before",)])
        with closing(sqlite3.connect(restored/"discovery.sqlite")) as db:
            self.assertEqual(db.execute("SELECT json_extract(data,'$.nextRetry') FROM discovery").fetchone(),(140,))
        self.assertFalse((restored/"inference.sqlite").exists())
        self.assertEqual(receipt(restored),receipt(self.target))

    def test_missing_mixed_tampered_and_changing_catalog_never_reach_install(self):
        for bad in (b"",b"/data/catalog-20260101T000001Z/ranking.json "+self.responses["/zh/"]):
            self.responses["/zh/"] = bad
            with self.assertRaises(ValueError):
                self.apply()
        self.update()
        self.responses["/data/"+self.live+"/ranking.json"] += b" "
        with self.assertRaises(ValueError):
            self.apply()
        self.update()
        self.ids.reverse()
        with self.assertRaises(ValueError):
            self.apply()
        self.ids.reverse()
        with patch.object(sync,"live_release",side_effect=[self.live,"catalog-20261222T000003Z"]):
            with self.assertRaisesRegex(ValueError,"changed"):
                self.apply()
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
