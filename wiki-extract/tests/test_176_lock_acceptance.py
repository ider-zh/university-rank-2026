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
import hashlib
import json
import tempfile
import threading
import time
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import src
from src.adapters import CachedWikipediaAdapter, Page, RateLimited
from src.importer import import_ranking
from src.atomicio import atomic_write_text
from src.cache_locks import CacheKeyLocks
from src.locks import BatchLock, CacheContention, LockError
from src.model import select as model_select
from src.production import (
    LeaseFenced,
    _attempt_directory,
    _health,
    _process_pass,
    _promote_attempt_directory,
    _school_status,
    build_context,
    run_school,
)
from src.queue import DEAD, DONE, LEASED, PENDING, DurableQueue, digest_item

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

    def test_confirmed_cache_contention_defers_without_business_attempt(self):
        self.queue.enqueue([queue_item()], VERSION)
        self.queue.claim("worker", 10)

        status = self.queue.defer_cache_contention(
            QID, "cache_key: synthetic wait", owner="worker"
        )

        self.assertEqual(status, PENDING)
        row = self.queue.get(QID)
        self.assertEqual(row.status, PENDING)
        self.assertEqual(row.attempts, 0)
        self.assertEqual(row.defer_count, 1)
        self.assertIsNone(row.lease_owner)
        self.assertGreater(row.lease_expires_at, self.clock_value)
        self.assertIn("CACHE_BUSY", row.last_error)

        self.assertIsNone(self.queue.claim("worker", 10))
        self.advance(301)
        retried = self.queue.claim("worker-2", 10)
        self.assertIsNotNone(retried)
        self.assertEqual(retried.attempts, 0)

    def test_defer_is_owner_fenced(self):
        self.queue.enqueue([queue_item()], VERSION)
        old = self.queue.claim("old", 10)
        self.advance(11)
        self.queue.recover_expired()
        new = self.queue.claim("new", 10)

        status = self.queue.defer_cache_contention(
            old.qid, "late old worker", owner=old.lease_owner
        )

        self.assertEqual(status, LEASED)
        row = self.queue.get(QID)
        self.assertEqual(row.lease_owner, "new")
        self.assertEqual(row.defer_count, 0)
        self.assertEqual(row.updated_at, new.updated_at)

    def test_expired_same_owner_and_same_name_reclaim_fence_all_commit_paths(self):
        self.queue.enqueue([queue_item(revision=10)], VERSION)
        old = self.queue.claim("production-227", 1)
        self.advance(2)
        digest = digest_item(queue_item(revision=10), VERSION)

        # Expiry alone must make all three terminal commits fail atomically even
        # before recover_expired changes the row owner/generation.
        self.assertFalse(self.queue.ack(
            old.qid, VERSION, {"en": 10}, owner=old.lease_owner,
            lease_token=old.lease_token, digest=digest,
        ))
        self.assertEqual(self.queue.nack(
            old.qid, "late nack", owner=old.lease_owner,
            lease_token=old.lease_token,
        ), LEASED)
        self.assertEqual(self.queue.defer_cache_contention(
            old.qid, "late defer", owner=old.lease_owner,
            lease_token=old.lease_token,
        ), LEASED)
        expired = self.queue.get(QID)
        self.assertEqual(expired.lease_owner, "production-227")
        self.assertEqual(expired.attempts, 0)
        self.assertEqual(expired.defer_count, 0)

        self.assertEqual(self.queue.recover_expired(), 1)
        reclaimed = self.queue.claim("production-227", 10)
        self.assertEqual(reclaimed.lease_owner, "production-227")
        self.assertNotEqual(reclaimed.lease_token, old.lease_token)
        self.assertGreater(reclaimed.lease_generation, old.lease_generation)

        # Same logical owner name is not a capability: the old token from the
        # prior generation cannot ack/nack/defer the new live lease.
        self.assertFalse(self.queue.ack(
            old.qid, VERSION, {"en": 10}, owner=old.lease_owner,
            lease_token=old.lease_token, digest=digest,
        ))
        self.assertEqual(self.queue.nack(
            old.qid, "stale nack", owner=old.lease_owner,
            lease_token=old.lease_token,
        ), LEASED)
        self.assertEqual(self.queue.defer_cache_contention(
            old.qid, "stale defer", owner=old.lease_owner,
            lease_token=old.lease_token,
        ), LEASED)

        self.assertIsNone(self.queue.protect_artifact_promotion(
            old.qid, owner=old.lease_owner, lease_token=old.lease_token
        ))
        self.assertEqual(self.queue.protect_artifact_promotion(
            reclaimed.qid, owner=reclaimed.lease_owner,
            lease_token=reclaimed.lease_token, grace_seconds=2,
        ), reclaimed.lease_generation)

        current = self.queue.get(QID)
        self.assertEqual(current.status, LEASED)
        self.assertEqual(current.lease_token, reclaimed.lease_token)
        self.assertEqual(current.lease_generation, reclaimed.lease_generation)
        self.assertEqual(current.attempts, 0)
        self.assertEqual(current.defer_count, 0)

        # The current token remains usable; fencing does not lock out the owner.
        self.assertTrue(self.queue.ack(
            reclaimed.qid, VERSION, {"en": 10}, owner=reclaimed.lease_owner,
            lease_token=reclaimed.lease_token, digest=digest,
        ))


class AttemptPromotionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="issue176-attempts-"))
        self.schools = self.tmp / "schools"
        self.state = self.tmp / "state"
        self.schools.mkdir()
        self.state.mkdir()
        self.ctx = types.SimpleNamespace(
            schools=self.schools, state=self.state, owner="production-227"
        )

    def _attempt(self, qid: str, fp: str, generation: int, token: str) -> Path:
        msg = types.SimpleNamespace(lease_generation=generation, lease_token=token)
        path = _attempt_directory(self.ctx, qid, fp, msg)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _meta(self, path: Path, generation: int, status: str = "complete") -> None:
        path.mkdir(parents=True, exist_ok=True)
        (path / "run-meta.json").write_text(json.dumps({
            "qid": QID,
            "fingerprint": "fp176",
            "status": status,
            "validation": {"ok": status == "complete"},
            "lease_generation": generation,
            "marker": f"g{generation}",
        }), encoding="utf-8")
        (path / "records.jsonl").write_text(f'{{"generation":{generation}}}\n',
                                           encoding="utf-8")

    def test_attempt_directory_is_isolated_from_stable_fingerprint_dir(self):
        attempt = self._attempt(QID, "fp176", 3, "abcdef123456")
        self.assertEqual(attempt.parent.name, ".attempts")
        self.assertNotEqual(attempt.parent.parent.name, "fp176")
        self.assertFalse((self.schools / QID / "fp176").exists())

    def test_valid_generation_promotes_attempt_to_stable_directory(self):
        src = self._attempt(QID, "fp176", 1, "token-old")
        self._meta(src, 1)
        dst = self.schools / QID / "fp176"

        _promote_attempt_directory(
            self.ctx, src, dst, qid=QID, fingerprint="fp176", generation=1
        )

        self.assertTrue((dst / "run-meta.json").is_file())
        self.assertEqual(json.loads((dst / "run-meta.json").read_text("utf-8"))["marker"], "g1")
        self.assertFalse(src.exists())

    def test_older_generation_cannot_overwrite_newer_promoted_attempt(self):
        old_src = self._attempt(QID, "fp176", 1, "token-old")
        self._meta(old_src, 1)
        stable = self.schools / QID / "fp176"
        self._meta(stable, 2)
        (stable / "newer-success.txt").write_text("winner", encoding="utf-8")

        with self.assertRaises(LeaseFenced):
            _promote_attempt_directory(
                self.ctx, old_src, stable, qid=QID, fingerprint="fp176", generation=1
            )

        self.assertEqual((stable / "newer-success.txt").read_text("utf-8"), "winner")
        self.assertEqual(json.loads((stable / "run-meta.json").read_text("utf-8"))["marker"], "g2")
        self.assertTrue(old_src.exists(), "rejected promotion must leave attempt artifacts for audit")


class RunSchoolPromotionFenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="issue176-run-fence-"))
        self.batch = self.tmp / "live"
        self.ctx = build_context(make_args(self.batch, lease_seconds=600))
        self.item = import_ranking(ROOT / "fixtures" / "production" / "ranking.json")[0]
        self.ctx.queue.enqueue([self.item.as_item()], VERSION)
        self.msg = self.ctx.queue.claim("test-176", 600)

    def tearDown(self):
        self.ctx.close()

    def test_lost_promotion_fence_leaves_attempt_isolated_and_does_not_ack(self):
        with mock.patch.object(
            self.ctx.queue, "protect_artifact_promotion", return_value=None
        ), mock.patch.object(self.ctx.queue, "ack") as ack:
            with self.assertRaises(LeaseFenced):
                run_school(self.ctx, self.msg)

        qid_dir = self.ctx.schools / self.item.qid
        promoted_metas = list(qid_dir.glob("*/run-meta.json"))
        attempt_metas = list(qid_dir.glob(".attempts/*/run-meta.json"))
        self.assertEqual(promoted_metas, [])
        self.assertEqual(len(attempt_metas), 1)

        meta = json.loads(attempt_metas[0].read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "complete")
        self.assertEqual(meta["promotion_state"], "rejected_lease")
        self.assertEqual(meta["lease_generation"], self.msg.lease_generation)
        self.assertTrue((attempt_metas[0].parent / "records.jsonl").is_file())

        row = self.ctx.queue.get(self.item.qid)
        self.assertEqual(row.status, LEASED)
        self.assertEqual(row.lease_token, self.msg.lease_token)
        ack.assert_not_called()
        self.assertFalse([e for e in self.ctx.emitter.events if e["kind"] == "task"])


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

    def test_confirmed_cache_contention_is_deferred_without_attempt_or_dead_letter(self):
        self.ctx.close()
        batch = self.tmp / "cache-busy-live"
        ctx = build_context(make_args(batch, max_attempts=1, lease_seconds=600))
        try:
            ctx.queue.enqueue([queue_item()], VERSION)
            with mock.patch("src.production.run_school",
                            side_effect=CacheContention("synthetic key wait",
                                                        scope="cache_key")):
                summary = _process_pass(ctx, 1)

            result = summary["results"][0]
            self.assertEqual(result["deferred"], "cache_contention")
            self.assertEqual(result["run_id"], ctx.run_id)
            row = ctx.queue.get(QID)
            self.assertEqual(row.status, PENDING)
            self.assertEqual(row.attempts, 0)
            self.assertEqual(row.defer_count, 1)
            self.assertGreater(row.lease_expires_at, time.time())
            self.assertIn("CACHE_BUSY[cache_key]", row.last_error)
        finally:
            ctx.close()

    def test_unclassified_lock_error_still_uses_business_retry_path(self):
        """Only explicitly classified cache contention may bypass nack()."""
        self.ctx.close()
        lock_batch = self.tmp / "unknown-lock-live"
        ctx = build_context(make_args(lock_batch, max_attempts=1, lease_seconds=600))
        try:
            ctx.queue.enqueue([queue_item()], VERSION)
            with mock.patch("src.production.run_school",
                            side_effect=LockError("synthetic unknown lock failure")):
                _process_pass(ctx, 1)
            row = ctx.queue.get(QID)
            self.assertEqual(row.status, DEAD)
            self.assertEqual(row.defer_count, 0)
            self.assertIn("unknown lock failure", row.last_error)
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


class CacheAtomicityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="issue176-cache-"))
        self.cache = self.tmp / "cache"

    def _page(self, title: str, revision: int = 10) -> Page:
        body = f"wikitext body for {title} revision {revision}\n"
        return Page(
            language="en", title=title, page_id=revision, revision_id=revision,
            source_url="https://example.invalid/", retrieved_at="2026-12-23T00:00:00Z",
            body=body, body_sha256=hashlib.sha256(body.encode()).hexdigest(),
        )

    def test_concurrent_distinct_titles_preserve_every_index_entry(self):
        class Inner:
            version = "fake-test"

            def __init__(self):
                self.calls = 0
                self.lock = threading.Lock()

            def peek_revision(self, language, title):
                return 10

            def get_wikipedia(self, language, title):
                with self.lock:
                    self.calls += 1
                time.sleep(0.01)
                return test_case._page(title)

        test_case = self
        inner = Inner()
        errors = []

        def worker(index):
            try:
                adapter = CachedWikipediaAdapter(inner, test_case.cache, owner=f"w{index}")
                adapter.get_wikipedia("en", f"Concurrent {index}")
            except BaseException as exc:  # pragma: no cover - reported by join assertion
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)

        self.assertEqual(errors, [])
        self.assertEqual(inner.calls, 8)
        index = json.loads((self.cache / "wikipedia" / "_index.json").read_text("utf-8"))
        self.assertEqual(len(index), 8)
        pages = list((self.cache / "wikipedia" / "en").glob("*.json"))
        self.assertEqual(len(pages), 8)

    def test_same_title_concurrent_misses_single_flight_fetch(self):
        class Inner:
            version = "fake-test"

            def __init__(self):
                self.calls = 0
                self.lock = threading.Lock()

            def peek_revision(self, language, title):
                return 10

            def get_wikipedia(self, language, title):
                with self.lock:
                    self.calls += 1
                time.sleep(0.05)
                return test_case._page(title)

        test_case = self
        inner = Inner()
        errors = []

        def worker(index):
            try:
                adapter = CachedWikipediaAdapter(inner, test_case.cache, owner=f"same-{index}")
                page = adapter.get_wikipedia("en", "Same Title")
                self.assertEqual(page.revision_id, 10)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)

        self.assertEqual(errors, [])
        self.assertEqual(inner.calls, 1)
        index = json.loads((self.cache / "wikipedia" / "_index.json").read_text("utf-8"))
        self.assertEqual(index, {"en\0Same Title": 10})

    def test_atomic_writers_use_unique_temporary_files_and_leave_no_partials(self):
        target = self.cache / "model" / "same-key.json"
        target.parent.mkdir(parents=True)

        errors = []

        def worker(index):
            try:
                atomic_write_text(target, json.dumps({"writer": index, "ok": True}))
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)

        self.assertEqual(errors, [])
        data = json.loads(target.read_text("utf-8"))
        self.assertTrue(data["ok"])
        leftovers = [p.name for p in target.parent.iterdir()
                     if p != target and p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_same_model_prompt_key_is_single_flighted_and_written_once(self):
        blocks = [{
            "language": "en", "title": "Same Model Page", "revision_id": 10,
            "body": "No countable row in this deterministic concurrency test.",
            "evidence_id": "ev-176",
        }]
        errors = []

        def worker():
            try:
                model_select(
                    "facts", "test instruction", QID, blocks, [], self.cache, False
                )
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        with mock.patch("src.model.local_call") as local_call:
            local_call.return_value = ({"facts": []}, [], {})
            threads = [threading.Thread(target=worker) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)

        self.assertEqual(errors, [])
        self.assertEqual(local_call.call_count, 1)
        self.assertEqual(len(list((self.cache / "facts").glob("*.json"))), 1)

    def test_key_lock_timeout_is_classified_cache_contention(self):
        locks = CacheKeyLocks(self.cache / ".locks", "waiter", wait=0.05, poll=0.01)
        holder_path = locks.lock_path("model", "facts:same")
        holder = BatchLock(holder_path, "holder").acquire()
        try:
            with self.assertRaises(CacheContention) as caught:
                with locks.acquire("model", "facts:same"):
                    pass
            self.assertEqual(caught.exception.scope, "cache_key")
        finally:
            holder.release()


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
