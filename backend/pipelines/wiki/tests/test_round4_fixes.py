"""Round-4 pre-launch fixes (offline, synthetic fixtures only).

Covers: the OS-level batch lock, insert-only deferred scan, one task event per
real attempt (discovery failures included), content-diffed output reporting and
the independent heartbeat (own read-only connection, never blocked by a send).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from backend.pipelines.wiki.fields import EXTRACTION_VERSION
from backend.pipelines.wiki.importer import import_ranking
from backend.pipelines.wiki.locks import BatchLock, LockError
from backend.pipelines.wiki.production import (
    LiveHeartbeat,
    _business_delta,
    _process_pass,
    build_context,
    run_school,
    task_event_id,
)
from backend.pipelines.wiki.durable_queue import DONE, PENDING, DurableQueue, QueueMessage
from backend.pipelines.wiki.status_events import Emitter, LocalProdSender, build_event

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures" / "production"


def make_args(batch: Path, **over) -> argparse.Namespace:
    ns = argparse.Namespace(
        batch=str(batch), owner="test-227", lease_seconds=600.0, max_attempts=3,
        dictionary=str(ROOT / "fixtures" / "tags" / "label-dictionary.json"),
        baseline=None, projection=None, adapter="fixture",
        fixture=str(FIXTURES / "responses.json"), base_url=None,
        facts_extractor="fixture", profile_extractor="fixture", status=False,
    )
    for key, value in over.items():
        setattr(ns, key, value)
    return ns


def item(qid: str, **over) -> dict:
    row = {"qid": qid, "expected_name": f"School {qid}", "revisions": {}}
    row.update(over)
    return row


class LockRound4Tests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "consumer.lock"

    def test_same_owner_cannot_steal_or_release_a_held_lock(self):
        holder = BatchLock(self.path, "production-227").acquire()
        intruder = BatchLock(self.path, "production-227")  # same owner id
        with self.assertRaises(LockError):
            intruder.acquire()
        intruder.release()  # a failed acquirer must not touch the holder's lock
        with self.assertRaises(LockError):
            BatchLock(self.path, "production-227").acquire()
        holder.release()
        BatchLock(self.path, "production-227").acquire().release()

    def test_crashed_holder_is_released_by_the_os_immediately(self):
        script = (
            "import os, sys\n"
            "sys.path.insert(0, %r)\n"
            "from backend.pipelines.wiki.locks import BatchLock\n"
            "BatchLock(%r, 'crashed').acquire()\n"
            "os._exit(0)\n"  # dies without release, exactly like a crash
        ) % (str(ROOT.parents[2]), str(self.path))
        subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", script], check=True)
        started = time.monotonic()
        BatchLock(self.path, "restart").acquire().release()
        self.assertLess(time.monotonic() - started, 5.0)  # no stale timeout to wait out

    def test_release_is_idempotent(self):
        lock = BatchLock(self.path, "a").acquire()
        lock.release()
        lock.release()
        BatchLock(self.path, "b").acquire().release()


class InsertOnlyScanTests(unittest.TestCase):
    def setUp(self):
        self.queue = DurableQueue(Path(tempfile.mkdtemp()), max_attempts=3, lease_seconds=10)

    def tearDown(self):
        self.queue.close()

    def test_insert_only_never_requeues_finished_work(self):
        self.queue.enqueue([item("Q1", revisions={"en": 5})], "v1")
        msg = self.queue.claim("w")
        self.queue.ack(msg.qid, "v1", msg.revisions)
        self.assertEqual(self.queue.counts()[DONE], 1)

        # A deferred rescan has no revisions: it must not look like changed work.
        counts = self.queue.enqueue([item("Q1")], "v1", insert_only=True)
        self.assertEqual(counts["added"], 0)
        stored = self.queue.get("Q1")
        self.assertEqual(stored.status, DONE)
        self.assertEqual(stored.last_revisions, {"en": 5})

    def test_insert_only_backfills_missing_fields_without_overwrite(self):
        self.queue.enqueue([{"qid": "Q1", "revisions": {}}], "v1")
        counts = self.queue.enqueue([item("Q1", expected_name="Real Title")], "v1", insert_only=True)
        self.assertEqual(counts["unchanged"], 1)
        self.assertEqual(self.queue.get("Q1").expected_name, "Real Title")
        # A confirmed field is never overwritten by a later roster scan.
        self.queue.enqueue([item("Q1", expected_name="Other")], "v1", insert_only=True)
        self.assertEqual(self.queue.get("Q1").expected_name, "Real Title")

    def test_duplicate_qids_in_one_roster_make_one_row(self):
        counts = self.queue.enqueue([item("Q1"), item("Q1")], "v1")
        self.assertEqual(counts["added"], 1)
        self.assertEqual(self.queue.counts()[PENDING], 1)


class TaskEventTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.batch = self.tmp / "batch"
        self.ctx = build_context(make_args(self.batch))
        self.items = import_ranking(FIXTURES / "ranking.json")

    def tearDown(self):
        self.ctx.close()

    def _claim(self, entry):
        self.ctx.queue.enqueue([entry.as_item()], EXTRACTION_VERSION)
        return self.ctx.queue.claim("test-227", 600.0)

    def test_discovery_failure_emits_exactly_one_task_event(self):
        entry = self.items[0]
        self.ctx.queue.enqueue([entry.as_item()], EXTRACTION_VERSION)
        from backend.pipelines.wiki.adapters import MissingPage

        with mock.patch("backend.pipelines.wiki.production.discover", side_effect=MissingPage("gone")):
            summary = _process_pass(self.ctx, 1)
        self.assertFalse(summary["results"][0]["ok"])
        tasks = [e for e in self.ctx.emitter.events if e["kind"] == "task"]
        self.assertEqual(len(tasks), 1, tasks)  # run_school only; the pass adds none
        self.assertFalse(tasks[0]["ok"])
        self.assertEqual(self.ctx.queue.get(entry.qid).attempts, 1)

    def test_reused_run_emits_no_task_event(self):
        entry = self.items[0]
        self.assertTrue(run_school(self.ctx, self._claim(entry))["ok"])
        self.assertEqual(len([e for e in self.ctx.emitter.events if e["kind"] == "task"]), 1)
        self.assertTrue(run_school(self.ctx, self._claim(entry))["reused"])
        self.assertEqual(len([e for e in self.ctx.emitter.events if e["kind"] == "task"]), 1)

    def test_attempt_identity_distinguishes_retries_but_not_duplicates(self):
        base = QueueMessage(qid="Q1", expected_name=None, forced_primary_language=None,
                            reason=None, revisions={}, status="leased", lease_owner="w",
                            lease_expires_at=1.0, attempts=0, max_attempts=3,
                            last_error=None, digest="d", first_seen=0.0, updated_at=1000.0,
                            last_extraction_version=None, last_revisions={})
        same_attempt = replace(base)
        retry = replace(base, updated_at=1060.0, attempts=1)
        self.assertEqual(task_event_id(base), task_event_id(same_attempt))
        self.assertNotEqual(task_event_id(base), task_event_id(retry))

    def test_revision_bump_reports_updates_not_everything_added(self):
        entry = self.items[0]
        self.assertTrue(run_school(self.ctx, self._claim(entry))["ok"])
        first = list(self.ctx.emitter.events)
        self.assertTrue([e for e in first if e["kind"] == "output"])
        self.ctx.close()

        bumped = json.loads((FIXTURES / "responses.json").read_text(encoding="utf-8"))
        bumped["wikipedia"]["zh|示例公立大学"]["revision_id"] = 3100099
        fixture = self.tmp / "bumped.json"
        fixture.write_text(json.dumps(bumped), encoding="utf-8")

        nxt = build_context(make_args(self.batch, fixture=str(fixture)))
        try:
            nxt.queue.enqueue([entry.as_item()], EXTRACTION_VERSION)  # revisions changed
            msg = nxt.queue.claim("test-227", 600.0)
            self.assertTrue(run_school(nxt, msg)["ok"])
            outputs = [e for e in nxt.emitter.events if e["kind"] == "output"]
            # Same content under a new revision: nothing is "added" again.
            self.assertFalse([e for e in outputs if e["action"] == "added"], outputs)
        finally:
            nxt.close()

    def test_business_delta_counts_only_real_changes(self):
        base = [{"id": "a", "v": 1, "recorded_at": "t1"},
                {"id": "b", "v": 1, "recorded_at": "t1"}]
        current = [{"id": "a", "v": 1, "recorded_at": "t2"},   # unchanged content
                   {"id": "b", "v": 2, "recorded_at": "t2"},   # updated
                   {"id": "c", "v": 9, "recorded_at": "t2"}]   # added
        self.assertEqual(_business_delta(base, current, lambda r: r["id"]), (1, 1))


class HeartbeatTests(unittest.TestCase):
    def test_beats_immediately_and_keeps_beating_independently(self):
        queue = DurableQueue(Path(tempfile.mkdtemp()), max_attempts=3, lease_seconds=10)
        try:
            queue.enqueue([item("Q1"), item("Q2")], "v1")
            queue.claim("w")
            beats: list[tuple[int, int]] = []
            beat = LiveHeartbeat(queue.db_path, lambda a, b: beats.append((a, b)), interval=0.05)
            beat.start()
            self.assertEqual(beats[0], (1, 2))  # immediate, from a read-only connection
            deadline = time.monotonic() + 2.0
            while len(beats) < 3 and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertGreaterEqual(len(beats), 3)
            beat.stop()
            stopped = len(beats)
            time.sleep(0.15)
            self.assertEqual(len(beats), stopped)  # thread really stopped
        finally:
            queue.close()

    def test_missing_queue_database_keeps_beating(self):
        beats = []
        beat = LiveHeartbeat(Path(tempfile.mkdtemp()) / "absent.db",
                             lambda a, b: beats.append((a, b)), interval=60)
        beat.start()
        beat.stop()
        self.assertEqual(beats, [(0, 0)])

    def test_repeated_heartbeat_in_one_bucket_is_byte_identical(self):
        emitter = Emitter("local", db_path=Path(tempfile.mkdtemp()) / "e.db",
                          now=lambda: 1000.0)
        first = emitter.heartbeat(1, 2)
        second = emitter.heartbeat(1, 2)
        self.assertEqual(first, "accepted")
        self.assertEqual(second, "duplicate")  # same id *and* same at, never a resend
        self.assertEqual(emitter.events[0]["at"], emitter.events[1]["at"])


class SenderPacingTests(unittest.TestCase):
    class SlowRun:
        def __init__(self):
            self.release = threading.Event()
            self.calls = 0

        def __call__(self, cmd, input=None, capture_output=False, timeout=None):
            self.calls += 1
            if "--verify" not in cmd:
                self.release.wait(5.0)

            class Result:
                returncode, stdout = 0, b"accepted"

            return Result()

    def test_heartbeat_is_not_blocked_by_an_in_flight_write(self):
        run = self.SlowRun()
        tmp = Path(tempfile.mkdtemp())
        sender = LocalProdSender(tmp / "o.jsonl", run=run)
        first = build_event("task", "task:1", at=1700000000, ok=True)
        worker = threading.Thread(target=sender, args=(first,), daemon=True)
        worker.start()
        deadline = time.monotonic() + 2.0
        while run.calls == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        started = time.monotonic()
        outcome = sender(build_event("heartbeat", "heartbeat:1", at=1700000000, active=0, backlog=0))
        elapsed = time.monotonic() - started
        run.release.set()
        worker.join(timeout=5.0)
        self.assertEqual(outcome, "queued")   # durable, deferred to the next beat
        self.assertLess(elapsed, 1.0)         # never parked behind the slow write

    def test_at_most_one_real_write_per_second(self):
        run = SenderPacingTests.SlowRun()
        run.release.set()
        clock = {"t": 1000.0}
        tmp = Path(tempfile.mkdtemp())
        sender = LocalProdSender(tmp / "o.jsonl", run=run, now=lambda: clock["t"])
        sender(build_event("task", "task:1", at=1700000000, ok=True))
        calls = run.calls
        self.assertEqual(sender(build_event("task", "task:2", at=1700000000, ok=True)), "queued")
        self.assertEqual(run.calls, calls)    # same second: no second real write
        clock["t"] += 1.1
        sender(build_event("task", "task:3", at=1700000000, ok=True))
        self.assertGreater(run.calls, calls)


if __name__ == "__main__":
    unittest.main()
