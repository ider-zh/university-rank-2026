"""Item 119 uses the registered pipeline, including its rate-limited dry-run reporter."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from backend.status import metrics
from backend.pipelines.education.pipeline.programs import __main__ as job
from backend.pipelines.education.pipeline.programs.sources import BASE


class ProgramStatus(unittest.TestCase):
    def test_scope_replay_and_midnight(self):
        status = job.status
        db = sqlite3.connect(":memory:")
        batch = job.batch_id(BASE)
        before = 86400 - 8 * 3600 - 1
        one = status.aggregated_output(batch, "EARN_MDN_1YR", "added", 2, before)
        two = status.aggregated_output(batch, "EARN_MDN_1YR", "added", 2, before+1)
        self.assertNotEqual(one["id"], two["id"])
        for b in (batch, "us-edu-item105-ipeds", "us-edu-20261102", batch + "-v2"):
            event = status.task_event(b, "validate", True)
            self.assertEqual(metrics.record(db, event), 1)
            self.assertEqual(metrics.record(db, event), 0)
        self.assertEqual(metrics.record(db, one), 1)
        self.assertEqual(metrics.record(db, one), 0)
        self.assertEqual(metrics.record(db, {**one, "module": "wiki"}), 1)
        with self.assertRaises(ValueError):
            metrics.validate(dict(one, detail="x"), int(time.time()))
        db.close()

    def test_dry_receiver_and_unchanged_batch(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                os.environ, {"HOME": tmp, "USERPROFILE": tmp, "STATUS_ENABLED": "0",
                             "STATUS_DB": str(Path(tmp)/"events.db")}):
            home = Path(tmp)
            log = home / "events"
            reporter = job.status.Reporter(dry_run_path=log, min_interval=0)
            result = {}, [], dict(total=4, metrics={"x": {"rows": 4}, "empty": {"rows": 0}})
            with mock.patch.object(job, "write_batch", return_value=result), mock.patch.object(job, "validate"):
                self.assertEqual(job.execute(home, reporter), (4, True))
                self.assertEqual(job.execute(home, reporter), (4, False))
            events = [json.loads(x) for x in log.read_bytes().splitlines()]
            self.assertEqual(reporter.shipped, 0)
            self.assertEqual([e["count"] for e in events if e["kind"] == "output"], [4])
            tasks = [e["id"] for e in events if e["kind"] == "task"]
            self.assertEqual(len(tasks), 4)
            self.assertEqual(tasks[:2], tasks[2:])
            self.assertTrue(any(e.get("backlog") == 2 for e in events))
            for e in events:
                metrics.validate(e, int(time.time()))
                self.assertLessEqual(len(json.dumps(e).encode()), 1024)
            payload = json.dumps(next(e for e in events if e["kind"] == "output"))
            for args, expected in [([], "accepted"), ([], "duplicate"), (["--verify"], "verified")]:
                cmd = [sys.executable, metrics.__file__, *args]
                self.assertEqual(subprocess.check_output(cmd, input=payload, text=True).strip(), expected)

    def test_errors_have_no_payload_or_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            reporter = mock.Mock()
            with mock.patch.object(job, "write_batch", side_effect=ValueError("private")):
                with self.assertRaises(ValueError):
                    job.execute(Path(tmp), reporter)
            events = [c.args[0] for c in reporter.send.call_args_list]
            self.assertNotIn("private", str(events))
            self.assertTrue(all(not e["ok"] for e in events if e["kind"] == "task"))
            self.assertFalse(any(e["kind"] == "output" for e in events))
