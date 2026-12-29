"""Tests for the independent tag increment."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from backend.pipelines.wiki.tags import VOCABULARY, evaluate, query
from backend.pipelines.wiki.validate import ROOT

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
            self.assertEqual(report["vocabulary"], VOCABULARY)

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


class AxisVocabularyTests(unittest.TestCase):
    """Naming/mapping assertions: the two axes must not be confusable."""

    def test_axes_value_domains_only_share_unknown(self):
        decision_enum = set(VOCABULARY["axes"]["decision"]["enum"])
        evidence_enum = set(VOCABULARY["axes"]["evidence_state"]["enum"])
        self.assertEqual(decision_enum, {"supported", "unknown", "conflict"})
        self.assertEqual(evidence_enum, {"single_source", "dual_source", "review", "unknown"})
        # Only the shared token "unknown" overlaps; the distinctive values are disjoint.
        self.assertEqual(decision_enum & evidence_enum, {"unknown"})
        self.assertEqual((decision_enum - {"unknown"}) & (evidence_enum - {"unknown"}), set())

    def test_unknown_labeled_under_distinct_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = evaluate(DICT, EXAMPLES, tmp)
            for case in report["cases"]:
                # Old names are gone; the two axes live under distinct keys.
                self.assertNotIn("outcome", case)
                self.assertNotIn("evidence_status", case)
                self.assertIn("decision", case)
                self.assertIn("evidence_state", case)
                # Values never leak across axes: decision never takes an
                # evidence_state value and vice versa (except shared "unknown").
                self.assertIn(case["decision"], VOCABULARY["axes"]["decision"]["enum"])
                self.assertIn(case["evidence_state"], VOCABULARY["axes"]["evidence_state"]["enum"])
            cases = {c["case_id"]: c for c in report["cases"]}
            # "unknown" appears under two different keys with two different meanings.
            self.assertEqual(cases["SYN-NOEVIDENCE-10"]["decision"], "unknown")
            self.assertEqual(cases["SYN-NOEVIDENCE-10"]["evidence_state"], "unknown")
            self.assertNotEqual(
                VOCABULARY["axes"]["decision"]["values"]["unknown"],
                VOCABULARY["axes"]["evidence_state"]["values"]["unknown"],
            )

    def test_expected_mapping_conflict_to_review_unknown_to_not_supported(self):
        mapping = VOCABULARY["expected_mapping"]
        self.assertEqual(mapping["supported"]["expected"], "supported")
        self.assertEqual(mapping["unknown"]["expected"], "not_supported")
        self.assertEqual(mapping["conflict"]["expected"], "review")
        # not_supported means "rule not established", never "proven absent".
        self.assertIn("not established", mapping["unknown"]["note"])
        self.assertIn("NOT that it is proven absent", mapping["unknown"]["note"])

    def test_cross_combination_table_matches_actual_cases(self):
        produced = {
            key: (entry["decision"], entry["evidence_state"])
            for key, entry in VOCABULARY["cross_combinations"].items()
            if entry["produced"]
        }
        with tempfile.TemporaryDirectory() as tmp:
            report = evaluate(DICT, EXAMPLES, tmp)
            actual = {(c["decision"], c["evidence_state"]) for c in report["cases"]}
        self.assertEqual(set(produced.values()), actual)

    def test_field_rename_contract(self):
        rename = VOCABULARY["field_rename"]
        self.assertEqual(rename["outcome"], "decision")
        self.assertEqual(rename["evidence_status"], "evidence_state")


if __name__ == "__main__":
    unittest.main()
