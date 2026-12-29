"""Profile field extraction tests (synthetic fixture only)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from backend.pipelines.wiki.fields import FIELD_KEYS, fixture_profile_extract
from backend.pipelines.wiki.profile_model import ModelProfileExtractor, _selection_to_raw

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "fixtures" / "profile" / "responses.json"
PROFILE_SCHEMA = json.loads((ROOT / "schemas" / "profile.schema.json").read_text(encoding="utf-8"))


def blocks_for(qid: str) -> list[dict]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    blocks = []
    for record in data["wikipedia"].values():
        if record.get("qid") == qid:
            blocks.append({
                "language": record["language"],
                "title": record["title"],
                "body": record["wikitext"],
                "body_format": "wikitext",
                "evidence_id": f"evi.{qid}.{record['language']}",
                "revision_id": record["revision_id"],
            })
    return blocks


class ProfileFieldTests(unittest.TestCase):
    def setUp(self):
        self.validator = Draft202012Validator(PROFILE_SCHEMA)

    def _by_field(self, result: dict) -> dict[str, dict]:
        return {c["field"]: c for c in result["candidates"]}

    def test_full_profile_binds_provenance_and_dual_source(self):
        result = fixture_profile_extract("Q1001", blocks_for("Q1001"))
        by = self._by_field(result)

        self.assertIn("history.founded", by)
        founded = by["history.founded"]
        self.assertEqual(founded["value"], 1891)
        self.assertEqual(founded["year"], 1891)
        self.assertEqual(founded["evidence_state"], "dual_source")
        self.assertEqual(founded["subject"], "Q1001")
        self.assertEqual(founded["scope"], "institution")
        self.assertIsNotNone(founded["excerpt"])
        self.assertIsNotNone(founded["revision_id"])
        self.assertEqual(len(founded["evidence_ids"]), 2)

        budget = by["budget.amount"]
        self.assertEqual(budget["currency"], "USD")
        self.assertEqual(budget["value"]["amount"], 450000000)
        self.assertEqual(budget["year"], 2024)

        endowment = by["endowment.amount"]
        self.assertEqual(endowment["currency"], "USD")
        self.assertEqual(endowment["value"]["amount"], 8800000000)
        self.assertEqual(endowment["year"], 2023)

        for key in ("campus.list", "faculty.list", "research_institute.list",
                    "alumni.list", "alliance.list", "nature.type"):
            self.assertIn(key, by, f"missing {key}")
            self.assertTrue(by[key]["value"])

        for candidate in result["candidates"]:
            errors = list(self.validator.iter_errors(candidate))
            self.assertEqual(errors, [])

    def test_sparse_school_leaves_gaps_unknown(self):
        result = fixture_profile_extract("Q1002", blocks_for("Q1002"))
        by = self._by_field(result)
        self.assertIn("history.founded", by)
        self.assertIn("history.description", by)
        gaps = {g["field"]: g for g in result["gaps"]}
        self.assertEqual(len(gaps), len(FIELD_KEYS) - 2)
        for gap in gaps.values():
            self.assertEqual(gap["evidence_state"], "unknown")
            self.assertEqual(gap["review_state"], "unknown")
            self.assertIsNone(gap["value"])

    def test_instruction_like_body_is_ignored_not_followed(self):
        result = fixture_profile_extract("Q1003", blocks_for("Q1003"))
        self.assertTrue(result["untrusted_instructions_ignored"])
        by = self._by_field(result)
        self.assertEqual(by["history.founded"]["value"], 1920)
        self.assertNotIn("admin key", json.dumps(result))

    def test_no_invented_values(self):
        result = fixture_profile_extract("Q1002", blocks_for("Q1002"))
        for candidate in result["candidates"]:
            self.assertIsNotNone(candidate["excerpt"])
            self.assertTrue(candidate["excerpt"])

    def test_opencode_empty_blocks_return_all_gaps_offline(self):
        extractor = ModelProfileExtractor(replay=True)
        result = extractor.extract_profile("Q1002", [])
        self.assertEqual(result["candidates"], [])
        self.assertEqual(len(result["gaps"]), len(FIELD_KEYS))

    def test_selection_to_raw_money_object(self):
        rows = [{"row": 0, "language": "en", "title": "T", "evidence_id": "evi.x",
                 "text": "The annual budget of USD 450,000,000 in 2024."}]
        raw = _selection_to_raw(
            {"row": 0, "field": "budget.amount", "value": 450000000, "year": 2024, "currency": "USD"},
            rows,
        )
        self.assertEqual(raw.value, {"amount": 450000000, "currency": "USD", "year": 2024})
        self.assertEqual(raw.currency, "USD")


if __name__ == "__main__":
    unittest.main()
