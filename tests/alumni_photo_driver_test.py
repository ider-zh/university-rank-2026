import hashlib
import json
import unittest

from infra.unirank_migration.alumni_photo_driver import compute_data_version, driver_summary
from infra.unirank_migration.alumni_photo_union import REVIEW_POLICY


class DriverSummaryTest(unittest.TestCase):
    def test_manifest_sha_and_zero_plan(self):
        mbytes = b'{"inputs":{"wikidata":"20261207"}}'
        dv = hashlib.sha256(mbytes).hexdigest()
        roster = {"universities": [{"qid": "Q1"}, {"qid": "Q2"}]}
        ledger = {
            "Q1:" + dv: {"state": "published", "dataVersion": dv, "schoolQid": "Q1", "reviewPolicy": REVIEW_POLICY},
            "Q2:" + dv: {"state": "no_people", "dataVersion": dv, "schoolQid": "Q2", "reviewPolicy": REVIEW_POLICY},
        }
        s = driver_summary(mbytes, roster, ledger)
        self.assertEqual(s["dataVersion"], dv)
        self.assertEqual(s["seedCount"], 2)
        self.assertEqual(s["planCount"], 0)
        self.assertEqual(s["preparedPending"], 0)
        self.assertEqual(s["ledgerCounts"], {"published": 1, "no_people": 1})

    def test_new_school_planned_and_prepared_pending(self):
        mbytes = b'{"v":2}'
        dv = compute_data_version(mbytes)
        roster = {"universities": [{"qid": "Q1"}, {"qid": "Q2"}, {"qid": "Q3"}]}
        ledger = {
            "Q1:" + dv: {"state": "prepared", "dataVersion": dv, "schoolQid": "Q1", "reviewPolicy": REVIEW_POLICY},
        }
        s = driver_summary(mbytes, roster, ledger)
        self.assertEqual(s["preparedPending"], 1)
        self.assertEqual(s["planCount"], 2)
        self.assertEqual(s["planActions"], {"new_school": 2})


if __name__ == "__main__":
    unittest.main()
