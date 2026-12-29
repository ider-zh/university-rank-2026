"""End-to-end consumer, seal, baseline dedup and rollback tests (synthetic)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from backend.pipelines.wiki.batch import rollback_candidates, seal_batch, validate_batch
from backend.pipelines.wiki.consumer import Consumer, scan_queue
from backend.pipelines.wiki.profile_store import ProfileStore
from backend.pipelines.wiki.durable_queue import DurableQueue
from backend.pipelines.wiki.status_events import Emitter

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "fixtures" / "profile" / "responses.json"
ROSTER = ROOT / "fixtures" / "profile" / "roster.json"


def roster_items() -> list[dict]:
    return json.loads(ROSTER.read_text(encoding="utf-8"))["items"]


class ConsumerEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.batch = self.tmp / "batch"
        self.queue = DurableQueue(self.batch / "state" / "queue")
        self.emitter = Emitter("local", db_path=self.batch / "status" / "events.db",
                               event_log_path=self.batch / "status-events.jsonl")
        self.consumer = Consumer(
            self.batch, queue=self.queue, emitter=self.emitter,
            adapter_name="fixture", fixture_path=FIXTURE,
            facts_extractor="fixture", profile_extractor="fixture", batch_size=8,
        )
        scan_queue(self.queue, roster_items())

    def tearDown(self):
        self.queue.close()
        self.emitter.close()

    def test_consume_processes_all_and_seals_valid_batch(self):
        summary = self.consumer.run_pass()
        self.assertEqual(summary["processed"], 3)
        self.assertEqual(self.queue.counts()["done"], 3)
        self.assertEqual(self.queue.counts()["pending"], 0)

        store = ProfileStore(self.batch)
        self.assertGreater(len(store.load_candidates()), 0)
        report = validate_batch(self.batch)
        self.assertTrue(report["ok"], report)

        proof = seal_batch(self.batch)
        self.assertTrue(proof["validation"]["ok"], proof["validation"])
        self.assertEqual(proof["model"], "newapi/qwen4-35b-a3b")
        self.assertFalse(proof["cloud_fallback"])
        self.assertEqual(proof["release_writes"], 0)
        self.assertEqual(proof["partitions"]["candidate"], "candidates/")

    def test_second_pass_is_idempotent(self):
        self.consumer.run_pass()
        after_first = ProfileStore(self.batch).load_candidates()
        summary = self.consumer.run_pass()
        self.assertEqual(summary["processed"], 0)
        after_second = ProfileStore(self.batch).load_candidates()
        self.assertEqual([r["id"] for r in after_first], [r["id"] for r in after_second])

    def test_health_report_pinned_model_and_no_cloud(self):
        self.consumer.run_pass()
        health = self.consumer.health()
        self.assertEqual(health["model"], "newapi/qwen4-35b-a3b")
        self.assertFalse(health["cloud_fallback"])
        self.assertIn("queue", health)
        self.assertEqual(health["queue"]["counts"]["done"], 3)

    def test_baseline_diff_does_not_recompute_pilot(self):
        self.consumer.run_pass()
        seal_batch(self.batch)
        # Copy current sealed batch as the prior baseline.
        import shutil
        baseline = self.tmp / "baseline"
        shutil.copytree(self.batch, baseline)
        proof = seal_batch(self.batch, baseline_dir=baseline)
        self.assertEqual(proof["baseline"]["diff"]["added"], [])
        self.assertGreaterEqual(len(proof["baseline"]["diff"]["unchanged"]), 1)

    def test_rollback_candidates_clears_partition(self):
        self.consumer.run_pass()
        self.assertGreater(len(ProfileStore(self.batch).load_candidates()), 0)
        result = rollback_candidates(self.batch)
        self.assertTrue(result["cleared"])
        self.assertEqual(ProfileStore(self.batch).load_candidates(), [])


if __name__ == "__main__":
    unittest.main()
