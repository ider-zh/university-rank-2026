#!/usr/bin/env python3
"""Independent tom-side verification for Wikipedia commit e8c8ec9 BUPT supplement.

Read-only with respect to the Wikipedia worktree and sealed cache. It replays the
committed isolated audit, checks that the production December JSONL was not mutated,
and records why automatic candidate recall still misses the history bullet.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import sys
from pathlib import Path

QID = "Q4881210"
LABEL = "project_211"
REVISION = 94519939
OFFSET = 4934
QUOTE = "1998年，北京邮电大学成为全国首批重点建设的61所“[[211工程]]”院校之一。"
SHA256 = "71f79e84ac7186fb8eba11c2f8163b09afb6681ee7fdc31399a5f34acfa824e5"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    here = Path(__file__).resolve()
    default_wiki = here.parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wiki-root", type=Path, default=default_wiki)
    parser.add_argument("--page", type=Path, required=True,
                        help="sealed Q4881210/zh/94519939 cache JSON copied locally")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    wiki = args.wiki_root.resolve()
    # The audited module uses repository-relative paths. Chdir affects only this process.
    os.chdir(wiki)
    bupt = importlib.import_module("backend.pipelines.wiki.pilot.bupt_review")
    live_tags = importlib.import_module("backend.pipelines.wiki.live_tags")
    tags = importlib.import_module("backend.pipelines.wiki.tags")

    page = load_json(args.page)
    text = page["wikitext"]
    body_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    quote_exact = text[OFFSET:OFFSET + len(QUOTE)] == QUOTE
    bullet_prefix = text[OFFSET - 2:OFFSET] == "* "
    bullet_line_exact = text[OFFSET - 2:].splitlines()[0] == "* " + QUOTE
    audit_result = bupt.audit(page)
    expected = load_json(Path(os.environ["UNIRANK_DATA_ROOT"]) / "reports" / "bupt-211-review.json")
    committed_audit_matches = audit_result == expected

    dictionary = tags.load_dictionary(str(wiki / "fixtures/tags/label-dictionary.json"))
    labels = [x for x in dictionary["labels"] if x["id"] == LABEL]
    candidate_rows = live_tags.candidates(
        [{"language": "zh", "title": page["title"], "body": "* " + QUOTE + "\n"}], labels
    )
    subject_ok = live_tags.chinese_subject(page["title"], QUOTE)
    membership_ok = live_tags.chinese_membership(LABEL, QUOTE)
    classifier_status = live_tags.classify(
        {"text": QUOTE, "language": "zh", "subject": page["title"], "label": LABEL},
        "positive",
    )

    safety_cases = {
        "platform_not_985": {
            "text": "北京邮电大学是原“985工程”“优势学科创新平台”高校。",
            "label": "project_985",
            "expected_not": ["positive"],
        },
        "explicit_negative_211": {
            "text": "北京邮电大学未入选211工程。",
            "label": LABEL,
            "expected": "negative",
        },
        "other_school_not_positive": {
            "text": "北京邮电大学与北京大学均入选211工程。",
            "label": LABEL,
            "expected_not": ["positive"],
        },
    }
    safety_results = {}
    safety_ok = True
    for name, spec in safety_cases.items():
        status = live_tags.classify(
            {"text": spec["text"], "language": "zh", "subject": page["title"],
             "label": spec["label"]},
            "positive",
        )
        row = {"status": status}
        if "expected" in spec:
            row["passed"] = status == spec["expected"]
        else:
            row["passed"] = status not in spec["expected_not"]
        safety_results[name] = row
        safety_ok = safety_ok and row["passed"]

    production_rows = [
        json.loads(line)
        for line in (Path(os.environ["UNIRANK_DATA_ROOT"]) / "reports/pilot-31-december/tag-records.jsonl")
        .read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    production = next(r for r in production_rows if r["qid"] == QID and r["label"] == LABEL)
    production_offsets = [
        e.get("offset")
        for group in production.get("wikipedia_evidence", [])
        for e in group.get("evidence", [])
    ]
    production_unchanged = (
        production["decision"] == "supported"
        and production["evidence_state"] == "single_source"
        and OFFSET not in production_offsets
    )

    automatic_fixed = bool(candidate_rows) and subject_ok and membership_ok and classifier_status == "positive"
    result = {
        "commit": "e8c8ec9",
        "wiki_root": str(wiki),
        "sealed_page": {
            "qid": page.get("qid"),
            "page_id": page.get("page_id"),
            "language": page.get("language"),
            "title": page.get("title"),
            "revision_id": page.get("revision_id"),
            "body_sha256": body_hash,
            "record_sha256": SHA256,
            "offset": OFFSET,
            "exact_quote_at_offset": quote_exact,
            "bullet_prefix_at_offset": bullet_prefix,
            "bullet_line_exact": bullet_line_exact,
        },
        "isolated_audit": {
            "committed_json_matches_replay": committed_audit_matches,
            "origin": audit_result.get("origin"),
            "original_evidence_state": audit_result.get("original"),
            "candidate_evidence_state": audit_result["candidate"]["evidence_state"],
            "unchanged_records": audit_result.get("unchanged"),
            "production_december_mutated": not production_unchanged,
        },
        "automatic_recall": {
            "bullet_candidate_rows": len(candidate_rows),
            "date_prefixed_subject_recognized": subject_ok,
            "enumerated_selection_membership_recognized": membership_ok,
            "classifier_status_with_human_positive_verdict": classifier_status,
            "fixed": automatic_fixed,
            "first_gap": "candidates() skips lines beginning with '*'",
            "additional_gaps": [
                "chinese_subject does not bind a full name after a leading date clause",
                "chinese_membership does not match 成为首批重点建设的N所211工程院校之一",
            ],
        },
        "safety_probes": safety_results,
        "safety_ok": safety_ok,
        "manual_vs_automatic": (
            "e8c8ec9 is a manually located sealed-revision candidate audit; "
            "it does not mutate pilot-31-december and does not fix automatic recall."
        ),
    }
    if args.out:
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    if not (quote_exact and body_hash == SHA256 and committed_audit_matches
            and production_unchanged and safety_ok):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
