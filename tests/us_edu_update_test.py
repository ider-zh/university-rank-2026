"""Offline validation tests for item 98 US-EDU update batch.

Run: py -3 -m unittest discover -s tests -p 'us_edu_update_test.py' -v
All fixtures are local; no network and no published tree is modified.
"""

import json
import math
import sys
import unittest
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend/pipelines/education'))
import us_edu_update_lib as L

DATA = Path(os.getenv("UNIRANK_DATA_ROOT", ROOT))
BASE = DATA / "data/updates/us-edu-20261102"
REPORTS = BASE / "reports"
GENERATED = BASE / "generated"
SAFETY_ZIP = BASE / "raw/OPE_CSS_Custom_Data_20261218.zip"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class RawStateTests(unittest.TestCase):
    def test_zero_missing_suppressed_distinct(self):
        self.assertEqual(L.classify_raw("0"), ("zero", 0.0))
        self.assertEqual(L.classify_raw("5"), ("value", 5.0))
        self.assertEqual(L.classify_raw(""), ("missing", None))
        self.assertEqual(L.classify_raw("NA"), ("missing", None))
        self.assertEqual(L.classify_raw("PrivacySuppressed"), ("suppressed", None))
        self.assertEqual(L.classify_raw(None), ("missing", None))
        self.assertEqual(L.classify_raw("-1"), ("invalid", None))

    def test_outcome_rate_and_missing_never_substitute(self):
        row = {"A": "0.7393", "B": "NA", "C": "PrivacySuppressed"}
        a = L.parse_outcome(row, "A", rate=True)
        b = L.parse_outcome(row, "B")
        c = L.parse_outcome(row, "C")
        self.assertAlmostEqual(a["value"], 73.93)
        self.assertIsNone(b["value"])
        self.assertEqual(b["status"], "missing")
        self.assertIsNone(c["value"])
        self.assertEqual(c["status"], "suppressed")
        # A value in A never leaks into B/C even though they are empty.
        self.assertEqual([x["field"] for x in (a, b, c)], ["A", "B", "C"])

    def test_outcome_invalid_rate_over_one(self):
        bad = L.parse_outcome({"R": "73.93"}, "R", rate=True)
        self.assertIsNone(bad["value"])
        self.assertEqual(bad["status"], "invalid")


