#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reproducible unit tests for the offline acceptance tool and the 12-school baseline.

Run from the worktree root:
    python -m unittest discover -s qa/tests -p 'test_*.py' -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest

QA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(QA_DIR)
sys.path.insert(0, QA_DIR)

import acceptance_tool as at  # noqa: E402

BASELINE_PATH = os.path.join(QA_DIR, "baseline", "baseline.json")
QIDS = ["Q13371", "Q49088", "Q34433", "Q16952", "Q16955", "Q11942",
        "Q738236", "Q336264", "Q15570", "Q221653", "Q152838", "Q632558"]


class BaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BASELINE_PATH, "r", encoding="utf-8-sig") as fh:
            cls.baseline = json.load(fh)

    def test_covers_all_12_qids(self):
        self.assertEqual(self.baseline["qids"], QIDS)
        self.assertEqual([s["qid"] for s in self.baseline["schools"]], QIDS)
        self.assertEqual(self.baseline["baselineVersion"], "school-profile-qa-baseline-v1")

    def test_each_school_has_traceable_fields(self):
        for s in self.baseline["schools"]:
            with self.subTest(qid=s["qid"]):
                self.assertIn("qid", s)
                self.assertTrue(s["keyFacts"])
                self.assertTrue(s["lead"]["zh"]["paragraphs"])
                self.assertTrue(s["lead"]["en"]["paragraphs"])
                self.assertTrue(s["infobox"]["zh"]["fields"])
                self.assertTrue(s["infobox"]["en"]["fields"])
                self.assertIn("allowedNumbers", s)
                self.assertIn("requiredTokens", s)
                self.assertIn("boundaries", s)
                self.assertIn("oldVersionLost", s)
                for kf in s["keyFacts"]:
                    for loc, v in kf["values"].items():
                        self.assertIn("sourcePath", v, f"{s['qid']}/{kf['key']}/{loc}")
                        self.assertIn("sourceSnapshot", v)

    def test_ja_original_is_marked_gap(self):
        for s in self.baseline["schools"]:
            with self.subTest(qid=s["qid"]):
                self.assertEqual(s["lead"]["ja"]["status"], "待核/缺口")
                self.assertEqual(s["infobox"]["ja"]["status"], "待核/缺口")
                self.assertIn("reason", s["lead"]["ja"])

    def test_tsinghua_old_value_29_is_recorded(self):
        s = next(s for s in self.baseline["schools"] if s["qid"] == "Q16955")
        self.assertTrue(any("29" in o["observed"] and "1911" in o["resolution"]
                            for o in s["oldVersionLost"]))
        self.assertTrue(any(b["type"] == "same-name-boundary" and "Tsinghua Holdings" in b["detail"]
                            for b in s["boundaries"]))


class HelperTests(unittest.TestCase):
    def test_markdown_violations(self):
        self.assertTrue(at.markdown_violations("<script>x</script>"))
        self.assertTrue(at.markdown_violations("[x](http://x)"))
        self.assertTrue(at.markdown_violations("**未闭合"))
        self.assertTrue(at.markdown_violations("![img](http://x)"))
        self.assertEqual(at.markdown_violations("普通段落。\n\n**粗体**与*斜体*。"), [])

    def test_website_validation(self):
        self.assertEqual(at.website_violations("https://harvard.edu"), [])
        self.assertEqual(at.website_violations("http://example.edu/path?q=1"), [])
        self.assertTrue(at.website_violations("javascript:alert(1)"))
        self.assertTrue(at.website_violations("[官网](https://x)"))
        self.assertTrue(at.website_violations("https://x y"))

    def test_number_extraction_chinese_numerals(self):
        nums = at.extract_numbers("十所学院及一所高等研究院，创建于1898年")
        self.assertIn("10", nums)
        self.assertIn("1", nums)
        self.assertIn("1898", nums)


class CheckerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = at.synthetic_baseline()

    def test_error_fixture_reports_blocking_items(self):
        findings = at.Checker(at.synthetic_profile(False), self.baseline, "Q9999999").run()
        names = {f.check for f in findings}
        for required in ["STRUCT.schemaVersion", "STRUCT.locales_complete", "STRUCT.key_order",
                         "STRUCT.valueMd_nonempty", "MARKDOWN.allowed_only", "FACT.subject",
                         "FACT.no_unsupported_addition", "FACT.key_parenthesis", "WEBSITE.valid",
                         "FACT.value_consistency", "FACT.cross_language_drift"]:
            self.assertIn(required, names)
        self.assertTrue(any(f.status == at.ERROR for f in findings))

    def test_good_fixture_has_no_errors(self):
        findings = at.Checker(at.synthetic_profile(True), self.baseline, "Q9999999").run()
        self.assertFalse([f for f in findings if f.status == at.ERROR])

    def test_qid_mismatch_is_caught(self):
        findings = at.Checker(at.synthetic_profile(True), self.baseline, "Q1111111").run()
        self.assertTrue(any(f.check == "STRUCT.qid_match" and f.status == at.ERROR for f in findings))

    def test_real_old_profile_reports_ja_omission_and_drift(self):
        path = os.path.join(QA_DIR, "selftest", "fixtures", "old_Q13371.json")
        if not os.path.exists(path):
            self.skipTest("先运行 python qa/selftest/make_old_profile.py --all")
        with open(path, "r", encoding="utf-8-sig") as fh:
            profile = json.load(fh)
        with open(BASELINE_PATH, "r", encoding="utf-8-sig") as fh:
            baseline = json.load(fh)
        findings = at.Checker(profile, baseline, "Q13371").run()
        self.assertTrue(any(f.check == "STRUCT.descriptionMd_nonempty" and f.locale == "ja"
                            and f.status == at.ERROR for f in findings))
        self.assertTrue(any(f.check == "FACT.cross_language_drift" and f.status == at.ERROR
                            for f in findings))


class LiveBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BASELINE_PATH, "r", encoding="utf-8-sig") as fh:
            cls.baseline = json.load(fh)

    def test_live_index_has_20_verified_files(self):
        idx = self.baseline["liveWikitextIndex"]
        self.assertEqual(len(idx), 20)
        self.assertTrue(all(r["shaVerified"] for r in idx))
        self.assertEqual({r["qid"] for r in idx}, set(QIDS))

    def test_old_snapshot_and_live_revisions_are_separate(self):
        old_revs = sum(bool(t.get("revision")) for s in self.baseline["schools"]
                       for t in s["sitelinks"].values())
        self.assertEqual(old_revs, 9)
        for s in self.baseline["schools"]:
            self.assertIn("liveSitelinks", s)
            self.assertTrue(s["liveSitelinks"])
            self.assertTrue(s["liveSources"])
            for src in s["liveSources"]:
                self.assertTrue(src["shaVerified"])
                self.assertTrue(src["leadExcerpt"])
                self.assertIn("infoboxFields", src)

    def test_kyoto_has_ja_live_source(self):
        s = next(s for s in self.baseline["schools"] if s["qid"] == "Q336264")
        self.assertIn("ja", s["liveSitelinks"])
        self.assertEqual(s["liveSitelinks"]["ja"]["revisionId"], 112133968)
        self.assertTrue(s["liveFieldComparison"])

    def test_non_japanese_schools_do_not_require_ja_original(self):
        for s in self.baseline["schools"]:
            if s["qid"] != "Q336264":
                self.assertNotIn("ja", s["liveSitelinks"])


class RegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = at.synthetic_baseline()

    def errors_for(self, mutate):
        p = at.synthetic_profile(True)
        mutate(p)
        return [f.check for f in at.Checker(p, self.baseline, "Q9999999").run()
                if f.status == at.ERROR]

    def test_bad_markup_in_infobox_value(self):
        self.assertIn("MARKDOWN.infobox_value",
                      self.errors_for(lambda p: p["locales"]["en"]["infobox"][1].__setitem__(
                          "valueMd", "<b>10,000</b>")))

    def test_empty_label(self):
        self.assertIn("STRUCT.label_nonempty",
                      self.errors_for(lambda p: p["locales"]["en"]["infobox"][0].__setitem__("label", "")))

    def test_duplicate_key(self):
        def dup(p):
            for v in p["locales"].values():
                v["infobox"].append(v["infobox"][0].copy())
        self.assertIn("STRUCT.duplicate_key", self.errors_for(dup))

    def test_evidence_leak(self):
        self.assertIn("STRUCT.internal_field_leak",
                      self.errors_for(lambda p: p.update(evidence={"internal": "test"})))

    def test_currency_drift(self):
        def cur(p):
            for k, v in p["locales"].items():
                v["infobox"].append({"key": "budget", "label": "Budget",
                                     "valueMd": ("JPY" if k == "ja" else "USD") + " 10000"})
        self.assertIn("FACT.currency_drift", self.errors_for(cur))

    def test_missing_zh_does_not_crash(self):
        self.assertIn("STRUCT.locales_complete",
                      self.errors_for(lambda p: p["locales"].pop("zh")))

    def test_null_row_does_not_crash(self):
        self.assertIn("STRUCT.infobox_item",
                      self.errors_for(lambda p: p["locales"]["en"]["infobox"].append(None)))

    def test_version_mismatch_is_error(self):
        self.assertIn("STRUCT.release",
                      self.errors_for(lambda p: p.__setitem__("release", "stale")))

    def test_ja_copy_is_error(self):
        def copy_en(p):
            p["locales"]["ja"]["descriptionMd"] = p["locales"]["en"]["descriptionMd"]
        self.assertIn("FACT.ja_not_copied", self.errors_for(copy_en))

    def test_control_ja_is_real_japanese_and_differs(self):
        p = at.synthetic_profile(True)
        ja = p["locales"]["ja"]["descriptionMd"]
        en = p["locales"]["en"]["descriptionMd"]
        self.assertNotEqual(at.norm_text(ja), at.norm_text(en))
        self.assertRegex(ja, r"[\u3040-\u30ff\u4e00-\u9fff]")


if __name__ == "__main__":
    unittest.main(verbosity=2)
