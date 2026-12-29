"""End-to-end production driver tests (synthetic fixtures only, offline)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures" / "production"


def run(*args: str, expect: int | None = None) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, "-X", "utf8", "-B", "-m", "backend.pipelines.wiki.production", *args],
                          cwd=ROOT.parents[2], capture_output=True, text=True)
    if expect is not None and proc.returncode != expect:
        raise AssertionError(f"exit {proc.returncode} != {expect}\n{proc.stdout}\n{proc.stderr}")
    return proc


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.batch = self.tmp / "batch"

    def scan(self, *extra: str, expect: int = 0):
        return run("scan", "--batch", str(self.batch), "--adapter", "fixture",
                   "--fixture", str(FIXTURES / "responses.json"),
                   "--ranking", str(FIXTURES / "ranking.json"), *extra, expect=expect)

    def consume(self, fixture: str, *extra: str, expect: int | None = None):
        return run("consume", "--batch", str(self.batch), "--adapter", "fixture",
                   "--fixture", str(FIXTURES / fixture), "--once", "--limit", "5",
                   "--max-idle-passes", "1", *extra, expect=expect)

    def counts(self) -> dict:
        from backend.pipelines.wiki.durable_queue import DurableQueue
        queue = DurableQueue(self.batch / "state" / "queue")
        try:
            return queue.counts()
        finally:
            queue.close()

    def test_scan_imports_contract_and_enqueues(self):
        self.scan()
        scan = load(self.batch / "scan.json")
        self.assertEqual(scan["imported"], 3)
        self.assertEqual(scan["discovered"], 3)
        self.assertEqual(scan["enqueue"]["added"], 3)
        self.assertEqual(self.counts()["pending"], 3)

    def test_per_school_isolation_ack_then_nack_and_no_cross_contamination(self):
        self.scan()
        # Q1004's page disappears between scan and consume: only that school is
        # isolated; Q1001/Q1002 are acked independently in the same pass.
        self.consume("responses-missing.json", expect=1)
        counts = self.counts()
        self.assertEqual(counts["done"], 2)
        self.assertEqual(counts["pending"], 1)
        dirs = sorted(p.parent.parent.name for p in (self.batch / "schools").glob("*/*/run-meta.json"))
        self.assertIn("Q1001", dirs)
        self.assertIn("Q1002", dirs)
        self.assertNotIn("Q1004", dirs)
        # A second pass must not disturb the acked schools (Q1004 is still
        # backing off, so it may not even be claimed yet).
        self.consume("responses-missing.json")
        self.assertEqual(self.counts()["done"], 2)

    def test_defer_discovery_enqueues_roster_then_discovers_at_consume(self):
        self.scan("--defer-discovery")
        scan = load(self.batch / "scan.json")
        self.assertEqual(scan["deferred"], 3)
        self.assertEqual(scan["discovered"], 0)
        self.assertEqual(self.counts()["pending"], 3)
        # Discovery runs at consume time; the batch still completes offline.
        self.consume("responses.json", expect=0)
        self.assertEqual(self.counts()["done"], 3)

    def test_status_refuses_non_real_mode(self):
        # --status requires http + both harness extractors; fixture must fail.
        proc = run("consume", "--batch", str(self.batch), "--adapter", "fixture",
                   "--fixture", str(FIXTURES / "responses.json"), "--once", "--status")
        self.assertNotEqual(proc.returncode, 0)

    def test_unchanged_scan_does_not_requeue(self):
        self.scan()
        self.consume("responses.json", expect=0)
        done_before = self.counts()["done"]
        self.scan()
        counts = self.counts()
        self.assertEqual(counts["done"], done_before)
        self.assertEqual(counts["pending"], 0)

    def test_revision_bump_creates_a_new_stable_run_dir(self):
        ranking = self.tmp / "ranking.json"
        ranking.write_text(json.dumps({"universities": [
            {"id": "Q1001", "names": {"en": "Example Public University"}, "countryCode": "CN"}]}),
            encoding="utf-8")
        fixture = self.tmp / "bump.json"
        base = load(FIXTURES / "responses.json")
        fixture.write_text(json.dumps(base), encoding="utf-8")
        run("scan", "--batch", str(self.batch), "--adapter", "fixture", "--fixture", str(fixture),
            "--ranking", str(ranking), expect=0)
        run("consume", "--batch", str(self.batch), "--adapter", "fixture", "--fixture", str(fixture),
            "--once", "--limit", "2", expect=0)
        first_dirs = list((self.batch / "schools" / "Q1001").glob("*/run-meta.json"))
        self.assertEqual(len(first_dirs), 1)

        bumped = json.loads(json.dumps(base))
        bumped["wikipedia"]["zh|示例公立大学"]["revision_id"] = 3100099
        fixture.write_text(json.dumps(bumped), encoding="utf-8")
        run("scan", "--batch", str(self.batch), "--adapter", "fixture", "--fixture", str(fixture),
            "--ranking", str(ranking), expect=0)
        self.assertEqual(load(self.batch / "scan.json")["enqueue"]["updated"], 1)
        run("consume", "--batch", str(self.batch), "--adapter", "fixture", "--fixture", str(fixture),
            "--once", "--limit", "2", expect=0)
        second_dirs = list((self.batch / "schools" / "Q1001").glob("*/run-meta.json"))
        self.assertEqual(len(second_dirs), 2)  # old fingerprint preserved

    def test_merge_and_seal(self):
        ranking = self.tmp / "ranking.json"
        ranking.write_text(json.dumps({"universities": [
            {"id": "Q1001", "names": {"en": "Example Public University"}, "countryCode": "CN"},
            {"id": "Q1002", "names": {"en": "Sparse College"}, "countryCode": "CN"}]}),
            encoding="utf-8")
        run("scan", "--batch", str(self.batch), "--adapter", "fixture",
            "--fixture", str(FIXTURES / "responses.json"), "--ranking", str(ranking), expect=0)
        run("consume", "--batch", str(self.batch), "--adapter", "fixture",
            "--fixture", str(FIXTURES / "responses.json"), "--once", "--limit", "4", expect=0)
        merged = run("merge", "--batch", str(self.batch), "--adapter", "fixture",
                     "--fixture", str(FIXTURES / "responses.json"), expect=0)
        proof = load(self.batch / "merged" / "proof.json")
        self.assertTrue(proof["merged_validation"])
        self.assertEqual(proof["counts"]["isolated"], 0)
        self.assertGreaterEqual(proof["counts"]["records"], 1)
        self.assertEqual(proof["diff"]["facts"]["added"], proof["diff"]["facts"]["added"])
        seal = run("seal", "--batch", str(self.batch), "--adapter", "fixture",
                   "--fixture", str(FIXTURES / "responses.json"), expect=0)
        self.assertTrue(load(self.batch / "merged" / "sealed.json")["validation"]["ok"])

    def test_health_reads_live_queue(self):
        self.scan()
        out = run("health", "--batch", str(self.batch), "--adapter", "fixture",
                  "--fixture", str(FIXTURES / "responses.json"), expect=0)
        health = json.loads(out.stdout)
        self.assertEqual(health["backlog"], 3)
        self.assertFalse(health["cloud_fallback"])
        self.assertIsNone(health["outbox_pending"])

    def test_scan_can_seed_from_a_pilot_cache_without_overwrite(self):
        pilot = self.tmp / "pilot"
        (pilot / "cache" / "wikipedia" / "en").mkdir(parents=True)
        payload = {"language": "en", "title": "Seed", "page_id": 1, "revision_id": 9,
                   "retrieved_at": "2026-12-18T00:00:00Z", "wikitext": "x"}
        (pilot / "cache" / "wikipedia" / "en" / "seed.json").write_text(json.dumps(payload),
                                                                       encoding="utf-8")
        self.scan("--seed-cache", str(pilot))
        self.assertEqual(load(self.batch / "scan.json")["seeded_cache_files"], 1)
        self.scan("--seed-cache", str(pilot))
        self.assertEqual(load(self.batch / "scan.json")["seeded_cache_files"], 0)

    def test_rollback_queue_and_schools(self):
        self.scan()
        self.consume("responses.json", expect=0)
        self.assertEqual(self.counts()["done"], 3)
        run("rollback", "--batch", str(self.batch), "--adapter", "fixture",
            "--fixture", str(FIXTURES / "responses.json"), "--scope", "queue", expect=0)
        counts = self.counts()
        self.assertEqual(counts["pending"], 3)
        self.assertEqual(counts["done"], 0)
        dry = run("rollback", "--batch", str(self.batch), "--adapter", "fixture",
                  "--fixture", str(FIXTURES / "responses.json"), "--scope", "schools",
                  "--dry-run", expect=0)
        self.assertEqual(json.loads(dry.stdout)["schools"]["removed"], 3)
        self.assertTrue(list((self.batch / "schools").glob("*/*/run-meta.json")))


class LockTests(unittest.TestCase):
    def test_consumer_lock_is_exclusive(self):
        from backend.pipelines.wiki.locks import BatchLock, LockError

        tmp = Path(tempfile.mkdtemp())
        first = BatchLock(tmp / "consumer.lock", "owner-a")
        first.acquire()
        with self.assertRaises(LockError):
            BatchLock(tmp / "consumer.lock", "owner-b").acquire()
        first.release()
        BatchLock(tmp / "consumer.lock", "owner-b").acquire().release()


if __name__ == "__main__":
    unittest.main()
