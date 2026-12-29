"""Tests for the interface normalizer and the five live case records (item 101)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from backend.pipelines.wiki.tag_normalize import (
    LIVE_CASES,
    build_live_cases,
    compare_records,
    load_jsonl,
    normalize_conflicts,
    normalize_record,
    normalize_records,
    normalize_report,
    roundtrip_equivalent,
    to_legacy,
    write_live_cases,
)
from backend.pipelines.wiki.tags import VOCABULARY
from backend.pipelines.wiki.validate import ROOT

PROOF = ROOT / "fixtures" / "live-227" / "proof.json"
TAG_RECORDS = ROOT / "fixtures" / "live-227" / "tag-records.jsonl"


def _proof() -> dict:
    return json.loads(PROOF.read_text(encoding="utf-8"))


def _tag_records() -> list[dict]:
    return load_jsonl(TAG_RECORDS)


class NormalizerTests(unittest.TestCase):
    """The normalizer accepts both vocabularies and both period forms."""

    def test_integration_vocabulary_renamed_to_canonical(self):
        record = {
            "qid": "Q13371", "label": "ivy_league", "outcome": "supported",
            "evidence_status": "dual_source",
            "period": {"start": "1954", "end": None, "verified": False},
        }
        out = normalize_record(record)
        self.assertEqual(out["decision"], "supported")
        self.assertEqual(out["evidence_state"], "dual_source")
        # Lossless: the legacy fields are preserved for audit, not dropped.
        self.assertEqual(out["outcome"], "supported")
        self.assertEqual(out["evidence_status"], "dual_source")
        self.assertEqual(out["period"], {"start": "1954", "end": None, "verified": False})

    def test_canonical_vocabulary_passthrough(self):
        record = {
            "qid": "Q13371", "label": "ivy_league", "decision": "unknown",
            "evidence_state": "unknown", "period_from": "1954", "period_to": None,
            "period_verified": False,
        }
        out = normalize_record(record)
        self.assertEqual(out["decision"], "unknown")
        self.assertEqual(out["evidence_state"], "unknown")
        self.assertEqual(out["period_from"], "1954")

    def test_period_object_expanded_to_flat(self):
        record = {"qid": "Q16952", "label": "project_985",
                  "decision": "supported", "evidence_state": "dual_source",
                  "period": {"start": "1998", "end": "2016", "verified": False}}
        out = normalize_record(record)
        self.assertEqual(out["period_from"], "1998")
        self.assertEqual(out["period_to"], "2016")
        self.assertIs(out["period_verified"], False)
        # The period object is kept for audit alongside the flat fields.
        self.assertEqual(out["period"], {"start": "1998", "end": "2016", "verified": False})

    def test_report_stats_keys_renamed(self):
        report = {
            "real": {"outcomes": {"supported": 3}, "statuses": {"dual_source": 3}},
            "fixture": {"outcomes": {"unknown": 10}, "statuses": {"unknown": 10}},
        }
        out = normalize_report(report)
        self.assertIn("decisions", out["real"])
        self.assertIn("evidence_states", out["real"])
        self.assertNotIn("outcomes", out["real"])
        self.assertNotIn("statuses", out["real"])

    def test_all_external_records_normalize(self):
        records = normalize_records(_tag_records())
        self.assertEqual(len(records), 15)
        for r in records:
            self.assertIn("decision", r)
            self.assertIn("evidence_state", r)
            self.assertIn("period_from", r)
            self.assertIn("period_verified", r)
            # Canonical value mirrors the legacy value (lossless, not overwritten).
            self.assertEqual(r["decision"], r["outcome"])
            self.assertEqual(r["evidence_state"], r["evidence_status"])
            self.assertEqual(r["period_from"], r["period"]["start"])
            self.assertEqual(r["period_to"], r["period"]["end"])
            self.assertEqual(r["period_verified"], r["period"]["verified"])


class ConflictTests(unittest.TestCase):
    """Both vocabularies on one record with different values must be reported."""

    def test_axis_conflict_reported_not_silently_overwritten(self):
        record = {
            "qid": "Q13371", "label": "ivy_league",
            "decision": "supported", "outcome": "unknown",
            "evidence_state": "dual_source", "evidence_status": "unknown",
        }
        conflicts = normalize_conflicts(record)
        fields = {c["field"] for c in conflicts}
        self.assertEqual(fields, {"decision", "evidence_state"})
        # The canonical value is preserved and the conclusion is never changed.
        out = normalize_record(record)
        self.assertEqual(out["decision"], "supported")
        self.assertEqual(out["outcome"], "unknown")

    def test_period_conflict_reported(self):
        record = {
            "qid": "Q16952", "label": "project_985",
            "period": {"start": "1998", "end": "2016", "verified": False},
            "period_from": "2000", "period_to": "2010", "period_verified": True,
        }
        conflicts = normalize_conflicts(record)
        self.assertEqual([c["field"] for c in conflicts], ["period"])
        self.assertEqual(conflicts[0]["canonical"]["period_from"], "2000")
        self.assertEqual(conflicts[0]["legacy"]["start"], "1998")

    def test_no_conflict_when_only_one_vocabulary(self):
        self.assertEqual(normalize_conflicts({"qid": "Q1", "label": "ivy_league",
                                              "decision": "supported", "evidence_state": "dual_source"}), [])
        self.assertEqual(normalize_conflicts({"qid": "Q1", "label": "ivy_league",
                                              "outcome": "supported", "evidence_status": "dual_source"}), [])

    def test_no_conflict_when_agreeing(self):
        record = {"qid": "Q1", "label": "ivy_league",
                  "decision": "supported", "outcome": "supported",
                  "evidence_state": "dual_source", "evidence_status": "dual_source"}
        self.assertEqual(normalize_conflicts(record), [])


class PeriodUnknownTests(unittest.TestCase):
    """Missing or empty period must not fabricate a period."""

    def test_missing_period(self):
        out = normalize_record({"qid": "Q1", "label": "ivy_league",
                                "decision": "unknown", "evidence_state": "unknown"})
        self.assertIsNone(out["period_from"])
        self.assertIsNone(out["period_to"])
        self.assertIs(out["period_verified"], False)

    def test_empty_period_object(self):
        out = normalize_record({"qid": "Q1", "label": "ivy_league",
                                "outcome": "unknown", "evidence_status": "unknown",
                                "period": {"start": None, "end": None, "verified": False}})
        self.assertIsNone(out["period_from"])
        self.assertIsNone(out["period_to"])
        self.assertIs(out["period_verified"], False)


class LosslessRoundtripTests(unittest.TestCase):
    """old -> new -> old must reproduce every original field byte-for-byte."""

    def test_legacy_records_roundtrip(self):
        for record in _tag_records():
            self.assertTrue(roundtrip_equivalent(record),
                            f"roundtrip failed for {record.get('record_id')}")
            # Byte-level equivalence, ignoring dict key order.
            self.assertEqual(
                json.dumps(to_legacy(normalize_record(record)), sort_keys=True),
                json.dumps(record, sort_keys=True),
            )

    def test_evidence_fields_preserved_one_by_one(self):
        # Pick a dual-source record that carries quotes, offsets, uris and claims.
        record = next(r for r in _tag_records() if r["qid"] == "Q16952" and r["label"] == "project_985")
        out = normalize_record(record)
        self.assertEqual(out["wikidata_evidence"], record["wikidata_evidence"])
        self.assertEqual(out["wikipedia_evidence"], record["wikipedia_evidence"])
        self.assertEqual(out["record_id"], record["record_id"])
        self.assertEqual(out["stable_id"], record["stable_id"])
        self.assertEqual(out["relation_type"], record["relation_type"])


class CompareTests(unittest.TestCase):
    """The reproducible normalize-compare diff report."""

    def test_live_cases_match_integration_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            live = Path(tmp) / "live.jsonl"
            write_live_cases(PROOF, TAG_RECORDS, live)
            report = compare_records(live, TAG_RECORDS)
            self.assertEqual(report["matched"], 5)
            self.assertEqual(report["differences"], [])
            self.assertEqual(report["conflicts"], [])
            self.assertEqual(len(report["only_in_b"]), 10)

    def test_compare_reports_field_differences(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.jsonl"
            b = Path(tmp) / "b.jsonl"
            a.write_text(json.dumps({"qid": "Q1", "label": "ivy_league",
                                     "decision": "supported", "evidence_state": "dual_source",
                                     "period_from": "1954", "period_to": None, "period_verified": False}) + "\n",
                         encoding="utf-8")
            b.write_text(json.dumps({"qid": "Q1", "label": "ivy_league",
                                     "outcome": "unknown", "evidence_status": "unknown",
                                     "period": {"start": "1954", "end": None, "verified": False}}) + "\n",
                         encoding="utf-8")
            report = compare_records(a, b)
            fields = {d["field"] for d in report["differences"]}
            self.assertEqual(fields, {"decision", "evidence_state"})


class LiveCasesTests(unittest.TestCase):
    """The five audited live cases match the offline review conclusions."""

    EXPECTED = {
        "POS-IVY-HARVARD-01": ("supported", "dual_source"),
        "POS-985-PKU-01": ("supported", "dual_source"),
        "POS-211-PKU-02": ("supported", "dual_source"),
        "NEG-IVY-MIT-01": ("unknown", "unknown"),
        "UNK-IVY-TSINGHUA-01": ("unknown", "unknown"),
    }

    def _cases(self) -> dict[str, dict]:
        return {c["case_id"]: c for c in build_live_cases(_proof(), _tag_records())}

    def test_five_cases_with_expected_decisions(self):
        cases = self._cases()
        self.assertEqual(set(cases), set(self.EXPECTED))
        for case_id, (decision, evidence_state) in self.EXPECTED.items():
            self.assertEqual(cases[case_id]["decision"], decision, case_id)
            self.assertEqual(cases[case_id]["evidence_state"], evidence_state, case_id)

    def test_wikidata_snapshot_fields(self):
        for case in self._cases().values():
            wd = case["wikidata"]
            self.assertEqual(wd["snapshot_version"], "20261026")
            self.assertIs(wd["snapshot_verified"], True)
            self.assertIs(wd["publication_allowed"], False)
            self.assertIs(case["period_verified"], False)
            self.assertIn(wd["property"], {"P463", "P1416"})

    def test_supported_cases_carry_claim_id_and_rank(self):
        for case_id in ("POS-IVY-HARVARD-01", "POS-985-PKU-01", "POS-211-PKU-02"):
            wd = self._cases()[case_id]["wikidata"]
            self.assertTrue(wd["asserted"])
            self.assertIsNotNone(wd["claim_id"])
            self.assertEqual(wd["rank"], "normal")
            self.assertEqual(wd["qualifiers"], {})

    def test_unknown_cases_are_not_negative(self):
        for case_id in ("NEG-IVY-MIT-01", "UNK-IVY-TSINGHUA-01"):
            case = self._cases()[case_id]
            self.assertEqual(case["decision"], "unknown")
            self.assertIn("never a proven negative", case["conclusion_note"])
            self.assertIsNone(case["wikidata"]["claim_id"])
            self.assertIs(case["wikidata"]["asserted"], False)

    def test_mit_quotes_are_mention_only(self):
        mit = self._cases()["NEG-IVY-MIT-01"]
        statuses = {q["status"] for q in mit["wikipedia"]["quotes"]}
        self.assertEqual(statuses, {"mention"})

    def test_tsinghua_has_no_qualifying_quote(self):
        tsinghua = self._cases()["UNK-IVY-TSINGHUA-01"]
        self.assertEqual(tsinghua["wikipedia"]["quotes"], [])
        self.assertEqual(tsinghua["wikipedia"]["checked_revisions"],
                         {"en": 1391918420, "zh": 95732274})

    def test_pku_quotes_span_en_and_zh(self):
        for case_id in ("POS-985-PKU-01", "POS-211-PKU-02"):
            case = self._cases()[case_id]
            langs = {q["language"] for q in case["wikipedia"]["quotes"]}
            self.assertEqual(langs, {"en", "zh"})
            self.assertTrue(all(q["status"] == "positive" for q in case["wikipedia"]["quotes"]))

    def test_quote_source_path_annotated(self):
        cases = self._cases()
        self.assertEqual(cases["POS-IVY-HARVARD-01"]["wikipedia"]["quote_source_path"], "cli_text_event")
        self.assertEqual(cases["POS-985-PKU-01"]["wikipedia"]["quote_source_path"], "cli_text_event")
        self.assertEqual(cases["POS-211-PKU-02"]["wikipedia"]["quote_source_path"], "cli_text_event")
        self.assertEqual(cases["NEG-IVY-MIT-01"]["wikipedia"]["quote_source_path"], "cli_text_event")
        # Tsinghua's label call leaked its text event (recovered via local export).
        self.assertEqual(cases["UNK-IVY-TSINGHUA-01"]["wikipedia"]["quote_source_path"], "local_export_path")

    def test_write_live_cases_is_deterministic_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "a.jsonl"
            second = Path(tmp) / "b.jsonl"
            write_live_cases(PROOF, TAG_RECORDS, first)
            write_live_cases(PROOF, TAG_RECORDS, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(len(load_jsonl(first)), 5)

    def test_vocabulary_documents_integration_mapping(self):
        iv = VOCABULARY["integration_vocabulary"]
        self.assertEqual(iv["commit"], "018269352cbc9ce4c0ff6521094d061fcc4ef8cd")
        self.assertEqual(VOCABULARY["field_rename"]["outcome"], "decision")
        self.assertEqual(VOCABULARY["field_rename"]["evidence_status"], "evidence_state")
        self.assertEqual(VOCABULARY["period_forms"]["canonical"],
                         ["period_from", "period_to", "period_verified"])
        self.assertEqual(iv["stats_rename"], {"outcomes": "decisions", "statuses": "evidence_states"})


if __name__ == "__main__":
    unittest.main()
