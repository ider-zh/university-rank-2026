"""Offline tests for item 105 IPEDS per-school values.

Run: py -3 -m unittest discover -s tests -p 'us_edu_ipeds_test.py' -v
All fixtures are local; no network and no published tree is modified.
"""

import csv
import json
import sys
import unittest
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend/pipelines/education'))
import us_edu_update_lib as L
import us_edu_ipeds_lib as I

DATA = Path(os.getenv("UNIRANK_DATA_ROOT", ROOT))
BASE = DATA / "data/updates/us-edu-item105-ipeds"
REPORTS = BASE / "reports"
GENERATED = BASE / "generated"
IMPORTED = BASE / "imported"
OLD = DATA / "data/updates/us-edu-20261102"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_csv_by_unit(fn):
    with open(IMPORTED / fn, encoding="utf-8-sig", newline="") as fh:
        return {row["UNITID"].strip(): row for row in csv.DictReader(fh)}


def doc_for(unitid):
    mapping = read_json(OLD / "reports/baseline_mapping.json")["mapping"]
    qid = next(q for q, us in mapping.items() if unitid in us)
    doc = read_json(GENERATED / "us-data" / f"{qid}.json")
    return next(i for i in doc["institutions"] if i["unitid"] == unitid)


class CellParsingTests(unittest.TestCase):
    def test_zero_missing_value_distinct_with_flag(self):
        row = {"XF1B16": "R", "F1B16": "1000"}
        item = I.parse_cell(row, "F1B16", "gifts", "usd", L.classify_raw)
        self.assertEqual((item["value"], item["status"], item["imputationFlag"]), (1000.0, "value", "R"))
        zero = I.parse_cell({"XF1B16": "Z", "F1B16": "0"}, "F1B16", "gifts", "usd", L.classify_raw)
        self.assertEqual((zero["value"], zero["status"], zero["imputationFlag"]), (0, "zero", "Z"))
        miss = I.parse_cell({"XF1B16": "A", "F1B16": ""}, "F1B16", "gifts", "usd", L.classify_raw)
        self.assertEqual((miss["value"], miss["status"], miss["imputationFlag"]), (None, "missing", "A"))

    def test_count_must_be_integer(self):
        bad = I.parse_cell({"XPGRNT_N": "R", "PGRNT_N": "12.5"}, "PGRNT_N", "count", "count", L.classify_raw)
        self.assertEqual(bad["status"], "invalid")
        self.assertIsNone(bad["value"])

    def test_percent_kept_on_0_100_scale(self):
        p = I.parse_cell({"XPGRNT_P": "R", "PGRNT_P": "58"}, "PGRNT_P", "pct", "percent", L.classify_raw)
        self.assertEqual(p["value"], 58.0)  # not 0.58


class CaliberTests(unittest.TestCase):
    def test_gasb_fasb_forprofit_columns_disjoint(self):
        gasb = {c[0] for c in I.GIFT_COLUMNS["F2324_F1A"]}
        fasb = {c[0] for c in I.GIFT_COLUMNS["F2324_F2"]}
        fp = {c[0] for c in I.GIFT_COLUMNS["F2324_F3"]}
        self.assertEqual(gasb, {"F1B16"})
        self.assertIn("F2D08A", fasb)
        self.assertEqual(fp, {"F3D04"})
        self.assertTrue(gasb.isdisjoint(fasb) and gasb.isdisjoint(fp) and fasb.isdisjoint(fp))

    def test_mixed_revenue_marked_not_pure(self):
        # F2D08 and F3D04 are gifts+grants+contracts; scope must say mixed.
        f2 = {c[0]: c[3] for c in I.GIFT_COLUMNS["F2324_F2"]}
        self.assertEqual(f2["F2D08A"], "pure-private-gifts")
        self.assertEqual(f2["F2D08"], "mixed-gifts-grants-contracts")
        f3 = {c[0]: c[3] for c in I.GIFT_COLUMNS["F2324_F3"]}
        self.assertEqual(f3["F3D04"], "mixed-gifts-grants-contracts")

    def test_forprofit_has_no_endowment_columns(self):
        self.assertEqual(I.ENDOW_COLUMNS["F2324_F3"], [])
        self.assertEqual([f for f, _ in I.ENDOW_COLUMNS["F2324_F1A"]], ["F1H01", "F1H02"])
        self.assertEqual([f for f, _ in I.ENDOW_COLUMNS["F2324_F2"]], ["F2H01", "F2H02"])


