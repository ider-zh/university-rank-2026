"""Tests for the independent tag increment."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from src.tags import evaluate, query
from src.validate import ROOT

DICT = ROOT / "fixtures" / "tags" / "label-dictionary.json"
EXAMPLES = ROOT / "fixtures" / "tags" / "validation-examples.jsonl"
SCHEMA = json.loads((ROOT / "schemas" / "tag-output.schema.json").read_text(encoding="utf-8"))


class TagTests(unittest.TestCase):
    def test_report_schema_and_split_stats(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = evaluate(DICT, EXAMPLES, tmp)
            Draft202012Validator(SCHEMA, format_checker=FormatChecker()).validate(report)
            self.assertEqual(report["total"], 15)
            self.assertEqual(report["real"]["count"], 5)
            self.assertEqual(report["fixture"]["count"], 10)
            self.assertEqual(set(report["fixture"]["origins"]), {"synthetic"})

    def test_small_samples_and_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = evaluate(DICT, EXAMPLES, tmp)
            cases = {c["case_id"]: c for c in report["cases"]}
            self.assertEqual(cases["POS-IVY-HARVARD-01"]["evidence_state"], "single_source")
            self.assertEqual(cases["POS-985-PKU-01"]["stable_id"], "label:project_985:v1")
            self.assertEqual(cases["POS-211-PKU-02"]["stable_id"], "label:project_211:v1")
            self.assertEqual(cases["NEG-IVY-MIT-01"]["decision"], "unknown")
            self.assertEqual(cases["SYN-CONFLICT-985-07"]["evidence_state"], "review")
            self.assertEqual(cases["SYN-ONLY211-06"]["decision"], "unknown")
            self.assertEqual(cases["SYN-ONLY211-05"]["decision"], "supported")
            self.assertTrue(all(not c["fixture"] or c["evidence_origin"] == "synthetic"
                                for c in report["cases"]))

    def test_idempotent_rerun_and_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "a", Path(tmp) / "b"
            evaluate(DICT, EXAMPLES, first)
            evaluate(DICT, EXAMPLES, second)
            self.assertEqual((first / "tag-records.jsonl").read_bytes(),
                             (second / "tag-records.jsonl").read_bytes())
            self.assertEqual((first / "tag-report.json").read_bytes(),
                             (second / "tag-report.json").read_bytes())
            self.assertEqual(len(query(first, qid="Q16952")), 2)
            self.assertEqual(len(query(first, label="project_985")), 5)


if __name__ == "__main__":
    unittest.main()
