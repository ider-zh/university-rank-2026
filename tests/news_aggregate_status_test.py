import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

if sys.platform == "win32":
    with patch.dict(sys.modules, fcntl=Mock(LOCK_EX=1, LOCK_NB=2, LOCK_UN=4)):
        from backend.pipelines.news.aggregate.status import sample
else:
    from backend.pipelines.news.aggregate.status import sample


class AggregateStatusTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = self.root / "status.sqlite"
        self.pilot = sqlite3.connect(self.root / "pilot.sqlite", isolation_level=None)
        self.addCleanup(self.pilot.close)
        self.pilot.executescript("""
            CREATE TABLE news(status);
            CREATE TABLE jobs(day,provider,qid,reason,at,phase);
            CREATE TABLE candidates(day,provider,qid,n,at,result);
            INSERT INTO jobs VALUES('2026-12-20','gdelt','Q1','temporary',100,'done');
            INSERT INTO candidates VALUES('2026-12-20','gdelt','Q2',0,100,'added');
        """)
        sample(self.root, self.store, 100)
        self.db = sqlite3.connect(self.store)
        self.addCleanup(self.db.close)

    def events(self, kind, field):
        rows = self.db.execute("SELECT data FROM events WHERE kind=? ORDER BY at", (kind,))
        return [json.loads(data)[field] for (data,) in rows]

    def test_replay_and_backlog_change(self):
        self.pilot.execute("INSERT INTO news VALUES('pending')")
        sample(self.root, self.store, 100)
        sample(self.root, self.store, 130)
        self.assertEqual(self.events("heartbeat", "backlog"), [0, 1])
        self.assertEqual(self.events("task", "ok"), [False])
        self.assertEqual(self.events("output", "at"), [100])

    def test_conflicting_task_preserves_first_result_and_other_events(self):
        self.pilot.execute("UPDATE jobs SET reason=NULL,at=101")
        self.pilot.execute("INSERT INTO jobs VALUES('2026-12-20','gdelt','Q3',NULL,102,'done')")
        with self.assertRaises(ValueError):
            sample(self.root, self.store, 102)
        self.assertEqual(self.events("task", "ok"), [False, True])
        self.assertEqual(self.events("heartbeat", "at"), [100, 102])
        self.assertIsNone(self.pilot.execute("SELECT reason FROM jobs WHERE qid='Q1'").fetchone()[0])

    def test_conflicting_output_time(self):
        self.pilot.execute("UPDATE candidates SET at=101")
        with self.assertRaises(ValueError):
            sample(self.root, self.store, 101)
        self.assertEqual(self.events("output", "at"), [100])