class MappingAndCoverageTests(unittest.TestCase):
    def test_mapping_universe(self):
        batch = read_json(REPORTS / "batch_manifest.json")
        m = batch["mapping"]
        self.assertEqual((m["universe"], m["matched"]), (350, 347))
        self.assertEqual(m["unmapped"], ["Q4114428", "Q499451", "Q6423659"])
        self.assertEqual(m["oneToMany"], {})

    def test_finance_and_sfa_coverage(self):
        batch = read_json(REPORTS / "batch_manifest.json")
        fc = batch["financeCoverage"]
        self.assertEqual((fc["gasb"], fc["fasb"], fc["forProfit"]), (214, 130, 0))
        self.assertEqual(fc["noFinanceFiling"], ["119678", "211361", "215132"])
        self.assertEqual(batch["studentAidCoverage"]["withSfa"], 331)

    def test_generated_350_files(self):
        files = sorted((GENERATED / "us-data").glob("Q*.json"))
        self.assertEqual(len(files), 350)
        doc = read_json(files[0])
        self.assertEqual(doc["status"], "display-only-not-scored")
        self.assertEqual(doc["item"], "105")


class SpotValueTests(unittest.TestCase):
    def test_cmu_fasb_matches_raw_csv(self):
        inst = doc_for("211440")
        raw = load_csv_by_unit("f2324_f2.csv")["211440"]
        self.assertEqual(inst["finance"]["standard"], "FASB")
        self.assertEqual(inst["giftRevenue"][0]["value"], float(raw["F2D08A"]))
        self.assertEqual(inst["giftRevenue"][1]["value"], float(raw["F2D08"]))
        self.assertEqual(inst["endowmentIpeds"]["begin"]["value"], float(raw["F2H01"]))
        self.assertEqual(inst["endowmentIpeds"]["end"]["value"], float(raw["F2H02"]))
        # CMU's IPEDS endow end equals item 98's Scorecard ENDOWEND exactly.
        old = doc_for_old("211440")
        self.assertEqual(inst["endowmentIpeds"]["end"]["value"], old["end"]["value"])

    def test_ut_gasb_matches_raw_csv(self):
        inst = doc_for("228778")
        raw = load_csv_by_unit("f2324_f1a.csv")["228778"]
        self.assertEqual(inst["finance"]["standard"], "GASB")
        self.assertEqual(inst["giftRevenue"][0]["field"], "F1B16")
        self.assertEqual(inst["giftRevenue"][0]["value"], float(raw["F1B16"]))
        self.assertEqual(inst["endowmentIpeds"]["begin"]["value"], float(raw["F1H01"]))

    def test_cu_boulder_endowment_not_applicable(self):
        inst = doc_for("126614")
        self.assertEqual(inst["endowmentIpeds"]["ownsEndowmentAssets"], "2")
        self.assertEqual(inst["endowmentIpeds"]["begin"]["status"], "missing")
        self.assertEqual(inst["endowmentIpeds"]["begin"]["imputationFlag"], "A")

    def test_student_aid_pell_matches_raw(self):
        inst = doc_for("166027")  # Harvard
        raw = load_csv_by_unit("sfa2324.csv")["166027"]
        self.assertEqual(inst["studentAid"]["pell"]["PGRNT_N"]["value"], int(raw["PGRNT_N"]))
        self.assertEqual(inst["studentAid"]["pell"]["PGRNT_T"]["value"], float(raw["PGRNT_T"]))
        self.assertEqual(inst["studentAid"]["anyAid"]["ANYAIDN"]["value"], int(raw["ANYAIDN"]))


class ReconciliationTests(unittest.TestCase):
    def test_endowment_mismatches_are_one_year_lag(self):
        audit = read_json(REPORTS / "audit.json")
        recon = audit["endowmentReconciliation"]["mismatches"]
        self.assertEqual(audit["endowmentReconciliation"]["mismatchCount"], 20)
        for m in recon:
            self.assertIsNotNone(m["ipedsValue"])
            self.assertIsNotNone(m["scorecardValue"])
            self.assertGreater(m["ipedsValue"], m["scorecardValue"])


def doc_for_old(unitid):
    mapping = read_json(OLD / "reports/baseline_mapping.json")["mapping"]
    qid = next(q for q, us in mapping.items() if unitid in us)
    doc = read_json(OLD / "generated/us-data" / f"{qid}.json")
    inst = next(i for i in doc["institutions"] if i["unitid"] == unitid)
    o = inst["outcomes"]
    return {"begin": o["endowBegin"], "end": o["endowEnd"]}


if __name__ == "__main__":
    unittest.main(verbosity=2)
