"""Local production status transport: stdin, --verify, durable outbox backoff."""

from __future__ import annotations

import tempfile
import unittest
import sys
from pathlib import Path

from backend.pipelines.wiki.status_events import Emitter, LocalProdSender, build_event


class FakeRun:
    def __init__(self, accept=True, verified=True):
        self.accept, self.verified = accept, verified
        self.calls = []

    def __call__(self, cmd, input=None, capture_output=False, timeout=None):
        self.calls.append((cmd, input))

        class Result:
            def __init__(self, code, out):
                self.returncode, self.stdout = code, out

        if "--verify" in cmd:
            return Result(0 if self.verified else 1, b"verified" if self.verified else b"missing")
        return Result(0 if self.accept else 1, b"accepted" if self.accept else b"error")


class LocalProdTests(unittest.TestCase):
    def sender(self, run, now=lambda: 1000.0):
        tmp = Path(tempfile.mkdtemp())
        return LocalProdSender(tmp / "outbox.jsonl", run=run, now=now), tmp

    def test_verified_delivery_drains_outbox(self):
        run = FakeRun()
        sender, tmp = self.sender(run)
        event = build_event("heartbeat", "hb", at=1700000000, active=0, backlog=0)
        self.assertEqual(sender(event), "accepted_verified")
        self.assertEqual(len(run.calls), 2)
        self.assertEqual(run.calls[0][0][0], sys.executable)
        self.assertTrue("backend.status.metrics" in run.calls[0][0])
        self.assertIn("--verify", run.calls[1][0])
        self.assertEqual(sender.pending(), 0)

    def test_failed_delivery_backs_off_and_persists(self):
        run = FakeRun(accept=False)
        clock = {"t": 1000.0}
        sender, tmp = self.sender(run, now=lambda: clock["t"])
        event = build_event("heartbeat", "hb", at=1700000000, active=1, backlog=2)
        self.assertEqual(sender(event), "unconfirmed")
        self.assertEqual(sender.pending(), 1)
        text = (tmp / "outbox.jsonl").read_text(encoding="utf-8")
        self.assertIn('"attempts": 1', text)
        # Before the backoff elapses it is not retried.
        calls = len(run.calls)
        sender(event)
        self.assertEqual(len(run.calls), calls)
        # After the backoff a later call retries the same durable record.
        clock["t"] = 1000.0 + 60
        sender(event)
        self.assertGreater(len(run.calls), calls)

    def test_emitter_localprod_is_non_blocking(self):
        run = FakeRun(accept=False)
        tmp = Path(tempfile.mkdtemp())
        emitter = Emitter("localprod", outbox_path=tmp / "o.jsonl", sender=LocalProdSender(
            tmp / "o.jsonl", run=run))
        self.assertEqual(emitter.heartbeat(0, 0, bucket=7), "unconfirmed")
        self.assertEqual(emitter.counts.get("unconfirmed", 0), 1)

    def test_heartbeat_id_carries_time_bucket(self):
        emitter = Emitter("local", db_path=Path(tempfile.mkdtemp()) / "e.db")
        self.assertEqual(emitter.heartbeat(0, 0, bucket=3), "accepted")
        # Same bucket dedupes, next bucket is a new independent heartbeat.
        self.assertEqual(emitter.heartbeat(0, 0, bucket=3), "duplicate")
        self.assertEqual(emitter.heartbeat(0, 0, bucket=4), "accepted")


if __name__ == "__main__":
    unittest.main()
