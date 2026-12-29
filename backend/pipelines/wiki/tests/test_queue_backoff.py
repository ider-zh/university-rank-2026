"""Queue durability: real backoff, atomic claim, owner checks, no clobbering."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.pipelines.wiki.durable_queue import DONE, PENDING, DurableQueue


class Clock:
    def __init__(self, start: float = 1000.0):
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def item(qid="Q1", rev=10, version="a"):
    return {"qid": qid, "expected_name": "Example", "revisions": {"en": rev}, "version": version}


class QueueBackoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.clock = Clock()

    def queue(self, **kw):
        return DurableQueue(self.tmp / "q", max_attempts=3, lease_seconds=10, now=self.clock, **kw)

    def test_pending_backoff_is_not_claimable_early(self):
        queue = self.queue()
        queue.enqueue([item()], "v1")
        msg = queue.claim("worker", 10)
        self.assertIsNotNone(msg)
        self.assertEqual(queue.nack(msg.qid, "transient"), PENDING)
        self.assertIsNone(queue.claim("worker", 10))  # still backing off
        self.clock.advance(10)
        self.assertIsNotNone(queue.claim("worker", 10))

    def test_repeat_enqueue_same_digest_keeps_backoff(self):
        queue = self.queue()
        queue.enqueue([item()], "v1")
        msg = queue.claim("worker", 10)
        queue.nack(msg.qid, "boom")
        due = queue.get(msg.qid).lease_expires_at
        counts = queue.enqueue([item()], "v1")
        self.assertEqual(counts["unchanged"], 1)
        self.assertEqual(queue.get(msg.qid).status, PENDING)
        self.assertEqual(queue.get(msg.qid).lease_expires_at, due)

    def test_live_lease_is_never_overwritten(self):
        queue = self.queue()
        queue.enqueue([item(rev=10)], "v1")
        msg = queue.claim("worker", 10)
        counts = queue.enqueue([item(rev=11)], "v1")  # revision advanced mid-run
        self.assertEqual(counts["leased_skipped"], 1)
        row = queue.get(msg.qid)
        self.assertEqual(row.status, "leased")
        self.assertEqual(row.lease_owner, "worker")
        self.assertEqual(row.revisions, {"en": 10})

    def test_owner_verified_ack_and_nack(self):
        queue = self.queue()
        queue.enqueue([item()], "v1")
        msg = queue.claim("worker-a", 10)
        self.assertFalse(queue.ack(msg.qid, "v1", {"en": 10}, owner="worker-b"))
        self.assertEqual(queue.get(msg.qid).status, "leased")
        self.assertTrue(queue.ack(msg.qid, "v1", {"en": 10}, owner="worker-a"))
        self.assertEqual(queue.get(msg.qid).status, DONE)

    def test_global_throttle_defers_every_claim(self):
        queue = self.queue()
        queue.enqueue([item("Q1"), item("Q2")], "v1")
        queue.set_throttle(5)
        self.assertIsNone(queue.claim("worker", 10))
        self.clock.advance(6)
        self.assertIsNotNone(queue.claim("worker", 10))

    def test_dead_letter_is_not_revived_by_same_digest(self):
        queue = self.queue()
        queue.enqueue([item()], "v1")
        for _ in range(3):
            msg = queue.claim("worker", 10)
            queue.nack(msg.qid, "boom")
            self.clock.advance(100)
        self.assertEqual(queue.get("Q1").status, "dead")
        counts = queue.enqueue([item()], "v1")
        self.assertEqual(counts["unchanged"], 1)
        self.assertEqual(queue.get("Q1").status, "dead")

    def test_changed_digest_after_backoff_requeues_once(self):
        queue = self.queue()
        queue.enqueue([item(rev=10)], "v1")
        msg = queue.claim("worker", 10)
        queue.nack(msg.qid, "boom")
        self.clock.advance(100)
        counts = queue.enqueue([item(rev=12)], "v1")
        self.assertEqual(counts["updated"], 1)
        row = queue.get("Q1")
        self.assertEqual(row.status, PENDING)
        self.assertEqual(row.attempts, 0)
        self.assertEqual(row.revisions, {"en": 12})


if __name__ == "__main__":
    unittest.main()
