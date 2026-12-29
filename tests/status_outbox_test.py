"""Both reporters must preserve the original event until the receiver confirms its bytes."""
import hashlib
import importlib
import sqlite3
import subprocess
import sys
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.pipelines.admissions.gaokao import runner as admissions, status as gaokao
from backend.pipelines.education.pipeline import runner as education, status as pipeline
from backend.status.metrics import validate


class Reporters(unittest.TestCase):
    def test_replay_and_receipt_after_restart(self):
        for status in (gaokao, pipeline):
            with self.subTest(module=status.__name__), tempfile.TemporaryDirectory() as tmp, \
                    patch.dict(os.environ, STATUS_ENABLED="1", STATUS_OUTBOX=tmp):
                item = status.task_event("batch", "task", True, at=1234567890)
                name = "{module}.{kind}.{id}.json".format(**item)
                pending = Path(tmp)/"pending"/name

                def submit(event):
                    reporter = status.Reporter(min_interval=0)
                    reporter.send(event)
                    self.assertTrue(reporter.wait_idle(timeout=5))
                    return reporter

                self.assertEqual(submit(item).shipped, 1)
                raw = pending.read_bytes()
                self.assertTrue(raw.endswith(b"\n"))
                self.assertEqual(json.loads(raw), item)
                validate(json.loads(raw), item["at"])
                self.assertEqual(submit(dict(item, at=item["at"]+1)).shipped, 1)
                self.assertEqual(submit(dict(item, ok=False)).errors, 1)
                self.assertEqual(pending.read_bytes(), raw)
                ack = Path(tmp)/"ack"/name
                ack.parent.mkdir()
                ack.write_text(json.dumps(dict(status="accepted", sha256="0"*64)))
                self.assertEqual(submit(item).errors, 1)
                self.assertEqual(pending.read_bytes(), raw)
                ack.write_text(json.dumps(dict(status="duplicate", sha256=hashlib.sha256(raw).hexdigest())))
                self.assertEqual(submit(item).shipped, 1)
                self.assertEqual(submit(item).shipped, 1)
                self.assertFalse(pending.exists())
                self.assertEqual((Path(tmp)/"sent"/name).read_bytes(), raw)

    def test_unavailable_outbox_backs_off_without_changing_result(self):
        for status, runner in ((gaokao, admissions), (pipeline, education)):
            with self.subTest(module=status.__name__), tempfile.TemporaryDirectory() as tmp, \
                    patch.dict(os.environ, STATUS_ENABLED="1", STATUS_OUTBOX=tmp):
                (Path(tmp)/"pending").touch()
                reporter = status.Reporter(min_interval=0, max_backoff=0.05)
                result = runner.Runner(reporter, heartbeat_interval=30).run([
                    runner.Task("coverage", "b", func=lambda: True)])
                self.assertTrue(reporter.wait_idle(timeout=5))
                self.assertEqual(result, [{"task": "b:coverage", "ok": True}])
                self.assertGreater(reporter.errors, 0)
                self.assertGreater(reporter._backoff, 0)
                self.assertEqual(reporter.shipped, 0)

    def test_province_lines_replays_the_first_timestamp_and_rejects_conflicts(self):
        status = importlib.import_module("backend.pipelines.admissions.province-lines.status")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, STATUS_ENABLED="1", STATUS_OUTBOX=tmp):
            source = Path(tmp)/"lines.sqlite"
            with closing(sqlite3.connect(source)) as db, db:
                db.execute("CREATE TABLE line(admission_province_id INTEGER)")
                db.execute("INSERT INTO line VALUES(7),(7)")
            archive = Path(tmp)/"events.jsonl"
            output = subprocess.check_output([
                sys.executable, "-B", status.__file__, "--db", str(source), "--at", "1234567890",
                "--batch", "batch", "--run-id", "index", "--ok", "--out", str(archive), "--send",
            ], timeout=30)
            self.assertEqual(json.loads(output), dict(rows=2, events=3, sent=["queued"]*3))
            events = [json.loads(line) for line in archive.read_bytes().splitlines()]
            self.assertEqual(status.send([dict(e, at=e["at"]+1) for e in events]), ["queued"]*3)
            self.assertEqual(status.send([dict(events[-1], count=3)]), ["failed"])
            files = list((Path(tmp)/"pending").glob("*.json"))
            self.assertCountEqual([json.loads(path.read_bytes()) for path in files], events)

    def test_disabled_or_unset_outbox_is_dry(self):
        for status in (gaokao, pipeline):
            for enabled, missing in (("0", False), ("1", True)):
                with self.subTest(module=status.__name__, enabled=enabled), tempfile.TemporaryDirectory() as tmp, \
                        patch.dict(os.environ, STATUS_ENABLED=enabled, STATUS_OUTBOX="" if missing else tmp):
                    path = Path(tmp)/"dry.jsonl"
                    reporter = status.Reporter(min_interval=0, dry_run_path=str(path))
                    item = status.task_event("b", "t", True, at=1234567890)
                    reporter.send(item)
                    self.assertTrue(reporter.wait_idle(timeout=5))
                    self.assertEqual(json.loads(path.read_bytes()), item)
                    self.assertFalse((Path(tmp)/"pending").exists())
