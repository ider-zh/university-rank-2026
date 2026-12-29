"""Fixture-driven tests for item 101 extraction pipeline."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from backend.pipelines.wiki.adapters import (
    CachedWikipediaAdapter,
    Fixture220Adapter,
    FixtureExtractionAdapter,
    ModelExtractionAdapter,
    RateLimiter,
    Replay220Adapter,
)
from backend.pipelines.wiki.pipeline import run_pipeline
from backend.pipelines.wiki.sitelinks import choose_primary, wikipedia_sitelinks
from backend.pipelines.wiki.validate import validate_output

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "fixtures" / "220" / "responses.json"
POLICY = {
    "version": "item101-v1",
    "evidence_priority": ["official_language_claim", "operator_override", "zh_sitelink", "fixed_priority"],
    "fixed_priority": ["zh", "de", "fr", "ja", "es", "ru", "ko"],
}


def load_input(name: str = "input-main.json") -> dict:
    return json.loads((ROOT / "fixtures" / name).read_text(encoding="utf-8"))


def run(obj: dict, out: Path, adapter=None, extractor=None, **kwargs) -> dict:
    inner = adapter or Fixture220Adapter(FIXTURE)
    cached = CachedWikipediaAdapter(inner, out / "cache", RateLimiter(0.0))
    return run_pipeline(
        obj,
        cached,
        extractor or FixtureExtractionAdapter(),
        out,
        **kwargs,
    )


class SitelinkTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURE.read_text(encoding="utf-8"))["wikidata"]

    def test_commons_is_not_a_language(self):
        links = wikipedia_sitelinks(self.data["Q13371"])
        self.assertEqual(set(links), {"en", "zh"})

    def test_primary_zh_from_p37(self):
        selection, errors = choose_primary("Q16955", self.data["Q16955"], POLICY)
        self.assertEqual(selection.primary_language, "zh")
        self.assertIn("Q16955$cd002", selection.evidence)
        self.assertEqual(errors, [])

    def test_english_same_language_is_deduplicated(self):
        selection, _ = choose_primary("Q13371", self.data["Q13371"], POLICY)
        self.assertEqual(selection.primary_language, "en")
        self.assertEqual(selection.en_sitelink, "Harvard University")
        self.assertIn("en", selection.deduped)

    def test_other_primary_language(self):
        selection, _ = choose_primary("Q172713", self.data["Q172713"], POLICY)
        self.assertEqual(selection.primary_language, "de")

    def test_no_primary_is_isolated(self):
        entity = {"id": "Q123", "sitelinks": {"enwiki": {"title": "Only English"}}, "claims": {}}
        selection, errors = choose_primary("Q123", entity, POLICY)
        self.assertEqual(selection.status, "isolated")
        self.assertIn("NO_PRIMARY_SITELINK", [e["code"] for e in errors])

    def test_forced_language_needs_sitelink(self):
        selection, errors = choose_primary("Q13371", self.data["Q13371"], POLICY, forced_language="fr")
        self.assertEqual(selection.status, "isolated")
        self.assertIn("AMBIGUOUS_PRIMARY_LANGUAGE", [e["code"] for e in errors])


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_main_run_contract_and_isolation(self):
        out = self.root / "main"
        result = run(load_input(), out)
        self.assertTrue(result["validation_ok"], result["validation"])
        self.assertEqual(validate_output(out)["ok"], True)

        codes = {
            json.loads(line)["code"]
            for line in (out / "errors.jsonl").read_text(encoding="utf-8").splitlines()
            if line
        }
        for expected in (
            "MISSING_PAGE", "QID_MISMATCH", "DUPLICATE_SITELINK",
            "CONFLICTING_VALUES", "UNTRUSTED_CONTENT_IGNORED",
        ):
            self.assertIn(expected, codes, expected)

        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["model"], "newapi/qwen4-35b-a3b")
        self.assertFalse(manifest["cloud_fallback"])

        records = [json.loads(line) for line in (out / "records.jsonl").read_text(encoding="utf-8").splitlines()]
        for record in records:
            if record["kind"] == "Evidence" and record.get("origin") == "wiki":
                self.assertIn(f"oldid={record['revision_id']}", record["uri"])
                self.assertEqual(len(record["sha256"]), 64)
        observations = [r for r in records if r["kind"] == "Observation"]
        self.assertGreater(len(observations), 0)
        self.assertTrue(all(o["period"]["precision"] == "year" for o in observations))

        selection = json.loads((out / "selection" / "Q172713.json").read_text(encoding="utf-8"))
        self.assertEqual(selection["primary_language"], "de")
        english_same = json.loads((out / "selection" / "Q13371.json").read_text(encoding="utf-8"))
        self.assertIn("en", english_same["deduped"])

    def test_scenario_runs(self):
        cases = {
            "input-zh-en.json": "zh",
            "input-en-same.json": "en",
            "input-other-language.json": "de",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                obj = load_input(name)
                out = self.root / name.replace(".json", "")
                result = run(obj, out)
                self.assertTrue(result["validation_ok"], result["validation"])
                qid = obj["items"][0]["qid"]
                selection = json.loads((out / "selection" / f"{qid}.json").read_text(encoding="utf-8"))
                self.assertEqual(selection["primary_language"], expected)

        missing_out = self.root / "missing"
        run(load_input("input-missing.json"), missing_out)
        errors = [json.loads(line) for line in (missing_out / "errors.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertIn("MISSING_PAGE", {e["code"] for e in errors})
        records = [json.loads(line) for line in (missing_out / "records.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertFalse(any(r["kind"] == "Observation" for r in records))

    def test_idempotency(self):
        first, second = self.root / "first", self.root / "second"
        run(load_input(), first)
        run(load_input(), second)
        for name in ("records.jsonl", "errors.jsonl"):
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), name)
        self.assertEqual(
            sorted(p.name for p in (first / "selection").glob("*.json")),
            sorted(p.name for p in (second / "selection").glob("*.json")),
        )

    def test_checkpoint_resume(self):
        out = self.root / "resumed"
        obj = load_input()
        partial = dict(obj, run_id="run-resume", items=obj["items"][:2])
        run(partial, out)
        before = (out / "records.jsonl").read_bytes()
        result = run(dict(obj, run_id="run-resume"), out)
        self.assertTrue(result["validation_ok"], result["validation"])
        after = (out / "records.jsonl").read_bytes()
        self.assertNotEqual(before, after)
        checkpoint = json.loads((out / "checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(set(checkpoint["done"]), {item["qid"] for item in obj["items"]})
        snapshot = (out / "records.jsonl").read_bytes()
        run(dict(obj, run_id="run-resume"), out)
        self.assertEqual(snapshot, (out / "records.jsonl").read_bytes())

    def test_offline_replay(self):
        source = self.root / "source"
        run(load_input(), source)
        replay_out = self.root / "replay"
        result = run_pipeline(
            load_input(),
            Replay220Adapter(source / "cache"),
            FixtureExtractionAdapter(),
            replay_out,
            replay=True,
            resume=False,
        )
        self.assertTrue(result["validation_ok"], result["validation"])
        self.assertEqual((source / "records.jsonl").read_bytes(), (replay_out / "records.jsonl").read_bytes())
        manifest = json.loads((replay_out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["checkpoint_state"], "replayed")

    def test_model_pin_rejects_other_model(self):
        from backend.pipelines.wiki.adapters import AdapterError

        with self.assertRaises(AdapterError):
            ModelExtractionAdapter(model="openrouter/whatever")


if __name__ == "__main__":
    unittest.main()
