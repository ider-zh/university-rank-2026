#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事项 142: real three-school attribution regressions (real cached data only).

Run: python -B -X utf8 -m unittest discover -s qa/tests -p 'test_real_three.py' -v
"""

from __future__ import annotations

import copy
import json
import os
import sys
import unittest

QA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(QA_DIR)
sys.path.insert(0, QA_DIR)

import acceptance_tool as at  # noqa: E402

BACKEND = os.path.join(os.path.dirname(ROOT), "school-profile-134", "backend")
RELEASE = "catalog-20260913T072051Z"
QIDS = ["Q16955", "Q49088", "Q336264"]


def load(path: str) -> dict:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


class RealThreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = load(os.path.join(QA_DIR, "baseline", "baseline.json"))
        cls.data = {}
        for qid in QIDS:
            cls.data[qid] = {
                "profile": load(os.path.join(
                    BACKEND, "public", "school-profiles", "v1", RELEASE, f"{qid}.json")),
                "evidence": load(os.path.join(
                    BACKEND, "evidence", RELEASE, f"{qid}.json")),
            }

    def errors(self, qid: str, profile: dict | None = None, evidence=True):
        d = self.data[qid]
        ev = d["evidence"] if evidence else None
        return [f for f in at.Checker(profile or d["profile"], self.baseline, qid, evidence=ev).run()
                if f.status == at.ERROR]

    def test_tsinghua_false_positives_cleared(self):
        self.assertTrue(len(self.errors("Q16955", evidence=False)) > 0)
        self.assertEqual(self.errors("Q16955"), [])

    def test_kyoto_false_positives_cleared(self):
        self.assertTrue(len(self.errors("Q336264", evidence=False)) > 0)
        self.assertEqual(self.errors("Q336264"), [])

    def test_columbia_unsupported_breakdown_is_real_error(self):
        errs = self.errors("Q49088")
        self.assertEqual(len(errs), 3)
        self.assertTrue(all(f.check == "FACT.no_unsupported_addition" for f in errs))
        self.assertTrue(all(any(n in f.message for n in ("9164", "26009")) for f in errs))
        ev = self.data["Q49088"]["evidence"]
        self.assertEqual(ev["field_evidence"]["students"]["quote"], "35,173 (fall 2024)")

    def test_scale_equivalence(self):
        self.assertEqual(at.canonical_money("179亿美元"), at.canonical_money("$17.9 billion"))
        self.assertEqual(at.canonical_money("310.7億人民幣"), at.canonical_money("31.07 billion"))
        self.assertEqual(at.canonical_money("179亿美元"), ("1.79e+10",))

    def test_month_and_word_number_normalization(self):
        self.assertEqual(at.extract_big_numbers(at.month_normalized("December 2020")),
                         at.extract_big_numbers("2020年12月"))
        self.assertEqual(at.extract_numbers(at.month_normalized("three main campuses")), ["3"])
        self.assertEqual(at.extract_numbers(at.month_normalized("Kansai Big Six")), ["6"])

    def test_founded_established_alias(self):
        self.assertEqual(at.canon_key("founded"), at.canon_key("established"))
        self.assertEqual(at.canon_key("aliases"), at.canon_key("formerNames"))
        self.assertEqual(at.canon_key("alliance"), at.canon_key("affiliations"))

    def test_king_college_alias_for_zh_anchor(self):
        qid = "Q49088"
        base = next(s for s in self.baseline["schools"] if s["qid"] == qid)
        self.assertIn("国王学院", base["requiredTokens"]["zh"])
        self.assertTrue(any("king's college" in f.casefold()
                            for f in at.TOKEN_ALIASES["国王学院"]))

    def test_no_weakening_unsupported_number(self):
        qid = "Q16955"
        profile = copy.deepcopy(self.data[qid]["profile"])
        for loc in ("zh", "en", "ja"):
            profile["locales"][loc]["infobox"].append(
                {"key": "students", "label": "Students", "valueMd": "999999"})
        self.assertTrue(any(f.check == "FACT.no_unsupported_addition"
                            for f in self.errors(qid, profile)))

    def test_no_weakening_cross_language_drift(self):
        qid = "Q16955"
        profile = copy.deepcopy(self.data[qid]["profile"])
        for item in profile["locales"]["en"]["infobox"]:
            if item.get("key") == "students":
                item["valueMd"] = "777777 students"
        self.assertTrue(any(f.check == "FACT.cross_language_drift"
                            for f in self.errors(qid, profile)))

    def test_conflicts_stay_review(self):
        for qid in ("Q16955", "Q49088"):  # Q336264 baseline has no snapshot conflicts
            d = self.data[qid]
            fs = at.Checker(d["profile"], self.baseline, qid, evidence=d["evidence"]).run()
            conflicts = [f for f in fs if f.check == "FACT.snapshot_conflict"]
            self.assertTrue(conflicts)
            self.assertTrue(all(f.status == at.REVIEW for f in conflicts))


if __name__ == "__main__":
    unittest.main(verbosity=2)
