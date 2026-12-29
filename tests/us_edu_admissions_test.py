"""Offline tests for item 118 US-EDU admissions batch.

Run: py -3 -m unittest discover -s tests -p 'us_edu_admissions_test.py' -v
All fixtures are local; no network and no published tree is modified.
"""

import json
import sys
import unittest
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend/pipelines/education'))
import us_edu_admissions_lib as A

DATA = Path(os.getenv("UNIRANK_DATA_ROOT", ROOT))
BASE = DATA / "data/updates/us-edu-admissions-20261102"
REPORTS = BASE / "reports"
GENERATED = BASE / "generated"
OLD = DATA / "data/updates/us-edu-20261102"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class RawStateTests(unittest.TestCase):
    def test_zero_missing_suppressed_invalid_distinct(self):
        self.assertEqual(A.classify_raw("0"), ("zero", 0.0))
        self.assertEqual(A.classify_raw("5"), ("value", 5.0))
        self.assertEqual(A.classify_raw(""), ("missing", None))
        self.assertEqual(A.classify_raw("NA"), ("missing", None))
        self.assertEqual(A.classify_raw("PrivacySuppressed"), ("suppressed", None))
        self.assertEqual(A.classify_raw("-1"), ("invalid", None))

    def test_rate_standardized_to_percent_and_bounded(self):
        item = A.parse_metric({"ADM_RATE": "0.8842"}, "admit_rate")
        self.assertEqual((item["value"], item["status"], item["unit"]), (88.42, "value", "percent"))
        bad = A.parse_metric({"ADM_RATE": "88.42"}, "admit_rate")  # >1 not a valid fraction
        self.assertEqual(bad["status"], "invalid")
        self.assertIsNone(bad["value"])

    def test_ipeds_percent_stays_0_100(self):
        item = A.parse_metric({"SATPCT": "54", "XSATPCT": "R"}, "sat_submit_pct")
        self.assertEqual((item["value"], item["status"], item["imputationFlag"]), (54.0, "value", "R"))

    def test_count_must_be_integer(self):
        item = A.parse_metric({"APPLCN": "54008.5", "XAPPLCN": "R"}, "applicants")
        self.assertEqual(item["status"], "invalid")

    def test_imputation_flag_preserved(self):
        item = A.parse_metric({"APPLCN": "54008", "XAPPLCN": "R"}, "applicants")
        self.assertEqual(item["imputationFlag"], "R")
        miss = A.parse_metric({"APPLCN": "", "XAPPLCN": "A"}, "applicants")
        self.assertEqual((miss["status"], miss["imputationFlag"]), ("missing", "A"))


class CaliberTests(unittest.TestCase):
    def test_metrics_are_rate_percent_count_usd_score(self):
        kinds = {name: A.METRICS[name]["kind"] for name in A.METRICS}
        self.assertEqual(kinds["admit_rate"], "rate")
        self.assertEqual(kinds["sat_submit_pct"], "percent")
        self.assertEqual(kinds["applicants"], "count")
        self.assertEqual(kinds["net_price_pub"], "usd")
        self.assertEqual(kinds["sat_avg"], "score")

    def test_sat_erw_and_writing_are_distinct_calibers(self):
        erw = A.METRICS["sat_erw_25"]["caliber"]
        wr = A.METRICS["sat_writing_25"]["caliber"]
        self.assertIn("NEW SAT", erw)
        self.assertIn("LEGACY old-SAT Writing", wr)
        self.assertNotEqual(erw, wr)

    def test_graduation_entering_and_graduating_cohorts_separate(self):
        cohort = A.METRICS["grad_cohort_ipeds"]["cohort"]
        comp = A.METRICS["grad_completers_150_ipeds"]["cohort"]
        self.assertIn("entering", cohort)
        self.assertIn("completers", comp)
        self.assertNotEqual(cohort, comp)

    def test_public_private_netprice_never_substituted(self):
        self.assertEqual(A.METRICS["net_price_pub"]["field"], "NPT4_PUB")
        self.assertEqual(A.METRICS["net_price_priv"]["field"], "NPT4_PRIV")
        self.assertNotEqual(A.METRICS["net_price_pub"]["field"], A.METRICS["net_price_priv"]["field"])


