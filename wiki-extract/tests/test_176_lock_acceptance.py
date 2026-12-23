"""Independent offline acceptance cases for issue 176.

All cases use temporary directories, synthetic queue rows and in-process fakes.
They never contact 220, a model endpoint, production state, systemd or a real
school page.

The suite intentionally separates three kinds of evidence:

* hard invariants that must already hold on baseline 24970c2;
* deterministic counterexamples for risky baseline behaviour;
* expected-failure acceptance gaps that become hard failures once a product
  patch lands, reminding us to replace the gap marker with a strong assertion.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import src
from src.adapters import RateLimited
from src.locks import BatchLock, LockError
from src.production import _health, _process_pass, _school_status, build_context, run_school
from src.queue import DEAD, DONE, PENDING, DurableQueue, digest_item

ROOT = Path(src.__file__).resolve().parent.parent
QID = "Q1760001"
VERSION = "test-176"


def make_args(batch: Path, **over) -> argparse.Namespace:
    ns = argparse.Namespace(
        batch=str(batch), owner="test-176", lease_seconds=600.0, max_attempts=3,
        dictionary=str(ROOT / "fixtures" / "tags" / "label-dictionary.json"),
        baseline=None, projection=None, adapter="fixture",
        fixture=str(ROOT / "fixtures" / "production" / "responses.json"), base_url=None,
        facts_extractor="fixture", profile_extractor="fixture", status=False,
    )
    for key, value in over.items():
        setattr(ns, key, value)
    return ns


def queue_item(qid: str = QID, revision: int = 10) -> dict:
    return {
        "qid": qid,
        "expected_name": "Synthetic 176 University",
        "forced_primary_language": "en",
        "revisions": {"en": revision},
    }


def acquire_with_wait(lock: BatchLock, timeout: float = 5.0, interval: float = 0.02) -> BatchLock:
    deadline = time.monotonic() + timeout
    while True:
        try:
            return lock.acquire()
        except LockError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(interval)


def write_meta(school_root: Path, fingerprint: str, status: str, ended_at: str,
               qid: str = QID, validation_ok: bool | None = None) -> Path:
    run_dir = school_root / qid / fingerprint
    run_dir.mkdir(parents=True, exist_ok=True)
    if validation_ok is None:
        validation_ok = status == "complete"
    meta = {
        "qid": qid,
        "fingerprint": fingerprint,
        "status": status,
        "started_at": ended_at,
        "ended_at": ended_at,
        "validation": {"ok": validation_ok},
    }
    (run_dir / "run-meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return run_dir


class QueueLeaseAndRetryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="issue176-"))
        self.db = self.tmp / "queue"
        self.clock_value = 1000.0
        self.queue = self.make_queue()

    def tearDown(self):
        self.queue.close()

    def make_queue(self, max_attempts: int = 3, **kwargs) -> DurableQueue:
        return DurableQueue(
            self.db,
            max_attempts=max_attempts,
            lease_seconds=10,
            now=lambda: self.clock_value,
            **kwargs,
        )

    def advance(self, seconds: float) -> None:
        self.clock_value += seconds

    def test_backoff_does_not_starve_later_due_schools(self):
        self.queue.enqueue([queue_item("Q-BACKOFF"), queue_item("Q-DUE")], VERSION)
        first = self.queue.claim("w", 10)
        self.assertEqual(first.qid, "Q-BACKOFF")
        self.queue.nack(first.qid, "slow upstream")
        self.advance(1)

        second = self.queue.claim("w", 10)
        self.assertIsNotNone(second)
        self.assertEqual(second.qid, "Q-DUE")

    def test_expired_lease_is_fenced_against_late_owner_ack_and_nack(self):
        self.queue.enqueue([queue_item(revision=10)], VERSION)
        old = self.queue.claim("old-worker", 10)
        self.advance(11)

        recovered = self.queue.recover_expired()
        self.assertEqual(recovered, 1)
        new = self.queue.claim("new-worker", 10)
        self.assertEqual(new.lease_owner, "new-worker")

        # The delayed old worker must not increment attempts, dead-letter, ack
        # or otherwise overwrite the new lease generation.
        self.assertEqual(self.queue.nack(old.qid, "late failure", owner=old.lease_owner), "leased")
        self.assertFalse(self.queue.ack(
            old.qid, VERSION, {"en": 10}, owner=old.lease_owner,
            digest=digest_item(queue_item(revision=10), VERSION),
        ))
        row = self.queue.get(QID)
        self.assertEqual(row.status, "leased")
        self.assertEqual(row.lease_owner, "new-worker")
        self.assertEqual(row.attempts, new.attempts)

    def test_revision_found_during_discovery_can_complete_without_stale_rescan(self):
        self.queue.enqueue([queue_item(revision=10)], VERSION)
        msg = self.queue.claim("worker", 10)

        # A scan during the live lease deliberately does not overwrite the
        # leased payload. The consuming attempt may nevertheless discover a
        # newer pinned revision and must persist that observed revision on ack.
        changed = queue_item(revision=11)
        self.assertEqual(self.queue.enqueue([changed], VERSION)["leased_skipped"], 1)
        self.assertTrue(self.queue.ack(
            msg.qid,
            VERSION,
            {"en": 11},
            owner="worker",
            digest=digest_item(changed, VERSION),
        ))
        row = self.queue.get(QID)
        self.assertEqual(row.status, DONE)
        self.assertEqual(row.last_revisions, {"en": 11})
        self.assertEqual(row.digest, digest_item(changed, VERSION))

    def test_repeated_scan_after_done_does_not_reexecute(self):
        self.queue.enqueue([queue_item()], VERSION)
        msg = self.queue.claim("worker", 10)
        self.queue.ack(msg.qid, VERSION, {"en": 10}, owner="worker")

        counts = self.queue.enqueue([queue_item()], VERSION)
        self.assertEqual(counts["unchanged"], 1)
        self.assertEqual(self.queue.get(QID).status, DONE)

    def test_non_lock_missing_page_failure_still_uses_business_retry_dead_letter(self):
        self.queue.close()
        queue = self.make_queue(max_attempts=2)
        try:
            queue.enqueue([queue_item()], VERSION)
            for expected_attempt in (1, 2):
                msg = queue.claim("worker", 10)
                self.assertEqual(msg.attempts, expected_attempt - 1)
                status = queue.nack(msg.qid, "MissingPage: synthetic page absent", owner="worker")
                if expected_attempt == 1:
                    self.assertEqual(status, PENDING)
                    self.advance(100)
                else:
                    self.assertEqual(status, DEAD)
            row = queue.get(QID)
            self.assertEqual(row.status, DEAD)
            self.assertIn("MissingPage", row.last_error)
        finally:
            queue.close()


class ProcessPassRetryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="issue176-pass-"))
        self.batch = self.tmp / "live"
        self.ctx = build_context(make_args(self.batch, max_attempts=3, lease_seconds=600))
        self.ctx.queue.enqueue([queue_item()], VERSION)

    def tearDown(self):
        self.ctx.close()

    def test_rate_limited_sets_retry_after_throttle_and_keeps_retryable(self):
        with mock.patch("src.production.run_school",
                        side_effect=RateLimited("synthetic 429", retry_after=7)):
            summary = _process_pass(self.ctx, 1)

        self.assertFalse(summary["results"][0]["ok"])
        row = self.ctx.queue.get(QID)
        self.assertEqual(row.status, PENDING)
        self.assertEqual(row.attempts, 1)
        self.assertGreaterEqual(self.ctx.queue.throttle_until(), time.time() + 6.5)

    def test_lock_timeout_currently_consumes_business_attempts_and_can_dead_letter(self):
        """Baseline characterization/counterexample.

        Cache-lock contention is an execution-environment wait, not evidence
        that the school's page/model/business processing failed. On 24970c2 the
        generic exception path still calls nack(); with a small attempt budget
        repeated lock timeouts therefore become dead letters.
        """
        self.ctx.close()
        lock_batch = self.tmp / "lock-timeout-live"
        ctx = build_context(make_args(lock_batch, max_attempts=1, lease_seconds=600))
        try:
            ctx.queue.enqueue([queue_item()], VERSION)
            with mock.patch("src.production.run_school",
                            side_effect=LockError("synthetic cache lock timeout")):
                _process_pass(ctx, 1)
            row = ctx.queue.get(QID)
            self.assertEqual(row.status, DEAD)
            self.assertIn("cache lock timeout", row.last_error)
        finally:
            ctx.close()


class LockConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="issue176-locks-"))
        self.lock_path = self.tmp / "consumer.lock"

    def test_waiters_all_enter_critical_section_without_overlap_or_starvation(self):
        holder = BatchLock(self.lock_path, "slow-holder").acquire()
        active = 0
        max_active = 0
        active_lock = threading.Lock()
        entered: list[str] = []
        errors: list[BaseException] = []
        start = threading.Event()

        def worker(index: int) -> None:
            nonlocal active, max_active
            start.wait(2)
            try:
                lock = BatchLock(self.lock_path, f"waiter-{index}")
                acquire_with_wait(lock, timeout=5.0)
                try:
                    with active_lock:
                        active += 1
                        max_active = max(max_active, active)
                    time.sleep(0.01)
                    with active_lock:
                        active -= 1
                        entered.append(f"waiter-{index}")
                finally:
                    lock.release()
            except BaseException as exc:  # pragma: no cover - failure reported below
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        time.sleep(0.15)
        holder.release()
        for thread in threads:
            thread.join(8)

        self.assertEqual(errors, [])
        self.assertEqual(len(entered), 8)
        self.assertEqual(max_active, 1)

    def test_slow_model_phase_does_not_retain_shared_cache_lock(self):
        batch = self.tmp / "slow-model-live"
        ctx = build_context(make_args(batch, lease_seconds=600))
        entered_pipeline = threading.Event()
        release_pipeline = threading.Event()

        def blocked_pipeline(*args, **kwargs):
            entered_pipeline.set()
            self.assertTrue(release_pipeline.wait(5.0))
            return {"validation_ok": True}

        discovery = {
            "qid": QID,
            "expected_name": "Synthetic 176 University",
            "primary": "en",
            "primary_language": "en",
            "languages": ["en"],
            "revisions": {"en": 10},
            "notes": [],
            "language_review_required": False,
            "pages": {},
        }

        try:
            ctx.queue.enqueue([queue_item()], VERSION)
            msg = ctx.queue.claim("slow-worker", 600)
            with mock.patch("src.production.discover", return_value=discovery), \
                 mock.patch("src.production.run_pipeline", side_effect=blocked_pipeline):
                def safe_run_school() -> None:
                    try:
                        run_school(ctx, msg)
                    except Exception:
                        # The synthetic pipeline intentionally lacks checkpoint
                        # artifacts after the blocked call returns; lock release
                        # is the only behavior under test here.
                        pass

                worker = threading.Thread(target=safe_run_school)
                worker.start()
                self.assertTrue(entered_pipeline.wait(5.0))

                cache_lock = BatchLock(ctx.state / "cache.lock", "independent-probe")
                acquire_with_wait(cache_lock, timeout=0.5)
                cache_lock.release()

                release_pipeline.set()
                worker.join(8)
                self.assertFalse(worker.is_alive())
        finally:
            release_pipeline.set()
            ctx.close()


class ConcurrentClaimTests(unittest.TestCase):
    def test_only_one_worker_claims_one_pending_row(self):
        tmp = Path(tempfile.mkdtemp(prefix="issue176-claim-"))
        db = tmp / "queue"
        setup = DurableQueue(db, lease_seconds=60)
        setup.enqueue([queue_item()], VERSION)
        setup.close()

        claims: list[str | None] = []
        claim_lock = threading.Lock()
        barrier = threading.Barrier(8)

        def claimer(index: int) -> None:
            queue = DurableQueue(db, lease_seconds=60)
            try:
                barrier.wait(5)
                message = queue.claim(f"worker-{index}", 60)
                with claim_lock:
                    claims.append(message.qid if message else None)
            finally:
                queue.close()

        threads = [threading.Thread(target=claimer, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(8)

        self.assertEqual([qid for qid in claims if qid], [QID])
        self.assertEqual(len(claims), 8)


class StatusReconciliationGapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="issue176-status-"))
        self.batch = self.tmp / "status-live"
        self.ctx = build_context(make_args(self.batch, lease_seconds=600))
        self.ctx.queue.enqueue([queue_item()], VERSION)

    def tearDown(self):
        self.ctx.close()

    def test_raw_school_status_counts_historical_runs_and_hides_current_dead_attempt(self):
        # An older valid artifact remains on disk after a newer attempt fails.
        # Queue truth is DEAD; raw run-meta aggregation still reports both.
        write_meta(self.ctx.schools, "old-complete", "complete", "2026-12-23T00:00:00Z")
        write_meta(
            self.ctx.schools,
            "new-failed",
            "failed",
            "2026-12-23T01:00:00Z",
            validation_ok=False,
        )
        self.ctx.queue._conn.execute(  # noqa: SLF001 - deterministic terminal attempt
            "UPDATE messages SET max_attempts=1 WHERE qid=?", (QID,)
        )
        self.ctx.queue._conn.commit()  # noqa: SLF001
        msg = self.ctx.queue.claim("worker", 600)
        self.ctx.queue.nack(msg.qid, "synthetic terminal failure", owner="worker")

        raw = _school_status(self.ctx)
        self.assertEqual(raw, Counter({"complete": 1, "failed": 1}))
        self.assertEqual(self.ctx.queue.get(QID).status, DEAD)

        health = _health(self.ctx)
        self.assertEqual(health["queue"]["counts"].get(DEAD), 1)
        self.assertEqual(health["schools"], {"complete": 1, "failed": 1})

    @unittest.expectedFailure
    def test_status_page_should_expose_latest_attempt_separately_from_valid_artifact(self):
        """Desired post-fix reconciliation contract.

        The status page should not make an operator choose between queue DEAD
        and an old complete directory. It needs separate latest-attempt and
        latest-valid-artifact projections. This fails on 24970c2 because
        ``_health`` only exposes the historical Counter.
        """
        write_meta(self.ctx.schools, "old-complete", "complete", "2026-12-23T00:00:00Z")
        write_meta(
            self.ctx.schools,
            "new-failed",
            "failed",
            "2026-12-23T01:00:00Z",
            validation_ok=False,
        )
        health = _health(self.ctx)
        self.assertIn("latest_school_attempts", health)
        self.assertEqual(health["latest_school_attempts"][QID]["status"], "failed")
        self.assertEqual(health["latest_valid_school_runs"][QID]["status"], "complete")


if __name__ == "__main__":
    unittest.main(verbosity=2)
