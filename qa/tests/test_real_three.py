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
QIDS = ["Q16955", "Q49088", "Q336264", "Q11942", "Q13371", "Q16952",
        "Q152838", "Q34433", "Q738236"]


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
        ev = evidence if isinstance(evidence, dict) else (d["evidence"] if evidence else None)
        return [f for f in at.Checker(profile or d["profile"], self.baseline, qid, evidence=ev).run()
                if f.status == at.ERROR]

    def test_tsinghua_false_positives_cleared(self):
        self.assertTrue(len(self.errors("Q16955", evidence=False)) > 0)
        self.assertEqual(self.errors("Q16955"), [])

    def test_kyoto_false_positives_cleared(self):
        self.assertTrue(len(self.errors("Q336264", evidence=False)) > 0)
        self.assertEqual(self.errors("Q336264"), [])

    def test_columbia_breakdown_is_false_positive(self):
        # 事项 147: the old verdict used the wrong revision (9,761/26,888).
        self.assertEqual(self.errors("Q49088"), [])
        ev = self.data["Q49088"]["evidence"]
        self.assertEqual(ev["source"]["revisions"]["en"], 1392619960)
        self.assertEqual(ev["source"]["sha256"]["en"],
                         "7de0c1ddcc8429b967ba6b77f18d59d22682a5c1622d458eaebb2b18e71ee0bd")
        school = next(s for s in self.baseline["schools"] if s["qid"] == "Q49088")
        self.assertEqual(school["stateRevisionBinding"]["en"]["revisionId"], 1392619960)
        for key, n in (("students", "35173"), ("undergraduates", "9164"), ("postgraduates", "26009")):
            self.assertIn(n, school["numberEvidenceByKey"][key])

    def test_three_school_review_and_gap_counts(self):
        counts = []
        for qid in ("Q16955", "Q49088", "Q336264"):
            d = self.data[qid]
            counts.append(at.status_counts(
                at.Checker(d["profile"], self.baseline, qid, evidence=d["evidence"]).run()))
        self.assertEqual([c[at.REVIEW] for c in counts], [12, 15, 7])
        self.assertEqual([c[at.GAP] for c in counts], [1, 2, 1])
        self.assertEqual(sum(c[at.REVIEW] for c in counts), 34)
        self.assertEqual(sum(c[at.GAP] for c in counts), 4)

    def test_revision_mismatch_is_error(self):
        ev = copy.deepcopy(self.data["Q49088"]["evidence"])
        ev["source"]["revisions"]["en"] = 1392194294
        self.assertTrue(any(f.check == "STRUCT.evidence_binding"
                            for f in self.errors("Q49088", evidence=ev)))

    def test_swapped_undergrad_postgrad_is_error(self):
        qid = "Q49088"
        profile = copy.deepcopy(self.data[qid]["profile"])
        for loc in profile["locales"].values():
            loc["infobox"].extend([
                {"key": "undergraduates", "label": "Undergraduates", "valueMd": "26,009 (fall 2024)"},
                {"key": "postgraduates", "label": "Postgraduates", "valueMd": "9,164 (fall 2024)"},
            ])
        errs = self.errors(qid, profile)
        self.assertTrue(any(f.check == "FACT.no_unsupported_addition" and
                            ("26009" in f.message or "9164" in f.message) for f in errs))

    def test_description_undergrad_postgrad_swap_is_error(self):
        qid = "Q49088"
        for loc in ("zh", "en", "ja"):
            profile = copy.deepcopy(self.data[qid]["profile"])
            text = profile["locales"][loc]["descriptionMd"]
            swapped = text.replace("9,164", "TMP").replace("26,009", "9,164").replace("TMP", "26,009")
            profile["locales"][loc]["descriptionMd"] = swapped
            errs = self.errors(qid, profile)
            self.assertTrue(any(f.check == "FACT.field_semantics" for f in errs), loc)

    def test_missing_source_qid_is_error(self):
        ev = copy.deepcopy(self.data["Q49088"]["evidence"])
        ev["source"].pop("qid", None)
        self.assertTrue(any(f.check == "STRUCT.evidence_binding"
                            and "qid" in f.message for f in self.errors("Q49088", evidence=ev)))

    def test_missing_source_sha256_is_error(self):
        ev = copy.deepcopy(self.data["Q49088"]["evidence"])
        ev["source"].pop("sha256", None)
        self.assertTrue(any(f.check == "STRUCT.evidence_binding"
                            and "sha256" in f.message for f in self.errors("Q49088", evidence=ev)))

    def test_missing_source_revisions_is_error(self):
        ev = copy.deepcopy(self.data["Q49088"]["evidence"])
        ev["source"].pop("revisions", None)
        self.assertTrue(any(f.check == "STRUCT.evidence_binding"
                            and "revisions" in f.message for f in self.errors("Q49088", evidence=ev)))

    def test_whole_language_source_deletion_is_error(self):
        qid = "Q16955"  # baseline binding has en + zh
        for lang in ("en", "zh"):
            ev = copy.deepcopy(self.data[qid]["evidence"])
            ev["source"]["revisions"].pop(lang, None)
            ev["source"]["sha256"].pop(lang, None)
            errs = self.errors(qid, evidence=ev)
            self.assertTrue(any(f.check == "STRUCT.evidence_binding"
                                and "整语种缺失" in f.message for f in errs), lang)

    def test_single_language_source_is_not_hurt(self):
        qid = "Q49088"  # baseline binding has only en; deleting zh is not expected
        ev = copy.deepcopy(self.data[qid]["evidence"])
        ev["source"]["revisions"].pop("zh", None)
        ev["source"]["sha256"].pop("zh", None)
        self.assertEqual(self.errors(qid, evidence=ev), [])

    def test_supported_cross_language_forms_are_not_errors(self):
        # ETH: 13,000 employees, two campuses, four institutes, CHF compound amounts.
        # Harvard: 2,000万册 == 20 million volumes.
        for qid, needles in (
                ("Q11942", ("13000", "2.051e+09", "1.394e+09")),
                ("Q13371", ("2000",))):
            d = self.data[qid]
            msgs = " ".join(f.message for f in at.Checker(
                d["profile"], self.baseline, qid, evidence=d["evidence"]).run()
                if f.status == at.ERROR)
            for n in needles:
                self.assertNotIn(n, msgs, (qid, n))

    def test_eth_budget_role_swap_is_error(self):
        qid = "Q11942"
        profile = copy.deepcopy(self.data[qid]["profile"])
        p1 = "**CHF 2.051 billion** (2'051 Mio. CHF)"
        p2 = "CHF 666 million (666 Mio. CHF)"
        for item in profile["locales"]["en"]["infobox"]:
            if item.get("key") == "budget":
                v = item["valueMd"]
                item["valueMd"] = v.replace(p1, "__P1__").replace(p2, p1).replace("__P1__", p2)
        self.assertTrue(any(f.check == "FACT.money_role_mismatch"
                            for f in self.errors(qid, profile)))
        # legal restatement: same roles, different notation
        legal = copy.deepcopy(self.data[qid]["profile"])
        for item in legal["locales"]["en"]["infobox"]:
            if item.get("key") == "budget":
                item["valueMd"] = item["valueMd"].replace("2'051 Mio. CHF", "CHF 2.051 billion") \
                    .replace("666 Mio. CHF", "CHF 666 million")
        self.assertEqual(self.errors(qid, legal), [])

    def test_goettingen_personnel_role_swap_is_error(self):
        qid = "Q152838"
        profile = copy.deepcopy(self.data[qid]["profile"])
        for item in profile["locales"]["en"]["infobox"]:
            if item.get("key") == "faculty":
                item["valueMd"] = item["valueMd"].replace("3,941", "TMP") \
                    .replace("515 professors", "3,941 professors").replace("TMP", "515")
        self.assertTrue(any(f.check == "FACT.role_number_mismatch"
                            for f in self.errors(qid, profile)))

    def test_goettingen_including_professors_is_error(self):
        qid = "Q152838"
        profile = copy.deepcopy(self.data[qid]["profile"])
        for item in profile["locales"]["en"]["infobox"]:
            if item.get("key") == "faculty":
                item["valueMd"] = item["valueMd"].replace("excluding professors", "including professors")
        self.assertTrue(any(f.check == "FACT.inclusion_mismatch"
                            for f in self.errors(qid, profile)))
        legal = copy.deepcopy(self.data[qid]["profile"])
        for item in legal["locales"]["en"]["infobox"]:
            if item.get("key") == "faculty":
                item["valueMd"] = item["valueMd"].replace("excluding professors", "without professors")
        self.assertEqual(self.errors(qid, legal), [])

    def test_pku_era_year_mutation_is_error(self):
        qid = "Q16952"
        for year in ("1948", "1987"):
            profile = copy.deepcopy(self.data[qid]["profile"])
            profile["locales"]["en"]["descriptionMd"] = \
                profile["locales"]["en"]["descriptionMd"].replace("after 1949", "after " + year)
            self.assertTrue(any(f.check == "FACT.era_anchor_mismatch"
                                for f in self.errors(qid, profile)), year)
        legal = copy.deepcopy(self.data[qid]["profile"])
        legal["locales"]["en"]["descriptionMd"] = \
            legal["locales"]["en"]["descriptionMd"].replace("after 1949", "since 1949")
        self.assertEqual(self.errors(qid, legal), [])

    def test_eth_amount_tampering_is_error(self):
        qid = "Q11942"
        for loc, old, new in (("en", "666", "999"), ("ja", "5,100", "5,200"),
                              ("ja", "6,600", "7,600")):
            profile = copy.deepcopy(self.data[qid]["profile"])
            for item in profile["locales"][loc]["infobox"]:
                if item.get("key") == "budget":
                    item["valueMd"] = item["valueMd"].replace(old, new)
            errs = self.errors(qid, profile)
            self.assertTrue(any(f.check == "FACT.no_unsupported_addition"
                                for f in errs), (loc, old))

    def test_eth_employee_number_swap_is_error(self):
        qid = "Q11942"
        for loc in ("zh", "ja"):
            profile = copy.deepcopy(self.data[qid]["profile"])
            t = profile["locales"][loc]["descriptionMd"]
            profile["locales"][loc]["descriptionMd"] = (
                t.replace("13'000", "23'000").replace("13,000", "23,000"))
            self.assertTrue(any(f.check == "FACT.subject_number_collision"
                                for f in self.errors(qid, profile)), loc)

    def test_goettingen_ten_million_is_supported(self):
        qid = "Q152838"
        self.assertEqual(self.errors(qid), [])
        self.assertIn("一千万", self.data[qid]["profile"]["locales"]["zh"]["descriptionMd"])
        self.assertEqual(at.cn_to_int("一千万"), 10000000)

    def test_oxford_nus_harvard_current_tokens(self):
        # review5: these former anchors are no longer in the current source.
        for qid in ("Q34433", "Q738236", "Q13371"):
            self.assertEqual(self.errors(qid), [])

    def test_pku_review5_after_1949_is_supported(self):
        qid = "Q16952"
        # review5: 三语已还原为「1949 年后 / after 1949 / 1949 年以後」
        self.assertEqual(self.errors(qid), [])
        for loc, frag in (("zh", "1949年后"), ("en", "after 1949"), ("ja", "1949年以後")):
            self.assertIn(frag, self.data[qid]["profile"]["locales"][loc]["descriptionMd"])

    def test_pku_precise_1949_is_error(self):
        qid = "Q16952"
        profile = copy.deepcopy(self.data[qid]["profile"])
        for loc in ("zh", "en", "ja"):
            t = profile["locales"][loc]["descriptionMd"]
            profile["locales"][loc]["descriptionMd"] = (
                t.replace("1949年后", "1949年").replace("after 1949", "in 1949")
                 .replace("1949年以後", "1949年"))
        self.assertTrue(any("1949" in f.message for f in self.errors(qid, profile)))

    def test_missing_source_language_binding_is_error(self):
        ev = copy.deepcopy(self.data["Q49088"]["evidence"])
        ev["source"]["revisions"].pop("en", None)
        self.assertTrue(any(f.check == "STRUCT.evidence_binding"
                            and "配套" in f.message for f in self.errors("Q49088", evidence=ev)))

    def test_wrong_semester_year_is_error(self):
        qid = "Q49088"
        profile = copy.deepcopy(self.data[qid]["profile"])
        for loc in profile["locales"].values():
            for item in loc["infobox"]:
                if item.get("key") == "students":
                    item["valueMd"] = "35,173 (fall 2023)"
        self.assertTrue(any(f.check == "FACT.year_mismatch" for f in self.errors(qid, profile)))

    def test_unsupported_full_text_number_is_error(self):
        qid = "Q49088"
        profile = copy.deepcopy(self.data[qid]["profile"])
        for loc in profile["locales"].values():
            loc["descriptionMd"] += " 另有 999999 名学生。"
        self.assertTrue(any(f.check == "FACT.no_unsupported_addition"
                            and "999999" in f.message for f in self.errors(qid, profile)))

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
