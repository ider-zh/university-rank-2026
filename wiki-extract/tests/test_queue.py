"""Durable queue tests: lease, backoff, isolation, resume, rollback."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.queue import DEAD, DurableQueue, PENDING, backoff_seconds


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def item(qid: str, revisions: dict | None = None) -> dict:
    return {"qid": qid, "expected_name": f"School {qid}", "reason": "zh_sitelink",
            "revisions": revisions or {}}


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.clock = Clock()
        self.queue = DurableQueue(self.tmp, max_attempts=3, lease_seconds=10, now=self.clock)

    def tearDown(self):
        self.queue.close()

    def test_enqueue_is_idempotent_and_detects_change(self):
        first = self.queue.enqueue([item("Q1"), item("Q2")], "profile-v1")
        self.assertEqual(first, {"added": 2, "updated": 0, "unchanged": 0})
        second = self.queue.enqueue([item("Q1"), item("Q2")], "profile-v1")
        self.assertEqual(second["unchanged"], 2)
        changed = self.queue.enqueue([item("Q1", {"en": 999})], "profile-v1")
        self.assertEqual(changed["updated"], 1)

    def test_lease_expires_and_recovers(self):
        self.queue.enqueue([item("Q1")], "profile-v1")
        msg = self.queue.claim("worker-a")
        self.assertIsNotNone(msg)
        self.assertEqual(self.queue.counts()["leased"], 1)
        self.assertIsNone(self.queue.claim("worker-b"))
        self.clock.advance(11)
        self.queue.recover_expired()
        msg2 = self.queue.claim("worker-b")
        self.assertEqual(msg2.qid, "Q1")

    def test_ack_done_and_nack_backoff(self):
        self.queue.enqueue([item("Q1"), item("Q2")], "profile-v1")
        m1 = self.queue.claim("w")
        self.queue.ack(m1.qid, "profile-v1", m1.revisions)
        self.assertEqual(self.queue.counts()["done"], 1)

        m2 = self.queue.claim("w")
        status = self.queue.nack(m2.qid, "boom")
        self.assertEqual(status, PENDING)
        self.assertEqual(self.queue.get(m2.qid).attempts, 1)
        self.assertGreater(self.queue.get(m2.qid).lease_expires_at, self.clock())

    def test_dead_letter_after_max_attempts(self):
        self.queue.enqueue([item("Q1")], "profile-v1")
        for attempt in range(3):
            if attempt:
                self.clock.advance(301)
            self.assertIsNotNone(self.queue.claim("w"))
            status = self.queue.nack("Q1", "boom")
        self.assertEqual(status, DEAD)
        self.assertEqual(self.queue.counts()["dead"], 1)

    def test_resume_after_restart(self):
        self.queue.enqueue([item("Q1")], "profile-v1")
        msg = self.queue.claim("w")
        self.queue.ack(msg.qid, "profile-v1", msg.revisions)
        self.queue.close()
        reopened = DurableQueue(self.tmp, now=self.clock)
        self.assertEqual(reopened.counts()["done"], 1)
        reopened.close()

    def test_rollback_returns_done_to_pending(self):
        self.queue.enqueue([item("Q1")], "profile-v1")
        msg = self.queue.claim("w")
        self.queue.ack(msg.qid, "profile-v1", msg.revisions)
        result = self.queue.rollback("profile-v1")
        self.assertEqual(result["rolled_back"], 1)
        self.assertEqual(self.queue.counts()[PENDING], 1)

    def test_backoff_is_capped_and_exponential(self):
        self.assertEqual(backoff_seconds(0), 2.0)
        self.assertEqual(backoff_seconds(1), 4.0)
        self.assertEqual(backoff_seconds(10, cap=300.0), 300.0)


if __name__ == "__main__":
    unittest.main()
