"""Adversarial probes for the reconciled pilot subject rule (read-only).

Imports the integration branch's predicates by path; writes nothing there.

    python -B scripts/probe_pilot31_rules.py <path to wiki-gate-integration/wiki-extract>
"""
import sys

root = sys.argv[1]
sys.path.insert(0, root)

from src.live_tags import chinese_membership, chinese_subject, classify, unresolved_it  # noqa: E402

CASES = [
    ("real cstc lead", "zh", "中国科学技术大学",
     "中國科學技術大學是[[中华人民共和国]]理工科排名前列的高校之一，是原“[[985工程]]”、原“[[211工程]]”重点建设大学。",
     "project_211", "positive"),
    ("suffix fushu zhongxue", "zh", "中国科学技术大学",
     "中國科學技術大學附属中学是原211工程重点建设大学。", "project_211", "ambiguous"),
    ("comma then other school", "zh", "中国科学技术大学",
     "中国科学技术大学，北京大学是原211工程重点建设大学。", "project_211", "ambiguous"),
    ("other school subject", "zh", "中国科学技术大学",
     "北京大学是原211工程重点建设大学。", "project_211", "ambiguous"),
    ("explicit denial", "zh", "中国科学技术大学",
     "中国科学技术大学并未入选211工程。", "project_211", "negative"),
    ("branch campus", "zh", "中国科学技术大学",
     "中国科学技术大学苏州校区是原211工程重点建设大学。", "project_211", "mention"),
    ("985 asked, 211 given", "zh", "中国科学技术大学",
     "中国科学技术大学是原211工程重点建设大学。", "project_985", "mention"),
    ("advantage platform", "zh", "中国科学技术大学",
     "中国科学技术大学是985工程优势学科创新平台高校。", "project_985", "mention"),
    ("en pronoun lead", "en", "University of Science and Technology of China",
     "It is part of [[Project 211]].", "project_211", "ambiguous"),
    ("en pronoun with that", "en", "Example",
     "It is said that Other College is part of Project 211.", "project_211", "ambiguous"),
    ("en denial", "en", "Example", "It was never part of Project 211.", "project_211", "negative"),
]


def main() -> int:
    failures = 0
    for name, lang, title, text, label, expected in CASES:
        got = classify(dict(language=lang, subject=title, text=text, label=label), "positive")
        ok = got == expected
        failures += not ok
        print(f"{'OK ' if ok else 'BAD'} {name:26s} expected={expected:9s} got={got}")

    text = "中国科学技术大学，北京大学是原211工程重点建设大学。"
    print("comma subject", chinese_subject("中国科学技术大学", text),
          "membership", chinese_membership("project_211", text))
    print("hant alias", chinese_subject("中国科学技术大学", "中國科學技術大學是原211工程重点建设大学。"))
    print("unaliased variant", chinese_subject("示例大学", "示例大學是原211工程重点建设大学。"))
    print("bare It unresolved", unresolved_it(
        dict(language="en", title="Example", subject="Q1", quote="It is part of Project 211.", status="ambiguous"),
        "project_211"))
    print("failures", failures)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