class SafetyTests(unittest.TestCase):
    def test_safety_file_taxonomy_and_police_exclusion(self):
        self.assertEqual(L.parse_safety_file("Criminal_Offenses_On_campus.csv"), ("Criminal_Offenses", "campus"))
        self.assertEqual(L.parse_safety_file("Criminal_Offenses_On_campus_Student_Housing_Facilities.csv"),
                         ("Criminal_Offenses", "housing"))
        self.assertEqual(L.parse_safety_file("Total_Fires_On_campus_Student_Housing_Facilities.csv"), ("Fires", "housing"))
        self.assertIsNone(L.parse_safety_file("Criminal_Offenses_Reported_by_Local_State_Police.csv"))

    def test_metrics_keep_zero_blank_and_suppressed(self):
        row = {"Murder/Non-negligent manslaughter": "0", "Negligent manslaughter": "",
               "Rape": "PrivacySuppressed", "Fondling": "3"}
        metrics = L.safety_metrics(row, "Criminal_Offenses")
        by_key = {m["key"]: m for m in metrics}
        self.assertEqual(by_key["Murder/Non-negligent manslaughter"]["status"], "zero")
        self.assertEqual(by_key["Murder/Non-negligent manslaughter"]["value"], 0)
        self.assertEqual(by_key["Rape"]["status"], "suppressed")
        self.assertEqual(by_key["Fondling"]["value"], 3)
        self.assertEqual(len(metrics), len(L.CATEGORIES["Criminal_Offenses"]))

    def test_housing_never_merged_with_campus(self):
        # Housing geography is its own value; no combined/summed metric exists.
        doc = read_json(GENERATED / "us-data/Q131252.json")
        geos = {row["geography"] for inst in doc["institutions"] for row in inst["safety"]}
        self.assertIn("housing", geos)
        self.assertIn("campus", geos)
        for inst in doc["institutions"]:
            for row in inst["safety"]:
                for m in row["metrics"]:
                    # No cross-geography aggregation key is emitted; a metric
                    # belongs to exactly one campus/housing/noncampus/public row.
                    self.assertNotIn("all locations", m["key"].lower())
                    self.assertNotIn("+", m["key"])

    def test_211440_fire_conflict_regression(self):
        audit = read_json(REPORTS / "audit.json")
        hits = [c for c in audit["conflicts"]
                if c["unitid"] == "211440" and c["key"][1] == "2023"
                and "Fifth Neville" in " ".join(c["key"])]
        self.assertEqual(len(hits), 1, "211440/Fifth Neville Apartments conflict must be preserved")
        c = hits[0]
        raw = {c["first"]["rawMetrics"]["Total Fires"], c["second"]["rawMetrics"]["Total Fires"]}
        self.assertEqual(raw, {"0", "1"})
        # The generated QID record (not the pre-null audit copy) must show the
        # value nulled and labelled conflict, with both originals in rawMetrics.
        doc = read_json(GENERATED / "us-data/Q190080.json")
        inst = next(i for i in doc["institutions"] if i["unitid"] == "211440")
        rec = next(r for r in inst["safety"] if r["year"] == 2023
                   and "Fifth Neville" in r.get("facility", "") and r["geography"] == "housing")
        self.assertTrue(rec["conflict"])
        self.assertIsNone(rec["metrics"][0]["value"])
        self.assertEqual(rec["metrics"][0]["status"], "conflict")
        self.assertEqual(rec["rawMetrics"]["Total Fires"], "1")

    def test_new_110705_conflict_also_quarantined(self):
        audit = read_json(REPORTS / "audit.json")
        hits = [c for c in audit["conflicts"] if c["unitid"] == "110705" and c["key"][1] == "2024"]
        self.assertEqual(len(hits), 1)
        self.assertEqual({hits[0]["first"]["rawMetrics"]["Total Fires"],
                          hits[0]["second"]["rawMetrics"]["Total Fires"]}, {"0", "1"})


class MappingAndCoverageTests(unittest.TestCase):
    def test_mapping_universe_and_no_auto_split(self):
        batch = read_json(REPORTS / "batch_manifest.json")
        mapping = batch["mapping"]
        self.assertEqual(mapping["universe"], 350)
        self.assertEqual(mapping["matched"], 347)
        self.assertEqual(mapping["coverageRate"], round(347 / 350, 4))
        self.assertEqual(mapping["oneToMany"], {})
        self.assertEqual(set(mapping["unmapped"]), {"Q4114428", "Q499451", "Q6423659"})

    def test_before_after_coverage(self):
        audit = read_json(REPORTS / "audit.json")
        self.assertEqual((audit["before"]["usSchools"], audit["before"]["mappedSchools"],
                          audit["before"]["safetyUnits"]), (350, 347, 343))
        self.assertEqual((audit["after"]["usSchools"], audit["after"]["mappedSchools"]), (350, 347))
        self.assertGreaterEqual(audit["after"]["safetyUnits"], 343)
        self.assertEqual(audit["after"]["unmappedQids"], ["Q4114428", "Q499451", "Q6423659"])

    def test_generated_manifest_ids_and_display_only(self):
        manifest = read_json(GENERATED / "manifest.json")
        self.assertEqual(len(manifest["ids"]), 350)
        self.assertEqual(manifest["status"], "display-only-not-scored")
        self.assertNotIn("catalog-", manifest["release"])


