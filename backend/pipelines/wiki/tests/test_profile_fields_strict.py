"""Profile sidecar merge identity and field-strictness guards."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.pipelines.wiki.fields import FIELD_BY_KEY, RawCandidate, _rule_scan, assemble_candidates
from backend.pipelines.wiki.profile_store import ProfileStore


def blocks(*lines: str, language: str = "en") -> list[dict]:
    return [{"language": language, "title": "T", "body": "\n".join(lines),
             "body_format": "wikitext", "evidence_id": "evi." + language, "revision_id": 7}]


def hit(field: str, value, excerpt: str, *, language="en", year=None, currency=None,
        subject=True) -> RawCandidate:
    return RawCandidate(field=field, value=value, year=year, currency=currency, excerpt=excerpt,
                        language=language, evidence_id="evi." + language, subject_match=subject,
                        source="en" if language == "en" else "primary")


class ProfileMergeTests(unittest.TestCase):
    def test_merge_is_deduped_by_field_not_record_id(self):
        tmp = Path(tempfile.mkdtemp())
        store = ProfileStore(tmp)
        first = {"kind": "ProfileCandidate", "schema_version": "1.0.0-draft.4-item101",
                 "id": "prf.aaa", "entity_id": "uni.Q1", "qid": "Q1", "field": "history.founded",
                 "value": 1891}
        second = dict(first, id="prf.bbb", value=1892)
        store.merge("Q1", [first], [])
        counts = store.merge("Q1", [second], [])
        rows = store.load_candidates()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "prf.bbb")
        self.assertEqual(counts["replaced"], 1)

    def test_merge_keeps_uncovered_fields(self):
        tmp = Path(tempfile.mkdtemp())
        store = ProfileStore(tmp)
        a = {"kind": "ProfileCandidate", "schema_version": "1.0.0-draft.4-item101",
             "id": "prf.a", "entity_id": "uni.Q1", "qid": "Q1", "field": "history.founded", "value": 1}
        b = dict(a, id="prf.b", field="finance.endowment")
        store.merge("Q1", [a], [])
        counts = store.merge("Q1", [b], [])
        self.assertEqual(counts["kept"], 1)
        self.assertEqual({r["field"] for r in store.load_candidates()},
                         {"history.founded", "finance.endowment"})


class FieldStrictnessTests(unittest.TestCase):
    def test_bilingual_conflict_is_review_not_confirmed(self):
        body = ["Founded in 1891.", "创立于1892年。"]
        block_list = [{"language": "en", "title": "T", "body": body[0], "body_format": "wikitext",
                       "evidence_id": "evi.en", "revision_id": 1},
                      {"language": "zh", "title": "T", "body": body[1], "body_format": "wikitext",
                       "evidence_id": "evi.zh", "revision_id": 1}]
        out = assemble_candidates("Q1", block_list, [
            hit("history.founded", 1891, body[0], language="en", year=1891),
            hit("history.founded", 1892, body[1], language="zh", year=1892),
        ])
        record = next(c for c in out["candidates"] if c["field"] == "history.founded")
        self.assertEqual(record["review_state"], "to_review")
        self.assertEqual(record["evidence_state"], "review")
        self.assertIn("cross_language_conflict", record["dimensions"]["problems"])

    def test_money_without_currency_or_year_is_review(self):
        line = "The annual budget of 450,000,000 in 2024."
        out = assemble_candidates("Q1", blocks(line), [
            hit("budget.amount", {"amount": 450000000, "currency": None, "year": 2024}, line,
                year=2024, currency=None)])
        record = next(c for c in out["candidates"] if c["field"] == "budget.amount")
        self.assertEqual(record["review_state"], "to_review")
        self.assertIn("currency_missing", record["dimensions"]["problems"])

    def test_implausible_magnitude_is_review(self):
        line = "The annual budget of USD 9,900,000,000,000,000 in 2024."
        out = assemble_candidates("Q1", blocks(line), [
            hit("budget.amount", {"amount": 9.9e15, "currency": "USD", "year": 2024}, line,
                year=2024, currency="USD")])
        record = next(c for c in out["candidates"] if c["field"] == "budget.amount")
        self.assertIn("magnitude_implausible", record["dimensions"]["problems"])

    def test_founded_year_must_be_four_digits(self):
        for line, expected in (("Founded in 891.", 0), ("Founded in 1891.", 1),
                               ("Founded in 12015.", 0)):
            block_list = blocks(line)
            raws = [r for block in block_list for r in _rule_scan(block)]
            out = assemble_candidates("Q1", block_list, raws)
            records = [c for c in out["candidates"] if c["field"] == "history.founded"]
            found = bool(records and records[0]["excerpt"])
            self.assertEqual(found, bool(expected), line)

    def test_unquoted_excerpt_is_dropped(self):
        out = assemble_candidates("Q1", blocks("Nothing here."), [
            hit("history.founded", 1891, "Founded in 1891.", year=1891)])
        self.assertFalse(any(c["field"] == "history.founded" for c in out["candidates"]))
        gap = next(g for g in out["gaps"] if g["field"] == "history.founded")
        self.assertEqual(gap["evidence_state"], "unknown")


if __name__ == "__main__":
    unittest.main()
