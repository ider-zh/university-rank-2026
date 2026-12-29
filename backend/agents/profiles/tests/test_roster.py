import json
import tempfile
import unittest
from pathlib import Path

from backend.agents.profiles.roster import (
    build_batch_plan,
    load_ranking,
    reconcile_fixed_batch,
    reconcile_site_manifest,
)


def row(qid, zh, en, cc, status="eligible"):
    return {
        "id": qid,
        "names": {"zh": zh, "en": en},
        "countryCode": cc,
        "eligibility": {"status": status},
    }


class RosterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ranking.json"
        universities = [
            row("Q13371", "哈佛大学", "Harvard University", "US"),
            row("Q49088", "哥伦比亚大学", "Columbia University", "US"),
            row("Q34433", "牛津大学", "University of Oxford", "GB"),
            row("Q16952", "北京大学", "Peking University", "CN"),
            row("Q16955", "清华大学", "Tsinghua University", "CN"),
            row("Q11942", "苏黎世联邦理工学院", "ETH Zurich", "CH"),
            row("Q738236", "新加坡国立大学", "NUS", "SG"),
            row("Q336264", "京都大学", "Kyoto University", "JP"),
            row("Q15570", "香港中文大学", "CUHK", "HK"),
            row("Q221653", "乌得勒支大学", "Utrecht University", "NL"),
            row("Q152838", "哥廷根大学", "University of Göttingen", "DE"),
            row("Q632558", "哈尔滨工业大学", "HIT", "CN"),
            row("Q999", "某不合格校", "Nope", "US", status="rejected"),
        ]
        self.path.write_text(
            json.dumps(
                {"schemaVersion": "1.0.0", "release": "catalog-test", "universities": universities},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_and_primary_language(self):
        r = load_ranking(self.path)
        self.assertEqual(r.release, "catalog-test")
        self.assertEqual(len(r.eligible), 12)
        self.assertEqual(r.primary_language("Q16955"), "zh")
        self.assertEqual(r.primary_language("Q336264"), "ja")
        self.assertEqual(r.primary_language("Q221653"), "nl")
        self.assertEqual(r.primary_language("Q49088"), "en")

    def test_fixed_batch_reports_spec_qid_name_conflict(self):
        r = load_ranking(self.path)
        rep = reconcile_fixed_batch(r)
        self.assertEqual(rep["missing_from_ranking"], [])
        self.assertEqual(rep["not_eligible"], [])
        codes = {m.get("code") for m in rep["mismatches"]}
        self.assertIn("SPEC_FIRST3_VS_PRIORITY_NAMES", codes)
        self.assertEqual(rep["priority_qids"], ["Q16955", "Q49088", "Q336264"])
        names = {x["qid"]: x["name_zh"] for x in rep["rows"]}
        self.assertEqual(names["Q13371"], "哈佛大学")
        self.assertEqual(names["Q34433"], "牛津大学")

    def test_site_manifest_missing_and_diff(self):
        r = load_ranking(self.path)
        missing = reconcile_site_manifest(r, Path(self.tmp.name) / "nope.json")
        self.assertEqual(missing["status"], "missing")
        manifest = Path(self.tmp.name) / "m.json"
        manifest.write_text(
            json.dumps({"release": "catalog-test", "universityIds": ["Q13371", "Q49088"]}),
            encoding="utf-8",
        )
        ok = reconcile_site_manifest(r, manifest)
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["site_count"], 2)
        self.assertIn("Q16955", ok["eligible_not_on_site"])
        self.assertEqual(ok["site_not_eligible"], [])

    def test_site_manifest_university_file_entries(self):
        r = load_ranking(self.path)
        manifest = Path(self.tmp.name) / "files.json"
        manifest.write_text(
            json.dumps(
                {
                    "release": "catalog-test",
                    "universityCount": 2,
                    "files": [
                        {"path": "/data/catalog-test/universities/Q13371.json"},
                        {"path": "/data/catalog-test/universities/Q49088.json"},
                        {"path": "/data/catalog-test/manifest.json"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        ok = reconcile_site_manifest(r, manifest)
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["manifest_format"], "files.universities")
        self.assertEqual(ok["site_count"], 2)
        self.assertNotIn("count_warning", ok)

    def test_batch_plan_excludes_ineligible_and_keeps_order(self):
        r = load_ranking(self.path)
        plan = build_batch_plan(r, fixed_qids=["Q16955"], priority_qids=["Q16955"])
        self.assertEqual(plan["eligible_total"], 12)
        self.assertEqual(plan["excluded_total"], 1)
        self.assertEqual([i["qid"] for i in plan["items"]][:3], ["Q13371", "Q49088", "Q34433"])
        self.assertEqual(plan["primary_language_counts"]["zh"], 4)
        self.assertTrue(plan["items"][4]["priority"])


if __name__ == "__main__":
    unittest.main()