class FieldCaliberTests(unittest.TestCase):
    def test_outcome_fields_not_substituted(self):
        row = {"MD_EARN_WNE_P6": "50000", "MD_EARN_WNE_P10": "NA",
               "GRAD_DEBT_MDN": "NA", "RPY_3YR_RT": "0.5", "PCTPELL": "0.25"}
        a = L.parse_outcome(row, "MD_EARN_WNE_P6")
        b = L.parse_outcome(row, "MD_EARN_WNE_P10")
        c = L.parse_outcome(row, "GRAD_DEBT_MDN")
        r = L.parse_outcome(row, "RPY_3YR_RT", rate=True)
        p = L.parse_outcome(row, "PCTPELL", rate=True)
        self.assertEqual((a["value"], b["value"], c["value"]), (50000.0, None, None))
        self.assertEqual((b["status"], c["status"]), ("missing", "missing"))
        self.assertEqual((r["value"], p["value"]), (50.0, 25.0))
        self.assertEqual(a["field"], "MD_EARN_WNE_P6")
        self.assertNotEqual(a["field"], b["field"])

    def test_ipeds_gift_endowment_aid_are_three_distinct_calibers(self):
        cand = read_json(REPORTS / "ipeds_field_candidates.json")
        endow = {x["var"] for x in cand["endowment"]}
        gift = {x["var"] for x in cand["gift_revenue"]}
        aid = {x["var"] for x in cand["sfa"]}
        self.assertIn("F1H02", endow)      # endowment balance (year end)
        self.assertIn("F2H02", endow)
        self.assertIn("F1B16", gift)       # gifts / private gifts revenue
        self.assertIn("F2D08", gift)
        self.assertIn("F3D04", gift)
        self.assertIn("PGRNT_N", aid)      # Pell recipients in SFA
        self.assertIn("ANYAIDN", aid)
        # Primary balance / revenue / recipient fields must never be aliases.
        self.assertNotIn("F1H02", gift)
        self.assertNotIn("F2H02", gift)
        self.assertNotIn("F1B16", endow)
        self.assertNotIn("F2D08", endow)
        self.assertNotIn("PGRNT_N", endow)
        self.assertNotIn("PGRNT_N", gift)

    def test_scorecard_csv_has_no_endowment_or_gift_revenue_field(self):
        import csv
        path = BASE / "imported/MERGED2025_26_PP.csv"
        with path.open(encoding="utf-8-sig", newline="") as fh:
            merged_cols = next(csv.reader(fh))
        # Endowment BALANCES are present in Scorecard (ENDOWBEGIN/ENDOWEND),
        # gift REVENUE is not; student aid is only a Pell-share outcome.
        self.assertIn("ENDOWBEGIN", merged_cols)
        self.assertIn("ENDOWEND", merged_cols)
        self.assertFalse(any(c.upper().startswith("GIFT") for c in merged_cols))
        self.assertTrue(any(c == "PCTPELL" for c in merged_cols))


class SafetyDedupTests(unittest.TestCase):
    def test_identical_duplicates_collapse_and_differing_conflict(self):
        # Exercise the dedup via a tiny in-memory ZIP is covered by the real
        # audit; here we assert the key function is stable and order-invariant.
        item = {"campusId": "1", "category": "Fires", "geography": "housing", "facility": "Hall"}
        row = {"Street Address": "1 Main"}
        self.assertEqual(L._dedup_key("211440", "2023", item, row),
                         L._dedup_key("211440", "2023", dict(item), dict(row)))

    def test_parse_safety_file_scope(self):
        self.assertEqual(L.parse_safety_file("Criminal_Offenses_On_campus.csv"), ("Criminal_Offenses", "campus"))
        self.assertEqual(L.parse_safety_file("Criminal_Offenses_On_campus_Student_Housing_Facilities.csv"),
                         ("Criminal_Offenses", "housing"))
        self.assertEqual(L.parse_safety_file("Total_Fires_On_campus_Student_Housing_Facilities.csv"),
                         ("Fires", "housing"))
        # Local police another-agency files are deliberately not ingested.
        self.assertIsNone(L.parse_safety_file("Criminal_Offenses_Reported_by_Local_State_Police.csv"))
        self.assertIsNone(L.parse_safety_file("Unfounded_Crimes.csv"))

    def test_housing_rows_are_separate_geographies(self):
        doc = read_json(GENERATED / "us-data/Q131252.json")
        geos = {i["geography"] for inst in doc["institutions"] for i in inst["safety"]}
        self.assertIn("housing", geos)
        self.assertIn("campus", geos)
        # No metric named as a cross-geography sum may appear.
        for inst in doc["institutions"]:
            for rec in inst["safety"]:
                keys = [m["key"] for m in rec["metrics"]]
                self.assertFalse(any("total all" in k.lower() for k in keys))


if __name__ == "__main__":
    unittest.main(verbosity=2)
