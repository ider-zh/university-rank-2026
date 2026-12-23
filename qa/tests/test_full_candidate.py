#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Full-candidate regression tests for事项 139, using the real cached corpus.

These exercise Checker.run on complete school-profile-v1-shaped candidates and
verify the real live baseline's lead excerpts and parentheticals. No synthetic
school facts are asserted as real. Run from the worktree root:
    python -B -X utf8 -m unittest discover -s qa/tests -p 'test_full_candidate.py' -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest

QA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, QA_DIR)

import acceptance_tool as at  # noqa: E402

BASELINE_PATH = os.path.join(QA_DIR, "baseline", "baseline.json")


def load_baseline() -> dict:
    with open(BASELINE_PATH, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


class FullCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = load_baseline()
        cls.utrecht = next(s for s in cls.baseline["schools"] if s["qid"] == "Q221653")

    def candidate(self, qid: str, infobox_values: dict[str, dict[str, str]],
                  descriptions: dict[str, str] | None = None) -> dict:
        school = next(s for s in self.baseline["schools"] if s["qid"] == qid)
        locales = {}
        for loc in ("zh", "en", "ja"):
            tokens = school["requiredTokens"].get(loc, [])
            desc = (descriptions or {}).get(
                loc, school["names"].get("en", "Example") + " " + " ".join(tokens)
            )
            fields = []
            for key, vals in infobox_values.items():
                if loc in vals:
                    fields.append({"key": key, "label": key, "valueMd": vals[loc]})
            locales[loc] = {"descriptionMd": desc, "infobox": fields}
        return {
            "schemaVersion": "school-profile-v1", "release": self.baseline["release"],
            "qid": qid, "locales": locales,
        }

    def errors(self, profile: dict, qid: str):
        return [f for f in at.Checker(profile, self.baseline, qid).run()
                if f.status == at.ERROR]

    def test_utrecht_cross_language_drift_is_reported(self):
        profile = self.candidate("Q221653", {
            "students": {"zh": "39,008", "en": "999999", "ja": "999999"}
        })
        errs = self.errors(profile, "Q221653")
        checks = {f.check for f in errs}
        self.assertIn("FACT.cross_language_drift", checks)
        self.assertIn("FACT.no_unsupported_addition", checks)

    def test_utrecht_unified_current_value_not_false_positive(self):
        profile = self.candidate("Q221653", {
            "students": {"zh": "38,493", "en": "38,493", "ja": "38,493"}
        })
        self.assertEqual(self.errors(profile, "Q221653"), [])

    def test_conflict_does_not_suppress_cross_language_check(self):
        self.assertTrue(any(c["key"] == "students" for c in self.utrecht["snapshotCurrentConflicts"]))
        profile = self.candidate("Q221653", {
            "students": {"zh": "39,008", "en": "38,493", "ja": "38,493"}
        })
        self.assertTrue(any(f.check == "FACT.cross_language_drift"
                            for f in self.errors(profile, "Q221653")))

    def test_founding_year_cannot_be_student_count(self):
        profile = self.candidate("Q221653", {
            "students": {"zh": "1636", "en": "1636", "ja": "1636"}
        })
        errs = self.errors(profile, "Q221653")
        self.assertTrue(any(f.check == "FACT.field_semantics" and "建校年" in f.message
                            for f in errs))

    def test_statistical_year_cannot_be_founding_year(self):
        profile = self.candidate("Q221653", {
            "established": {"zh": "2023", "en": "2023", "ja": "2023"}
        })
        errs = self.errors(profile, "Q221653")
        self.assertTrue(any(f.check == "FACT.field_semantics" and "统计年" in f.message
                            for f in errs))

    def test_count_with_statistical_year_is_valid(self):
        profile = self.candidate("Q221653", {
            "students": {"zh": "38,493 (2023)", "en": "38,493 (2023)", "ja": "38,493 (2023)"}
        })
        errs = self.errors(profile, "Q221653")
        self.assertFalse(any(f.check == "FACT.field_semantics" for f in errs))
        self.assertFalse(any(f.check == "FACT.no_unsupported_addition" for f in errs))


class RealParentheticalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = load_baseline()
        cls.sources = {
            (s["qid"], src["language"]): src
            for s in cls.baseline["schools"] for src in s["liveSources"]
        }

    def test_all_20_parenthetical_checks_pass(self):
        self.assertEqual(len(self.sources), 20)
        for key, src in self.sources.items():
            with self.subTest(key=key):
                self.assertEqual(src["parentheticalIssues"], [])

    def test_kyoto_ja_keeps_english_name(self):
        src = self.sources[("Q336264", "ja")]
        self.assertIn("Kyoto University", src["leadExcerpt"])
        self.assertIn("Kyoto University", "；".join(src["keyParentheticals"]))
        self.assertNotIn("（きょうとだいがく、）", src["leadExcerpt"])

    def test_cuhk_zh_has_no_unsupported_simplified_name(self):
        src = self.sources[("Q15570", "zh")]
        self.assertTrue(src["leadExcerpt"].startswith("香港中文大學"))
        self.assertNotIn("香港中文大学", src["leadExcerpt"])

    def test_lead_excerpts_still_have_subjects(self):
        for (qid, lang), src in self.sources.items():
            lead = src["leadExcerpt"]
            with self.subTest(qid=qid, lang=lang):
                self.assertFalse(lead.startswith(("{{", "mini|", "]]", "，", "(", "（", ", ")))
                self.assertTrue(lead[0].isalnum() or "\u4e00" <= lead[0] <= "\u9fff")


if __name__ == "__main__":
    unittest.main(verbosity=2)