class BatchTests(unittest.TestCase):
    def test_mapping_universe(self):
        batch = read_json(REPORTS / "batch_manifest.json")
        m = batch["mapping"]
        self.assertEqual((m["universe"], m["matched"]), (350, 347))
        self.assertEqual(m["unmapped"], ["Q4114428", "Q499451", "Q6423659"])
        self.assertEqual(m["oneToMany"], {})

    def test_record_and_metric_counts(self):
        batch = read_json(REPORTS / "batch_manifest.json")
        self.assertEqual(batch["metricCount"], 50)
        self.assertEqual(batch["recordCount"], 17350)

    def test_generated_350_and_display_only(self):
        files = sorted((GENERATED / "us-data").glob("Q*.json"))
        self.assertEqual(len(files), 350)
        doc = read_json(files[0])
        self.assertEqual(doc["status"], "display-only-not-scored")
        self.assertEqual(doc["item"], "118")

    def test_jsonl_schema(self):
        with (GENERATED / "records.jsonl").open(encoding="utf-8") as fh:
            rec = json.loads(fh.readline())
        for key in ("qid", "unitid", "metric", "field", "raw", "value", "unit",
                    "year", "yearKnown", "cohort", "caliber", "source",
                    "sourceFile", "sourceSha256", "imputationFlag", "status"):
            self.assertIn(key, rec)

    def test_index_maps_qid_to_lines(self):
        index = read_json(GENERATED / "index.json")
        mapping = read_json(OLD / "reports/baseline_mapping.json")["mapping"]
        for qid, units in mapping.items():
            self.assertEqual(len(index[qid]["lineNumbers"]), 50 * len(units))

    def test_field_dictionary_caliber_traps(self):
        fd = read_json(GENERATED / "field_dictionary.json")
        self.assertGreaterEqual(len(fd["caliberTraps"]), 5)
        self.assertEqual(fd["sources"]["scorecard_mrc"]["observationYear"], "unknown (MRC does not publish per-metric observation year)")


class SpotValueTests(unittest.TestCase):
    def doc_for(self, unitid):
        mapping = read_json(OLD / "reports/baseline_mapping.json")["mapping"]
        qid = next(q for q, us in mapping.items() if unitid in us)
        doc = read_json(GENERATED / "us-data" / f"{qid}.json")
        return next(i for i in doc["institutions"] if i["unitid"] == unitid)

    def test_harvard_values(self):
        m = self.doc_for("166027")["metrics"]
        self.assertEqual(m["admit_rate"]["value"], 3.65)
        self.assertEqual(m["applicants"]["value"], 54008)
        self.assertEqual(m["admissions"]["value"], 1970)
        self.assertEqual(m["sat_avg"]["value"], 1553)
        self.assertEqual(m["act_composite_median"]["value"], 35)
        self.assertEqual(m["grad_rate_150_4yr"]["value"], 97.08)

    def test_uc_berkeley_test_blind(self):
        m = self.doc_for("110635")["metrics"]
        self.assertEqual(m["sat_avg"]["status"], "missing")
        self.assertEqual(m["sat_submit_pct"]["status"], "missing")

    def test_admission_rate_equals_ipeds_ratio(self):
        m = self.doc_for("166027")["metrics"]
        ratio = m["admissions"]["value"] / m["applicants"]["value"] * 100
        self.assertAlmostEqual(m["admit_rate"]["value"], ratio, places=2)

    def test_net_price_and_tuition_present(self):
        m = self.doc_for("166027")["metrics"]
        self.assertIsInstance(m["net_price_priv"]["value"], (int, float))
        self.assertIsInstance(m["tuition_out_state"]["value"], (int, float))


class ReconciliationTests(unittest.TestCase):
    def test_admit_rate_recon_small_diff(self):
        audit = read_json(REPORTS / "audit.json")
        self.assertEqual(audit["reconciliation"]["admitRateComparisons"], 312)
        self.assertLess(audit["reconciliation"]["admitRateMaxAbsDiffPct"], 0.01)

    def test_grad_rate_recon_kept_separate(self):
        audit = read_json(REPORTS / "audit.json")
        self.assertEqual(audit["reconciliation"]["gradRateComparisons"], 315)
        # grad rate diff may be large (cohort calibre), but the two calibers
        # must remain distinct fields in the generated output.
        doc = read_json(GENERATED / "us-data/Q13371.json")
        inst = next(i for i in doc["institutions"] if i["unitid"] == "166027")
        m = inst["metrics"]
        self.assertIn("grad_rate_150_4yr", m)
        self.assertIn("grad_completers_150_ipeds", m)
        self.assertIn("grad_cohort_ipeds", m)


if __name__ == "__main__":
    unittest.main(verbosity=2)
