import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from backend.harness import accounting
from backend.status import alumni, collect, metrics, serve
from infra.exchange.status import accept_status, freeze_status, status_receiver


class Alumni(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "progress.jsonl"
        self.database = self.root / "events.db"
        self.db = sqlite3.connect(self.database)
        self.addCleanup(self.db.close)
        self.enterContext(patch.dict(os.environ, STATUS_ENABLED="0", STATUS_DB=str(self.database)))
        self.row = dict(live=True, run="private-run", start=57000, at=57599, target=4,
                        source="publish", seq=1, stage="publish", state="running", counts={})

    def write(self, **kw):
        alumni.append(self.path, **(self.row | kw))

    def project(self, now):
        with self.db:
            alumni.ingest(self.path, self.db)
        snapshot = dict(workflows={}, alumni=dict(at=now, **collect.module("alumni", now)))
        alumni.attach(snapshot, now, self.database, collect.readonly)
        target = self.root / "snapshot.json"
        collect.save_snapshot(target, snapshot, {})
        return serve.response(target, now)

    def test_current_outcomes_replay_requeue_and_next_batch(self):
        self.write(source="data", stage="rank", state="done", counts=dict(pools=4, candidates=40, unique=23))
        self.write(source="agent", stage="review", state="done", counts=dict(claimed=20, checked=15))
        self.write(school="Q123456", result="published", people=16, change="added")
        self.write(seq=3, school="Q2", result="empty")
        self.write(seq=2, school="Q2", result="deferred")
        self.write(seq=4, school="Q3", result="failed")
        self.write(seq=5, school="Q4", result="published", people=1, change="updated")
        self.write(seq=6, state="done", version="a"*64)
        before = self.project(57599)
        self.assertEqual(self.project(57599), before)
        flow = before["workflows"]["alumni"]
        self.assertEqual([flow[k] for k in ("completed","published","empty","deferred","failed","people")],
                         [4,2,1,0,1,17])
        self.assertEqual((flow["full"],flow["partial"],flow["offline"]["unique"],flow["checked"]), (1,1,23,15))
        self.assertEqual(before["data"]["alumni"]["tasks"], 3)
        self.assertEqual(before["data"]["alumni"]["added"], 1)
        self.assertEqual(before["data"]["alumni"]["updated"], 1)
        for private in ("private-run", "Q123456", "a"*64):
            self.assertNotIn(private, json.dumps(before))
        after = self.project(57900)
        self.assertEqual(after["data"]["alumni"]["tasks"], 0)
        self.assertEqual(after["data"]["alumni"]["state"], "ok")
        self.assertEqual(after["workflows"]["alumni"]["completed"], 4)
        self.write(seq=7, at=57900, school="Q2", result="pending")
        self.write(seq=8, at=57901, school="Q4", result="withdrawn", stage="withdraw")
        flow = self.project(57901)["workflows"]["alumni"]
        self.assertEqual((flow["withdrawn"],flow["published"],flow["completed"]), (1,1,2))
        self.write(run="next", start=58000, at=58001, target=2, active=1, backlog=1)
        self.write(seq=9, at=58002, state="waiting", reason="receipt")
        flow = self.project(58002)["workflows"]["alumni"]
        self.assertEqual((flow["total"], flow["completed"], flow["lastPublish"]), (2,0,57599))
        self.assertEqual(self.project(58122)["workflows"]["alumni"]["state"], "interrupted")
        self.write(run="next", start=58000, at=58123, target=2, seq=2, state="waiting", reason="budget")
        self.assertEqual(self.project(58500)["workflows"]["alumni"]["state"], "waiting")

    def test_offline_roster_and_live_review_have_distinct_denominators(self):
        self.write(source="data", stage="rank", target=30, counts=dict(pools=24, official=12))
        scan = self.project(57599)["workflows"]["alumni"]
        self.assertEqual((scan["completed"],scan["total"],scan["official"]), (24,30,12))
        self.assertNotIn("published",scan)
        self.write(source="agent",stage="review",run="pilot",start=57600,at=57601,
                   counts=dict(claimed=11,checked=8,pending=3))
        view = self.project(57601)["workflows"]["alumni"]
        self.assertEqual((view["completed"],view["total"],view["pending"]), (0,4,3))
        self.assertEqual(view["offline"]["total"],30)
        self.assertNotIn("official",view)
        for active, state in [(0,"down"), (1,"ok")]:
            row = dict(at=57601,heartbeat=57601,active=active)
            self.assertEqual(serve.project("alumni-storage",row,57601)["state"],state)

    def test_rejections_and_isolated_preview(self):
        for changes in [dict(detail="private"), dict(at=10**11), dict(counts={"pools":1}),
                        dict(counts={"withdrawn":True}), dict(target=0), dict(seq=-1),
                        dict(school="Q1", result="published", people=17), dict(version="private")]:
            with self.assertRaises((KeyError, ValueError)):
                self.write(**changes)
        self.write(live=False)
        with self.assertRaises(ValueError):
            alumni.ingest(self.path, self.db)
        with self.assertRaises(ValueError):
            alumni.ingest(self.path, self.db, preview=True)
        memory = sqlite3.connect(":memory:")
        self.addCleanup(memory.close)
        self.assertEqual(alumni.ingest(self.path, memory, preview=True), 1)
        self.path.write_text("")
        self.write()
        self.write(state="failed")
        with self.assertRaises(ValueError), self.db:
            alumni.ingest(self.path, self.db)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)

    def test_exchange_replay_and_metered_usage(self):
        sender, receiver = self.root / "sender", self.root / "receiver"
        outbox, sealed = sender / "outbox", receiver / "sealed"
        pending = outbox / "pending"
        pending.mkdir(parents=True)
        self.write(source="agent", stage="vision", counts=dict(costMicros=123456, tokens=14),
                   active=1, backlog=2)

        def enqueue(item):
            path = pending / "alumni.{kind}.{id}.json".format(**item)
            path.write_bytes((json.dumps(item, separators=(",",":"))+"\n").encode())
            return True

        alumni.ingest(self.path, enqueue=enqueue)
        module = accounting.USAGE_MODULES["alumni"]
        self.db.execute("CREATE TABLE outbox(id TEXT PRIMARY KEY, payload TEXT)")
        accounting.queue_usage(self.db, module, "private-id",
                               dict(finished="1970-01-01T15:59:59+00:00",bill=dict(input=11,output=3,quota=49)))
        enqueue(json.loads(self.db.execute("SELECT payload FROM outbox").fetchone()[0]))
        self.db.commit()
        batch = freeze_status(sender, outbox, module, first=1, last=1, version="batch-1",
                              withdrawal=0, commit="1"*40, upstream="2"*64, created="2025-01-02T00:00:01+08:00")
        status_receiver(receiver, sealed, module).initialize("collector")
        shutil.copytree(sender / "exchange/outgoing" / batch.id, receiver / "exchange/incoming" / batch.id)
        for _ in range(2):
            accept_status(receiver, sealed, module, batch.id, 1, self.database)
        flow = self.project(57599)["workflows"]["alumni"]
        self.assertEqual((flow["quota24h"],flow["tokens24h"],flow["tokens"],flow["costMicros"]), (49,14,14,123456))
        daily = self.project(57599)["data"]["alumni"]
        self.assertEqual((daily["tokens"],daily["active"],daily["backlog"]), (14,1,2))
        self.assertNotIn("private", str(self.db.execute("SELECT data FROM events").fetchall()))
        self.assertIsNone(self.project(57600)["data"]["alumni"].get("tokens"))

    def test_invalid_snapshot_and_missing_database_are_isolated(self):
        view = dict(workflows={"wiki":{"state":"ok"}})
        alumni.attach(view, 58000, self.root / "missing", collect.readonly)
        self.assertEqual(view["workflows"], {"wiki":{"state":"ok"},"alumni":{"state":"missing"}})
        self.write()
        flow = self.project(57599)["workflows"]["alumni"]
        self.assertEqual(serve.alumni_response(dict(flow,completed=1),57599), {"state":"missing"})
        public = serve.alumni_response(dict(flow, private="x", reason="unsafe", version="bad"),57599)
        self.assertEqual(public,flow)
