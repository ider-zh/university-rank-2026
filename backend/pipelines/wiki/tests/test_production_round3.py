"""Round-3 production driver tests: persisted input/time, event contract (offline)."""

from __future__ import annotations

import argparse
import json
import tempfile
import unittest
from pathlib import Path

from backend.pipelines.wiki.fields import EXTRACTION_VERSION
from backend.pipelines.wiki.importer import import_ranking
from backend.pipelines.wiki.production import build_context, run_school, _drop_orphan_observations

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


class RunSchoolPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.batch = self.tmp / "batch"
        self.ctx = build_context(make_args(self.batch))
        self.items = import_ranking(FIXTURES / "ranking.json")

    def tearDown(self):
        self.ctx.close()

    def _claim(self, item):
        self.ctx.queue.enqueue([item.as_item()], EXTRACTION_VERSION)
        return self.ctx.queue.claim("test-227", 600.0)

    def test_persists_first_input_and_time_stable_across_runs(self):
        item = self.items[0]
        msg = self._claim(item)
        result = run_school(self.ctx, msg)
        self.assertTrue(result["ok"], result)
        meta_path = (self.batch / "schools" / item.qid / result["fingerprint"]
                     / "run-meta.json")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(meta["status"], "complete")
        self.assertIn("input", meta)
        self.assertEqual(meta["input"]["qid"], item.qid)
        started = meta["started_at"]

        # Re-enqueue and re-run: the validated dir is reused; first time/input
        # survive instead of being regenerated on the retry.
        msg2 = self._claim(item)
        result2 = run_school(self.ctx, msg2)
        self.assertTrue(result2["reused"])
        meta2 = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(meta2["started_at"], started)
        self.assertEqual(meta2["input"], meta["input"])

    def test_emits_task_and_accepted_output_after_validation(self):
        item = self.items[0]
        msg = self._claim(item)
        result = run_school(self.ctx, msg)
        self.assertTrue(result["ok"], result)
        kinds = [e["kind"] for e in self.ctx.emitter.events]
        self.assertIn("task", kinds)
        task = next(e for e in self.ctx.emitter.events if e["kind"] == "task")
        self.assertIsInstance(task["ok"], bool)
        self.assertTrue(task["ok"])
        # Accepted observations/candidates/tags are reported as output after
        # validation; stable ids carry qid+fp so retries dedupe on the receiver.
        outputs = [e for e in self.ctx.emitter.events if e["kind"] == "output"]
        self.assertTrue(outputs)
        for event in outputs:
            self.assertIn(event["action"], ("added", "updated"))
            self.assertGreaterEqual(event["count"], 1)
            self.assertNotIn("unchanged", event["id"])


class OrphanObservationTests(unittest.TestCase):
    def test_drops_observations_without_resolving_evidence(self):
        records = {
            "ev-1": {"id": "ev-1", "kind": "Evidence"},
            "obs-bound": {"id": "obs-bound", "kind": "Observation", "evidence_ids": ["ev-1"]},
            "obs-orphan": {"id": "obs-orphan", "kind": "Observation", "evidence_ids": ["ev-missing"]},
            "obs-no-evidence": {"id": "obs-no-evidence", "kind": "Observation", "evidence_ids": []},
        }
        _drop_orphan_observations(records)
        self.assertEqual(set(records), {"ev-1", "obs-bound"})

    def test_keeps_observation_bound_to_any_present_evidence(self):
        records = {
            "ev-a": {"id": "ev-a", "kind": "Evidence"},
            "ev-b": {"id": "ev-b", "kind": "Evidence"},
            "obs": {"id": "obs", "kind": "Observation", "evidence_ids": ["ev-a", "ev-b"]},
        }
        _drop_orphan_observations(records)
        self.assertEqual(set(records), {"ev-a", "ev-b", "obs"})


if __name__ == "__main__":
    unittest.main()
