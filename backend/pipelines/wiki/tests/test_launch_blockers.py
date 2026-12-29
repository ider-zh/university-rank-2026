"""Two pre-launch blockers, offline with synthetic fixtures only.

1. **Outbox backlog.** One successful school produces a burst of
   ``usage``/``task``/``output`` events but only one real receiver write per
   second is allowed, so everything after the first event is queued. The
   emit path now attempts *only* the event it just emitted, and an independent
   background drain tries the earliest due record once per second. A burst is
   therefore fully delivered even when no new event arrives, a restart resumes
   what the previous process left unsent, and an expired heartbeat is dropped
   instead of sent.

2. **Scan/consume locking.** The resident consumer keeps ``consumer.lock`` for
   its whole lifetime; a scan uses its own ``scan.lock`` (one scan at a time)
   and only the actual shared-cache access in ``discover`` takes the short
   ``cache.lock`` with wait-and-retry. A ``--defer-discovery`` scan that only
   inserts new schools may run beside the consumer, and a duplicate roster QID
   is de-duplicated in the importer instead of aborting the scan.

Nothing here touches the network, a real roster, a real receiver or a real
batch database.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from backend.pipelines.wiki.importer import import_ranking
from backend.pipelines.wiki.locks import BatchLock, LockError
from backend.pipelines.wiki.production import (
    CACHE_LOCK,
    CONSUMER_LOCK,
    SCAN_LOCK,
    acquire_with_wait,
    build_context,
    cache_lock,
    discover,
)
from backend.pipelines.wiki.status_events import Emitter, LocalProdSender, OutboxDrain, build_event

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures" / "production"


class RecordingRun:
    """Synthetic receiver: counts calls and remembers every delivered raw."""

    def __init__(self, accept: bool = True, verified: bool = True):
        self.accept, self.verified = accept, verified
        self.lock = threading.Lock()
        self.raw: list[str] = []
        self.calls = 0

    def __call__(self, cmd, input=None, capture_output=False, timeout=None):
        with self.lock:
            self.calls += 1
            if "--verify" not in cmd and input is not None:
                self.raw.append(input.decode("utf-8"))

        class Result:
            def __init__(self, code, out):
                self.returncode, self.stdout = code, out

        if "--verify" in cmd:
            return Result(0 if self.verified else 1, b"verified" if self.verified else b"missing")
        return Result(0 if self.accept else 1, b"accepted" if self.accept else b"error")

    @property
    def delivered(self) -> list[str]:
        with self.lock:
            return list(self.raw)


def school_event(index: int, at: int = 1_700_000_000) -> dict:
    """A realistic post-success burst: usage + task + output for one school."""
    kind, values = (
        ("usage", {"tokens": 100 + index}),
        ("task", {"ok": True}),
        ("output", {"action": "added", "count": 1}),
    )[index % 3]
    return build_event(kind, f"event:{index}", at=at, **values)


class Clock:
    def __init__(self, start: float = 1000.0):
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class OutboxDrainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.outbox = self.tmp / "outbox.jsonl"

    def sender(self, run, clock=None, **kwargs) -> LocalProdSender:
        return LocalProdSender(self.outbox, run=run, now=clock or Clock(), **kwargs)

    def drain_all(self, sender, clock: Clock, *, step: float = 1.1, limit: int = 200) -> int:
        """Advance time and drain until the outbox is empty (bounded)."""
        attempts = 0
        while sender.pending() and attempts < limit:
            clock.advance(step)
            sender.drain_once()
            attempts += 1
        return attempts

    def test_burst_is_fully_delivered_without_any_new_event(self):
        run = RecordingRun()
        clock = Clock()
        sender = self.sender(run, clock)
        burst = 12
        outcomes = [sender(school_event(i)) for i in range(burst)]
        # Exactly one real write happened at emit time; the rest is durable.
        self.assertEqual(outcomes[0], "accepted_verified")
        self.assertEqual(set(outcomes[1:]), {"queued"})
        self.assertEqual(sender.pending(), burst - 1)

        self.drain_all(sender, clock)

        self.assertEqual(sender.pending(), 0)
        self.assertEqual(len(run.delivered), burst)
        self.assertEqual(len(set(run.delivered)), burst)  # each event exactly once
        self.assertEqual(sender.due(), 0)

    def test_emit_never_spends_the_slot_on_an_older_queued_event(self):
        run = RecordingRun()
        clock = Clock()
        sender = self.sender(run, clock)
        sender(school_event(0))          # delivered
        sender(school_event(1))          # queued in the same second
        clock.advance(1.1)
        sender(school_event(2))          # the new event wins the slot

        delivered_ids = {json.loads(raw)["id"] for raw in run.delivered}
        newest = build_event("usage", "event:2", at=1_700_000_000, tokens=102)["id"]
        older = build_event("task", "event:1", at=1_700_000_000, ok=True)["id"]
        self.assertIn(newest, delivered_ids)
        self.assertNotIn(older, delivered_ids)   # the backlog waits for the drain
        self.assertEqual(sender.pending(), 1)

    def test_drain_respects_the_shared_one_write_per_second_budget(self):
        run = RecordingRun()
        clock = Clock()
        sender = self.sender(run, clock)
        sender(school_event(0))
        sender(school_event(1))
        calls = run.calls
        self.assertEqual(sender.drain_once(), "throttled")
        self.assertEqual(run.calls, calls)
        clock.advance(1.1)
        self.assertEqual(sender.drain_once(), "accepted_verified")
        self.assertEqual(sender.pending(), 0)

    def test_drain_picks_the_oldest_due_record_first(self):
        run = RecordingRun()
        clock = Clock()
        sender = self.sender(run, clock)
        # Two records left by an earlier process, never attempted.
        sender._queue(school_event(0))
        sender._queue(school_event(1))
        sender.drain_once()
        clock.advance(1.1)
        sender.drain_once()
        ids = [json.loads(raw)["id"] for raw in run.delivered]
        self.assertEqual(ids, [school_event(0)["id"], school_event(1)["id"]])
        self.assertEqual(sender.pending(), 0)

    def test_restart_resumes_events_the_previous_process_left_unsent(self):
        failing = RecordingRun(accept=False)
        first = self.sender(failing, Clock())
        for index in range(3):
            first(school_event(index))
        unsent = first.pending()
        self.assertEqual(unsent, 3)  # one attempted, all durable

        run = RecordingRun()
        clock = Clock(5000.0)  # well past every backoff of the old process
        resumed = self.sender(run, clock)
        self.drain_all(resumed, clock)
        self.assertEqual(resumed.pending(), 0)
        self.assertEqual(len(run.delivered), 3)
        self.assertEqual(len(set(run.delivered)), 3)

    def test_expired_heartbeat_is_dropped_after_a_restart(self):
        failing = RecordingRun(accept=False)
        stale = build_event("heartbeat", "heartbeat:1", at=1000, active=0, backlog=0)
        first = self.sender(failing, Clock(1000.0))
        first(stale)
        self.assertEqual(first.pending(), 1)

        run = RecordingRun()
        later = Clock(1000.0 + 3600.0)  # the heartbeat says nothing true now
        resumed = self.sender(run, later)
        self.assertEqual(resumed.drain_once(), "idle")
        self.assertEqual(resumed.pending(), 0)
        self.assertEqual(run.calls, 0)  # never sent

    def test_fresh_queued_heartbeat_is_still_delivered(self):
        run = RecordingRun(accept=False)
        clock = Clock(2000.0)
        sender = self.sender(run, clock)
        sender(build_event("heartbeat", "heartbeat:7", at=2000, active=1, backlog=2))
        aware = RecordingRun()
        clock.t = 2010.0
        resumed = self.sender(aware, clock)
        self.assertEqual(resumed.drain_once(), "accepted_verified")
        self.assertEqual(len(aware.delivered), 1)
        self.assertIn('"heartbeat"', aware.delivered[0])

    def test_drain_does_not_write_while_another_write_is_in_flight(self):
        release = threading.Event()

        class SlowRun(RecordingRun):
            def __call__(self, cmd, input=None, capture_output=False, timeout=None):
                if "--verify" not in cmd:
                    release.wait(5.0)
                return super().__call__(cmd, input, capture_output, timeout)

        run = SlowRun()
        clock = Clock()
        sender = self.sender(run, clock)
        worker = threading.Thread(target=sender, args=(school_event(0),), daemon=True)
        worker.start()
        deadline = time.monotonic() + 2.0
        while run.calls == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        sender._queue(school_event(1))
        self.assertEqual(sender.drain_once(), "busy")
        release.set()
        worker.join(timeout=5.0)

    def test_background_thread_clears_a_burst_and_stops_bounded(self):
        run = RecordingRun()
        sender = self.sender(run, Clock(10_000.0), min_write_interval=0.0)
        # A backlog left by a previous process...
        for index in range(6):
            sender._queue(school_event(index))
        self.assertEqual(sender.pending(), 6)

        drain = OutboxDrain(sender, interval=0.01, stop_timeout=5.0)
        drain.start()
        deadline = time.monotonic() + 5.0
        while sender.pending() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(drain.stop())
        self.assertEqual(sender.pending(), 0)
        self.assertEqual(len(run.delivered), 6)
        attempts = drain.attempts
        time.sleep(0.1)
        self.assertEqual(drain.attempts, attempts)  # the thread really ended

    def test_thread_stop_is_bounded_even_mid_write(self):
        release = threading.Event()

        class BlockingRun(RecordingRun):
            def __call__(self, cmd, input=None, capture_output=False, timeout=None):
                if "--verify" not in cmd:
                    release.wait(10.0)
                return super().__call__(cmd, input, capture_output, timeout)

        run = BlockingRun()
        sender = self.sender(run, Clock(20_000.0), min_write_interval=0.0)
        sender._queue(school_event(0))
        drain = OutboxDrain(sender, interval=0.01, stop_timeout=0.2)
        drain.start()
        deadline = time.monotonic() + 2.0
        while run.calls == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        started = time.monotonic()
        stopped = drain.stop()
        elapsed = time.monotonic() - started
        release.set()
        self.assertFalse(stopped)      # a write already handed over finishes
        self.assertLess(elapsed, 2.0)  # ... but stop never waits forever
        drain._thread.join(timeout=5.0) if drain._thread else None

    def test_emitter_reports_a_queued_burst_instead_of_counting_it_sent(self):
        emitter = Emitter("localprod", outbox_path=self.tmp / "e.jsonl",
                          sender=self.sender(RecordingRun(), Clock(3000.0)))
        self.assertEqual(emitter.heartbeat(0, 0, bucket=1), "accepted_verified")
        self.assertEqual(emitter.task(True, "task:1"), "queued")
        self.assertEqual(emitter.counts, {"accepted_verified": 1, "queued": 1})
        self.assertEqual(emitter._sender.pending(), 1)


class ScanLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.batch = self.tmp / "batch"
        (self.batch / "state").mkdir(parents=True)

    def scan(self, *extra: str, expect: int = 0) -> subprocess.CompletedProcess:
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", "-m", "backend.pipelines.wiki.production", "scan",
             "--batch", str(self.batch), "--adapter", "fixture",
             "--fixture", str(FIXTURES / "responses.json"),
             "--ranking", str(FIXTURES / "ranking.json"), *extra],
            cwd=ROOT.parents[2], capture_output=True, text=True)
        if expect is not None and proc.returncode != expect:
            raise AssertionError(f"exit {proc.returncode} != {expect}\n{proc.stdout}\n{proc.stderr}")
        return proc

    def test_scan_runs_beside_a_resident_consumer(self):
        # The resident consumer holds consumer.lock for its whole lifetime.
        held = BatchLock(self.batch / "state" / CONSUMER_LOCK, "resident").acquire()
        try:
            self.scan("--defer-discovery")
            self.scan()  # discovery still only takes the short cache lock
        finally:
            held.release()
        scan = json.loads((self.batch / "scan.json").read_text(encoding="utf-8"))
        self.assertEqual(scan["imported"], 3)

    def test_defer_scan_needs_no_shared_cache_access(self):
        held = cache_lock(type("Ctx", (), {"state": self.batch / "state",
                                           "owner": "resident"})())
        held.acquire()
        try:
            self.scan("--defer-discovery")
        finally:
            held.release()

    def test_two_scans_are_serialised_by_their_own_lock(self):
        held = BatchLock(self.batch / "state" / SCAN_LOCK, "other-scan").acquire()
        try:
            proc = self.scan(expect=2)
        finally:
            held.release()
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["error"], "locked")
        self.assertEqual(payload["lock"], "scan")

    def test_scan_releases_every_lock_when_it_returns(self):
        self.scan()
        # Nothing is held for the lifetime of the process: both come free.
        BatchLock(self.batch / "state" / SCAN_LOCK, "next").acquire().release()
        BatchLock(self.batch / "state" / CACHE_LOCK, "next").acquire().release()

    def test_cache_lock_waits_and_times_out(self):
        holder = BatchLock(self.batch / "state" / CACHE_LOCK, "holder").acquire()
        waited = BatchLock(self.batch / "state" / CACHE_LOCK, "waiter")
        started = time.monotonic()
        with self.assertRaises(LockError):
            acquire_with_wait(waited, 0.3, poll=0.05)
        self.assertLess(time.monotonic() - started, 3.0)
        holder.release()
        acquire_with_wait(waited, 0.3, poll=0.05).release()

    def test_discovery_holds_the_cache_lock_only_for_its_own_probe(self):
        from backend.pipelines.wiki.tests.test_round4_fixes import make_args

        ctx = build_context(make_args(self.batch))
        ctx.cache_lock_wait = 0.2
        try:
            entry = import_ranking(FIXTURES / "ranking.json")[0].as_item()
            holder = BatchLock(self.batch / "state" / CACHE_LOCK, "other").acquire()
            try:
                with self.assertRaises(LockError):
                    discover(ctx, entry)  # gives up instead of stealing the cache
            finally:
                holder.release()
            self.assertTrue(discover(ctx, entry)["revisions"])  # lock is free again
            # and it was released after that probe, not held for the batch
            BatchLock(self.batch / "state" / CACHE_LOCK, "next").acquire().release()
        finally:
            ctx.close()


class DuplicateRosterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ranking = self.tmp / "ranking.json"
        self.ranking.write_text(json.dumps({"universities": [
            {"id": "Q1001", "names": {"en": "Example Public University"}, "countryCode": "CN"},
            {"id": "Q1001", "names": {"en": "Example Public University"}, "countryCode": "CN"},
            {"id": "Q1002", "names": {"en": "Sparse College"}, "countryCode": "CN"},
        ]}), encoding="utf-8")

    def test_importer_dedupes_instead_of_raising(self):
        duplicates: list[str] = []
        items = import_ranking(self.ranking, duplicates=duplicates)
        self.assertEqual([i.qid for i in items], ["Q1001", "Q1002"])
        self.assertEqual(duplicates, ["Q1001"])

    def test_scan_completes_and_queues_each_school_once(self):
        batch = self.tmp / "batch"
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", "-m", "backend.pipelines.wiki.production", "scan",
             "--batch", str(batch), "--adapter", "fixture",
             "--fixture", str(FIXTURES / "responses.json"),
             "--ranking", str(self.ranking), "--defer-discovery"],
            cwd=ROOT.parents[2], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        scan = json.loads((batch / "scan.json").read_text(encoding="utf-8"))
        self.assertEqual(scan["imported"], 2)
        self.assertEqual(scan["duplicate_qids"], 1)
        self.assertEqual(scan["enqueue"]["added"], 2)

        from backend.pipelines.wiki.durable_queue import DurableQueue
        queue = DurableQueue(batch / "state" / "queue")
        try:
            self.assertEqual(queue.counts()["pending"], 2)
        finally:
            queue.close()


if __name__ == "__main__":
    unittest.main()
