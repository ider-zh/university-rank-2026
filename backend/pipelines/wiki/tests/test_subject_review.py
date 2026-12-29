"""Safety cases for the offline revision of the pilot label aggregation."""
from copy import deepcopy
import json
from backend.pipelines.wiki.validate import REPORTS
import unittest

from jsonschema import Draft202012Validator

from backend.pipelines.wiki.live_tags import classify, summarize, chinese_subject
from backend.pipelines.wiki.tags import aggregate, decide, load_dictionary
from backend.pipelines.wiki.validate import ROOT, read_jsonl


def evidence(lang, title, text, label="project_211", verdict="positive"):
    status = classify(dict(language=lang, subject=title, text=text, label=label), verdict)
    return dict(subject="Q1", language=lang, title=title, quote=text, status=status)


class SubjectTests(unittest.TestCase):
    def setUp(self):
        self.zh = evidence("zh", "示例大学", "示例大学是原[[211工程]]重点建设大学。")
        self.it = evidence("en", "Example University", "It is part of [[Project 211]].")

    def test_unresolved_not_corroboration_or_veto(self):
        self.assertEqual(self.it["status"], "ambiguous")
        self.assertEqual(summarize([self.it], "Q1", "project_211"), "conflict")
        spec = load_dictionary(ROOT/"fixtures/tags/label-dictionary.json")["labels"][2]
        case = dict(case_id="test", qid="Q1", label=spec["id"])
        for pair in ([self.it, self.zh], [self.zh, self.it]):
            wiki = dict(status=summarize(pair, "Q1", spec["id"]), evidence=pair)
            for asserted, state in [(True, "dual_source"), (False, "single_source")]:
                result = decide(case, spec, dict(asserted=asserted), wiki)
                self.assertEqual(result["evidence_state"], state)
                self.assertEqual(aggregate([result])[0]["evidence_state"], state)
            self.assertEqual(self.it["status"], "ambiguous")

    def test_denial_and_subject_conflicts_stay_in_review(self):
        for other in [
            evidence("en", "Example University", "It is not part of Project 211."),
            evidence("zh", "示例大学", "示例大学未入选[[211工程]]。"),
            evidence("en", "Example University", "Other College is part of Project 211."),
            evidence("en", "Example University", "Other College near Example University is part of Project 211."),
            evidence("en", "Example University", "It is said that Other College is part of Project 211."),
            dict(self.it, subject="Q2"), dict(self.zh, title="另一个主体"), dict(self.zh, status="conflict"),
            dict(self.zh, status="ambiguous"), dict(self.it, quote="It was never part of Project 211."),
        ]:
            for pair in ([self.zh, self.it, other], [other, self.it, self.zh]):
                with self.subTest(other=other):
                    self.assertEqual(summarize(pair, "Q1", "project_211"), "conflict")

    def test_full_titles_only(self):
        for title, variant in [("中国科学技术大学", "中國科學技術大學"), ("北京邮电大学", "北京郵電大學"),
                               ("清华大学", "清華大學"), ("倫敦大學", "伦敦大学")]:
            self.assertTrue(chinese_subject(title, variant+"是原211工程重点建设大学。"))
            for bad in [variant+"附属中学是", "另一校提到"+variant+"是", variant[:-1]+"是", variant+"分校是"]:
                self.assertFalse(chinese_subject(title, bad))

    def test_project_predicate_is_label_specific(self):
        self.assertEqual(summarize([self.it, self.zh], "Q1", "project_985"), "conflict")
        for lang, title, quote in [
                ("zh", "示例大学", "示例大学是原211工程重点建设大学，另有985工程优势学科创新平台。"),
                ("en", "Example University", "Example University was part of Project 211 and discussed Project 985.")]:
            self.assertEqual(evidence(lang, title, quote, "project_211")["status"], "positive")
            self.assertEqual(evidence(lang, title, quote, "project_985")["status"], "mention")


@unittest.skipUnless((REPORTS / "pilot-31").exists(), "sealed pilot data required")
class VocabularyTests(unittest.TestCase):
    def test_sealed_and_reviewed_evidence(self):
        from backend.pipelines.wiki.pilot.review import compare
        folder = REPORTS/"pilot-31-review"
        old = read_jsonl(REPORTS/"pilot-31/tag-records.jsonl")
        new = read_jsonl(folder/"tag-records.jsonl")
        self.assertEqual(compare(old, new), json.loads((folder/"changes.json").read_bytes()))
        row = next(r for r in new if r["wikipedia_evidence"][0]["evidence"])
        row["wikipedia_evidence"][0]["evidence"][0]["offset"] += 1
        with self.assertRaises(ValueError):
            compare(old, new)

    def test_required_vocabulary_and_invalid_types(self):
        schema = Draft202012Validator(json.loads((ROOT/"schemas/tag-output.schema.json").read_bytes()))
        historical = json.loads((REPORTS/"pilot-31/tag-report.json").read_bytes())
        self.assertEqual(len(list(schema.iter_errors(historical))), 2)
        report = dict(historical, vocabulary=json.loads((ROOT/"schemas/tag-vocabulary.json").read_bytes()))
        schema.validate(report)
        for section, key in [("period_forms", "canonical"), ("integration_vocabulary", "publication_allowed")]:
            for mode in ("missing", "type", "extra"):
                bad = deepcopy(report)
                v = bad["vocabulary"]
                if mode == "missing":
                    del v[section]
                elif mode == "type":
                    v[section][key] = "invalid"
                else:
                    v[section]["unsupported"] = True
                self.assertFalse(schema.is_valid(bad))
        for key, value in [("decision", "dual_source"), ("evidence_state", "supported"),
                           ("period_verified", "false"), ("outcome", "supported")]:
            bad = deepcopy(report)
            bad["cases"][0][key] = value
            self.assertFalse(schema.is_valid(bad))
