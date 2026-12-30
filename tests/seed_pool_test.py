import gzip
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.pipelines.wiki.global_rank import lifecycle, pool_dispatch
from backend.pipelines.wiki.global_rank.pool_dispatch import claim_pool_job, next_pool_job, pool_backlog
from backend.ranking.rosters import bind, monitor, roster_client as rc


def release(root, universe, periods):
    files = {"lifecycle.json": json.dumps(dict(base=min(periods), ids=rc.membership(universe), rows=[])).encode()}
    seeds = {}
    for day, qids in periods.items():
        name = f"university_seeds/{day}.jsonl.gz"
        rows = [dict(qid=q, title=q, aliases=[q], pool="main", country="US", hasWikipedia=True) for q in qids]
        files[name] = gzip.compress(b"\n".join(json.dumps(row).encode() for row in rows), mtime=0)
        seeds[day] = dict(file=name, count=len(rows), site=len(rows), pools={"main": len(rows)},
                          qidDigest=rc.membership(qids))
    manifest = dict(schema="unirank-rosters-v1", scope="university_seeds", pins={},
                    university_universe=dict(count=len(universe), qidDigest=rc.membership(universe)),
                    university_seeds=seeds, files={k: rc.digest(v) for k, v in files.items()})
    raw = json.dumps(manifest).encode()
    path = root / "releases" / rc.digest(raw)
    (path / "university_seeds").mkdir(parents=True)
    for name, body in files.items():
        (path / name).write_bytes(body)
    (path / "manifest.json").write_bytes(raw)
    (root / "current").symlink_to(path)


class PoolFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = c = sqlite3.connect(":memory:")
        self.addCleanup(c.close)
        c.executescript("""
            CREATE TABLE jobs(qid TEXT PRIMARY KEY,seq INTEGER UNIQUE,pool TEXT DEFAULT 'main',
                site INTEGER DEFAULT 1,state TEXT,reason TEXT,origin TEXT,at INTEGER,next INTEGER DEFAULT 0,
                attempts INTEGER DEFAULT 0,artifact TEXT,name TEXT,fields INTEGER);
            CREATE TABLE inputs(qid TEXT PRIMARY KEY,body TEXT);
            CREATE TABLE control(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE calls(qid,fp,kind,status,started,ended,input,output);
            CREATE TABLE history(qid,path);
            CREATE TABLE events(qid,at,state,reason);
            INSERT INTO calls VALUES('Q3','fp','extract','done',1,2,3,4);
            INSERT INTO history VALUES('Q3','old/path');
        """)
        lifecycle.make_schema(c)
        c.execute("INSERT INTO life133_meta VALUES('frozen', " + lifecycle.TODAY + ")")
        c.execute("INSERT INTO life133_plan VALUES('Q5','2000-01-01','review','frozen')")
        states = ["queued", "queued", "value", "empty", "held", "failed", "no_page", "failed",
                  "queued", "queued", "queued", "queued"]
        ids = [f"Q{i}" for i in range(1, len(states) + 1)]
        for i, (q, state) in enumerate(zip(ids, states), 1):
            c.execute("INSERT INTO jobs(qid,seq,site,state,reason,artifact) VALUES(?,?,?,?,?,?)",
                      (q, i, int(i != 1), state, "timeout" if i == 6 else "", f"/old/{q}"))
            body = dict(qid=q, links={"en": q}, prior=False, claims=[])
            c.execute("INSERT INTO inputs VALUES(?,?)", (q, json.dumps(body)))
        c.commit()
        self.members = ids[2:][::-1]
        release(self.root, ids, {"2026-12-31": self.members, "2027-03-01": self.members[1:]})
        self.bundle = rc.read_bundle(self.root, "2026-12-31")
        c.execute("BEGIN IMMEDIATE")

    def snapshot(self):
        return {table: self.db.execute("SELECT * FROM " + table).fetchall()
                for table in ("jobs", "inputs", "calls", "history", "life133_plan", "life133_meta")}


