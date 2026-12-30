import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from backend.pipelines.wiki.global_rank import engine, lifecycle, seed, worker
from backend.ranking.rosters import bind, roster_client as rc
from seed_pool_test import PoolFixture, release


class WorkerTests(PoolFixture):
    def test_startup_installs_and_syncs_only_the_dedicated_pool(self):
        c = self.db
        with self.assertRaisesRegex(ValueError, "idle connection"):
            worker.initialize_pool(c)
        self.assertTrue(c.in_transaction)
        c.commit()
        before = self.snapshot()
        for source, day, count in ((self.root, "2026-12-31", 10), (self.bundle[0], "2027-03-01", 9)):
            with patch.dict(os.environ, UNIRANK_SEED_BUNDLE=str(source),
                            UNIRANK_ROSTER_ROOT=str(self.root / "shared")), patch.object(rc, "day_now", return_value=day):
                worker.initialize_pool(c)
                self.assertFalse(c.in_transaction)
                self.assertEqual(bind.check_views(c, rc.read_seed_bundle()), count)
                self.assertEqual(self.snapshot(), before)
        with patch.dict(os.environ, UNIRANK_ROSTER_ROOT=str(self.root)), \
             patch.object(rc, "day_now", return_value="2026-12-31"):
            os.environ.pop("UNIRANK_SEED_BUNDLE", None)
            worker.initialize_pool(c)
            self.assertEqual(bind.check_views(c, self.bundle), 10)
        with c:
            c.execute("UPDATE jobs SET site=0 WHERE qid='Q3'")
        with patch.dict(os.environ, UNIRANK_SEED_BUNDLE=str(self.root)), \
             patch.object(rc, "day_now", return_value="2027-03-01"), self.assertRaisesRegex(ValueError, "membership"):
            worker.initialize_pool(c)
        self.assertFalse(c.in_transaction)
        self.assertEqual(c.execute("SELECT count(*) FROM unirank_seed_pool").fetchone(), (10,))

    def test_consume_skips_bad_inputs_and_finishes_with_outside_queue(self):
        c = self.db
        bind.install_pool_schema(c, self.bundle)
        c.execute("DELETE FROM inputs WHERE qid='Q9'")
        c.execute("UPDATE inputs SET body='{' WHERE qid='Q10'")
        c.execute("UPDATE jobs SET next=200 WHERE qid='Q12'")
        events = Mock()
        with patch.object(worker, "now", return_value=100), patch.object(worker, "load_ok", return_value=True), \
             patch.object(worker, "extract", return_value=3) as extract:
            worker.consume(c, self.root, True, events)
            extract.assert_called_once()
            self.assertEqual(extract.call_args.args[1]["qid"], "Q11")
            self.assertEqual(events.beat.call_args_list, [call(1, 1), call(0, 1)])
            with c:
                c.execute("BEGIN IMMEDIATE")
                bind.sync_pool(c, self.bundle, "2027-03-01")
            with patch.object(worker.time, "sleep", side_effect=AssertionError("outside pool")):
                worker.consume(c, self.root, False, events)
            extract.assert_called_once()
        self.assertEqual(worker.state(c, "mode"), "complete")
        events.beat.assert_called_with(0, 0)
        self.assertEqual(bind.pool_progress(c, self.bundle, "2027-03-01")["outside_queued"], 3)


class CachedQueueTests(unittest.TestCase):
    def test_full_size_synthetic_queue_replays_cached_evidence_after_rollover(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        ids = [f"Q{i}" for i in range(1, 41487)]
        release(root, ids, {"2026-12-31": ids[:26285], "2027-03-01": ids[:26284]})
        c = sqlite3.connect(root / "queue.db")
        self.addCleanup(c.close)
        seed.create_schema(c)
        lifecycle.make_schema(c)
        c.execute("INSERT INTO life133_meta VALUES('frozen', " + lifecycle.TODAY + ")")
        c.executemany("INSERT INTO jobs(qid,seq,pool,site,state) VALUES(?,?,'main',?,?)",
                      ((q, i, int(i <= 26285), "value" if i <= 15378 else "queued")
                       for i, q in enumerate(ids, 1)))
        q = ids[0]
        work = root / "work" / q
        cache = work / "cache/wikipedia/en"
        cache.mkdir(parents=True)
        fp = seed.fingerprint(q, {"en": 1}, "en", seed.EXT)
        dest = work / fp
        (dest / "candidates").mkdir(parents=True)
        doc = dict(qid=q, versions=seed.EXT, fingerprint=fp, revisions={"en": 1}, primary_language="en",
                   status="complete", validation={"ok": True}, resolved=True, tags=3)
        (work / "binding.json").write_text(seed.enc(doc))
        (dest / "run-meta.json").write_text(seed.enc(doc))
        page = dict(qid=q, language="en", revision_id=1, page_id=2, title="One", wikitext="One",
                    source="http-220-content-v2", body_sha256=seed.sha(b"One"))
        (cache / (seed.cache_key("en", "One", 1) + ".json")).write_text(seed.enc(page))
        evidence = dict(kind="Evidence", origin="wiki", language="en", revision_id=1, page_id=2,
                        locator="wikipedia/en/One/oldid/1", excerpt="One", sha256=page["body_sha256"])
        records = (seed.enc(evidence) + '\n{"kind":"Observation","value":1}\n').encode()
        (dest / "records.jsonl").write_bytes(records)
        (dest / "manifest.json").write_text(seed.enc(dict(records_sha256=seed.sha(records))))
        (dest / "candidates" / (q + ".json")).write_text('{"candidate_count":0}')
        (dest / "tag-records.jsonl").write_text((seed.enc(dict(qid=q)) + "\n") * 3)
        c.execute("INSERT INTO calls(qid,fp,kind,status,answer) VALUES(?,?,'facts','verified','{}')", (q, fp))
        bundle = rc.read_bundle(root, "2026-12-31")
        self.assertEqual(bind.install_pool_schema(c, bundle), 26285)
        self.assertEqual(bind.sync_pool(c, bundle, "2027-03-01"), 26284)
        progress = bind.pool_progress(c, bundle, "2027-03-01")
        self.assertEqual((progress["completed"], progress["outside_queued"]), (15378, 15202))
        lifecycle.audit(c, "frozen")
        with patch.object(engine, "Http220Adapter", side_effect=AssertionError("network")), \
             patch.object(engine.model, "local_call", side_effect=AssertionError("model")):
            self.assertEqual(engine.extract(c, {"qid": q}, root), 1)
        self.assertEqual(c.execute("SELECT count(*) FROM calls").fetchone(), (1,))