class SeedPoolTests(PoolFixture):
    def test_migrate_exact_legacy_schema_preserves_history_and_crosses_periods(self):
        c = self.db
        for sql in bind.LEGACY_DDL.values():
            c.execute(sql)
        self.assertEqual(c.execute("SELECT qid FROM university_seeds WHERE site=0").fetchall(), [("Q1",)])
        before = self.snapshot()
        self.assertTrue(bind.bind(c, self.bundle))
        self.assertFalse(bind.bind(c, self.bundle))
        for name, sql in bind.DDL.items():
            self.assertEqual(c.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone(), (sql,))
        self.assertEqual(bind.check_views(c, self.bundle), 10)
        self.assertEqual([q for q, in c.execute("SELECT qid FROM university_seeds ORDER BY seq")], self.members)
        self.assertEqual(bind.sync_pool(c, self.bundle, "2027-03-01"), 9)
        later = rc.read_bundle(self.root, "2027-03-01")
        self.assertEqual(bind.check_views(c, later), 9)
        with self.assertRaisesRegex(ValueError, "membership"):
            bind.pool_progress(c, self.bundle)
        self.assertEqual(before, self.snapshot())
        lifecycle.audit(c, "frozen")
        for q in ("Q1", "Q2", "Q12"):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "not an active"):
                c.execute("UPDATE jobs SET state='running' WHERE qid=?", (q,))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "life133"):
            c.execute("UPDATE jobs SET state='running' WHERE qid='Q5'")

    def test_transaction_unknown_schema_and_failed_sync(self):
        c = self.db
        c.rollback()
        with self.assertRaisesRegex(ValueError, "transaction"):
            bind.install_pool_schema(c, self.bundle)
        c.execute("BEGIN")
        c.execute("CREATE VIEW university_seeds AS SELECT * FROM jobs")
        with self.assertRaisesRegex(ValueError, "schema"):
            bind.install_pool_schema(c, self.bundle)
        self.assertEqual(c.execute("SELECT count(*) FROM university_seeds").fetchone(), (12,))
        c.rollback()
        c.execute("BEGIN")
        bind.install_pool_schema(c, self.bundle, "2027-03-01")
        c.execute("UPDATE jobs SET site=0 WHERE qid='Q12'")
        with self.assertRaisesRegex(ValueError, "university_seeds membership"):
            bind.sync_pool(c, self.bundle)
        self.assertEqual(bind.check_pool_views(c, self.bundle, "2027-03-01"), 9)
        c.execute("UPDATE unirank_seed_pool SET qid='Q2' WHERE qid='Q4'")
        with self.assertRaisesRegex(ValueError, "membership"):
            bind.pool_progress(c, self.bundle, "2027-03-01")

    def test_read_only_progress_and_explicit_retry_subset(self):
        c = self.db
        before = self.snapshot()
        bind.install_pool_schema(c, self.bundle)
        c.commit()
        c.execute("PRAGMA query_only=ON")
        self.assertEqual(bind.pool_progress(c, self.bundle), dict(
            count=10, completed=2, queued=4, outside_queued=2,
            by_state_reason={("value", ""): 1, ("empty", ""): 1, ("held", ""): 1, ("no_page", ""): 1,
                             ("failed", "timeout"): 1, ("failed", ""): 1, ("queued", ""): 4}))
        with patch.dict(os.environ, UNIRANK_ROSTER_ROOT=str(self.root / "shared"),
                        UNIRANK_SEED_BUNDLE=str(self.bundle[0]), STATUS_RANKING_QUEUE="queue.db"), \
             patch.object(rc, "day_now", return_value="2026-12-31"):
            status = monitor.ranking(10, lambda path: c, self.root, "active", lambda *a, **kw: {}, lambda *a: [])
        self.assertEqual((status["total"], status["backlog"], status["allTokens"]), (10, 4, 7))
        c.execute("PRAGMA query_only=OFF")
        c.execute("BEGIN IMMEDIATE")
        self.assertEqual(bind.requeue_pool(c), 0)
        self.assertEqual(bind.requeue_pool(c, include_failed=True), 0)
        self.assertEqual(bind.requeue_pool(c, retryable_reasons={"timeout"}), 0)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(bind.requeue_pool(c, include_failed=True, retryable_reasons={"timeout"}), 1)
        self.assertEqual(c.execute("SELECT qid FROM jobs WHERE reason='retry'").fetchall(), [("Q6",)])
        self.assertEqual(bind.pool_progress(c, self.bundle)["completed"], 2)


class PoolDispatchTests(PoolFixture):
    def setUp(self):
        super().setUp()
        bind.install_pool_schema(self.db, self.bundle)

    def test_standalone_dispatch_needs_only_stdlib(self):
        subprocess.run([sys.executable, "-I", "-S", pool_dispatch.__file__], cwd=self.root, check=True)

    def test_due_order_blocks_and_stale_claims(self):
        c = self.db
        c.execute("UPDATE jobs SET next=100 WHERE qid='Q9'")
        self.assertEqual(next_pool_job(c, 99), ("Q10", 0))
        c.execute("INSERT INTO life133_plan VALUES('Q10','2000-01-01','exclude','blocked')")
        self.assertIsNone(claim_pool_job(c, "Q10", 99))
        self.assertIsNone(claim_pool_job(c, "Q9", 99))
        self.assertIsNone(claim_pool_job(c, "Q2", 99))
        self.assertEqual(next_pool_job(c, 99), ("Q11", 0))
        self.assertEqual(pool_backlog(c), 3)
        self.assertEqual(next_pool_job(c, 100), ("Q9", 0))
        self.assertEqual(claim_pool_job(c, "Q9", 100)["qid"], "Q9")
        self.assertIsNone(claim_pool_job(c, "Q9", 100))
        self.assertEqual(c.execute("SELECT state,attempts,at FROM jobs WHERE qid='Q9'").fetchone(),
                         ("running", 1, 100))
        bind.sync_pool(c, self.bundle, "2027-03-01")
        self.assertIsNone(claim_pool_job(c, "Q12", 100))
        self.assertEqual(pool_backlog(c), 1)

    def test_bad_inputs_and_trigger_do_not_stall(self):
        c = self.db
        c.execute("UPDATE inputs SET body=? WHERE qid='Q9'", (json.dumps(dict(qid="Q9", links={}, prior=False)),))
        c.execute("UPDATE inputs SET body=? WHERE qid='Q10'", (json.dumps(dict(qid="Q10", links={"en":"x"}, prior=True)),))
        c.execute("""CREATE TRIGGER reject BEFORE UPDATE ON jobs WHEN new.qid='Q11' AND new.state='running'
                     BEGIN SELECT RAISE(ABORT,'refused'); END""")
        for q in ("Q9", "Q10", "Q11"):
            self.assertEqual(next_pool_job(c, 0), (q, 0))
            self.assertIsNone(claim_pool_job(c, q, 0))
        self.assertEqual(c.execute("SELECT qid,reason FROM jobs WHERE state='held' AND seq>=9 ORDER BY seq").fetchall(),
                         [("Q9", "seed_pool_scope_hold"), ("Q10", "seed_pool_scope_hold"),
                          ("Q11", "seed_pool_claim_hold")])
        self.assertEqual(claim_pool_job(c, "Q12", 0)["qid"], "Q12")
        self.assertIsNone(next_pool_job(c, 0))
        self.assertEqual(pool_backlog(c), 0)
        lifecycle.audit(c, "frozen")
