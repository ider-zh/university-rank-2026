"""Independent tag increment for item 101 (--tags).

This module runs the historical rule set. See live_tags for the independently
verified snapshot and pinned, model-selected Wikipedia evidence.

Rules: direct evidence -> single_source; two agreeing channels -> dual_source;
absence -> unknown (never a negative inference); conflict/subject ambiguity ->
review. 985 and 211 are judged independently. Mention-only, negation, branch
campus and comparison sentences never produce membership.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

VERSION = "1.0.0-draft.3-item101"
SNAPSHOT = "20261207-incomplete"

NEG_RE = re.compile(
    r"is\s+not\s+(?:a\s+)?member|not\s+in\s+the\s+ivy|"
    r"并未入选|没有入选|未入选|不是.{0,8}(?:工程|高校)|不属于", re.IGNORECASE,
)
COMPARISON_RE = re.compile(r"unlike|compared?\s+(?:to|with)|与.{0,12}相比|不同于", re.IGNORECASE)
BRANCH_RE = re.compile(r"campus|分校|校区|medical school|医学院", re.IGNORECASE)
SUBJECT_RE = re.compile(r"该校|本校|学校|university|college|institute|university's", re.IGNORECASE)
POS_RE = {
    "ivy_league": re.compile(
        r"member of the ivy league|ivy league member|is an? ivy league|是常春藤", re.IGNORECASE),
    "project_985": re.compile(r"入选\s*985\s*工程|是\s*985\s*工程高校|985\s*工程高校", re.IGNORECASE),
    "project_211": re.compile(r"入选\s*211\s*工程|是\s*211\s*工程高校|211\s*工程高校", re.IGNORECASE),
}


def load_dictionary(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_examples(path: str | Path) -> list[dict]:
    return [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _label_spec(dictionary: dict, label: str) -> dict:
    for spec in dictionary["labels"]:
        if spec["id"] == label:
            return spec
    raise ValueError(f"unknown label {label!r}")


def _wikidata_channel(example: dict, spec: dict) -> dict:
    wd = example.get("wikidata") or {}
    rank = wd.get("rank")
    asserted = rank in {"normal", "preferred"} and wd.get("property") == spec["wikidata"]["property"] \
        and wd.get("object") == spec["wikidata"]["object"]
    return {
        "asserted": bool(asserted),
        "claim_id": (wd.get("note") or "")[:160] if asserted else None,
        "snapshot_version": SNAPSHOT,
        "snapshot_verified": False,
        "source": wd.get("source") or "unspecified",
    }


def _wikipedia_channel(example: dict, label: str) -> dict:
    wiki = example.get("wikipedia") or {}
    quote = wiki.get("quote")
    if not quote:
        return {"status": "unknown", "quote": None, "language": wiki.get("language"),
                "revision_id": wiki.get("revision_id"), "reason": "no extracted quote"}
    positive = bool(POS_RE[label].search(quote)) and bool(SUBJECT_RE.search(quote))
    negative = bool(NEG_RE.search(quote))
    comparison = bool(COMPARISON_RE.search(quote))
    branch = bool(BRANCH_RE.search(quote))
    if comparison or branch:
        status = "mention"
    elif negative:
        status = "negative"
    elif positive:
        status = "positive"
    else:
        status = "unknown"
    return {
        "status": status,
        "quote": quote,
        "subject": quote.split(".")[0][:200],
        "language": wiki.get("language"),
        "revision_id": wiki.get("revision_id"),
        "extraction_status": wiki.get("extraction_status"),
    }


def judge(example: dict, dictionary: dict) -> dict:
    label = example["label"]
    spec = _label_spec(dictionary, label)
    wd = _wikidata_channel(example, spec)
    wiki = _wikipedia_channel(example, label)

    return decide(example, spec, wd, wiki)


def decide(example, spec, wd, wiki):
    label = example["label"]
    if wiki["status"] in {"ambiguous", "conflict"}:
        outcome, status = "conflict", "review"
    elif wd["asserted"] and wiki["status"] == "positive":
        outcome, status = "supported", "dual_source"
    elif wd["asserted"] and wiki["status"] in {"unknown", "pending", "mention"}:
        outcome, status = "supported", "single_source"
    elif (not wd["asserted"]) and wiki["status"] == "positive":
        outcome, status = "supported", "single_source"
    elif wd["asserted"] and wiki["status"] in {"negative", "ambiguous"}:
        outcome, status = "conflict", "review"
    else:
        outcome, status = "unknown", "unknown"

    return {
        "case_id": example["case_id"],
        "qid": example["qid"],
        "label": label,
        "stable_id": spec["stableId"],
        "relation_type": spec["relationType"],
        "period_from": spec["wikidata"]["validity"]["start"],
        "period_to": spec["wikidata"]["validity"]["end"],
        "period_verified": spec["wikidata"]["validity"]["verified"],
        "expected": example.get("expected"),
        "decision": outcome,
        "evidence_state": status,
        "fixture": bool(example.get("fixture")),
        "evidence_origin": example.get("evidence_origin"),
        "scenario": example.get("scenario"),
        "wikidata": wd,
        "wikipedia": wiki,
    }


def aggregate(results: list[dict]) -> list[dict]:
    grouped: dict[tuple, dict] = defaultdict(
        lambda: {"wikidata": [], "wikipedia": [], "fixture": False, "origins": set()}
    )
    for result in results:
        key = (result["qid"], result["label"], result["period_from"], result["period_to"])
        group = grouped[key]
        if group["wikidata"] and result["fixture"] != group["fixture"]:
            raise ValueError("fixture and real evidence cannot be merged")
        for channel in ("wikidata", "wikipedia"):
            if result[channel] not in group[channel]:
                group[channel].append(result[channel])
        group["fixture"] = group["fixture"] or result["fixture"]
        group["origins"].add(result["evidence_origin"])
        group["stable_id"] = result["stable_id"]
        group["relation_type"] = result["relation_type"]
        states = {x["status"] for x in group["wikipedia"]}
        asserted = any(x["asserted"] for x in group["wikidata"])
        if (states & {"ambiguous", "conflict"}) or ("negative" in states and (asserted or "positive" in states)):
            group["status"], group["decision"] = "review", "conflict"
        elif asserted or "positive" in states:
            group["status"] = "dual_source" if asserted and "positive" in states else "single_source"
            group["decision"] = "supported"
        else:
            group["status"], group["decision"] = "unknown", "unknown"
    records = []
    for (qid, label, start, end), group in sorted(grouped.items()):
        records.append({
            "qid": qid,
            "label": label,
            "stable_id": group["stable_id"], "relation_type": group["relation_type"],
            "period": {"start": start, "end": end, "verified": False},
            "decision": group["decision"],
            "evidence_state": group["status"],
            "fixture": group["fixture"],
            "evidence_origins": sorted(group["origins"]),
            "wikidata_evidence": group["wikidata"],
            "wikipedia_evidence": group["wikipedia"],
            "record_id": "tag." + qid + "." + label + "." + str(start),
        })
    return records


def evaluate(dictionary_path: str | Path, examples_path: str | Path, out_dir: str | Path) -> dict:
    dictionary = load_dictionary(dictionary_path)
    examples = load_examples(examples_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    results = [judge(example, dictionary) for example in examples]
    return save_report(dictionary, results, out)


def save_report(dictionary, results, out, snapshot=None):
    out.mkdir(parents=True, exist_ok=True)
    records = aggregate(results)
    real = [r for r in results if not r["fixture"]]
    fixture = [r for r in results if r["fixture"]]

    def stats(items: list[dict]) -> dict:
        return {
            "count": len(items),
            "decisions": dict(Counter(r["decision"] for r in items)),
            "evidence_states": dict(Counter(r["evidence_state"] for r in items)),
            "origins": dict(Counter(r["evidence_origin"] for r in items)),
        }

    report = {
        "contract_version": VERSION,
        "dictionary_schema": dictionary["schemaVersion"],
        "snapshot_version": SNAPSHOT,
        "snapshot_gap": "20261207 scan incomplete; claim ids from live verification, not snapshot-bound",
        "total": len(results),
        "real": stats(real),
        "fixture": stats(fixture),
        "cases": results,
        "coverage_gaps": [
            "Historical examples only. Use --live-run for verified Wikipedia evidence",
            "MIT absence is not exhaustive proof; outcome stays unknown",
            "Tsinghua Q16955 blocked_429 in the supplied set",
            "211-only real sample absent; synthetic cases are marked fixture",
            "validity periods are verified:false (no P580/P582 qualifiers)",
        ],
    }
    if snapshot:
        report.update(snapshot_version=snapshot["snapshot_id"],
                      snapshot_gap="only the audited structured projection for these subjects",
                      coverage_gaps=["Unqualified claims do not verify membership dates",
                                     "Missing direct evidence means unknown"])
    from .validate import ROOT, Draft202012Validator
    report["vocabulary"] = json.loads((ROOT / "schemas/tag-vocabulary.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "schemas/tag-output.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(report)
    (out / "tag-records.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records),
        encoding="utf-8",
    )
    (out / "tag-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out / "tag-query.json").write_text(
        json.dumps({r["record_id"]: r for r in records}, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report


def query(out_dir: str | Path, qid: str | None = None, label: str | None = None) -> list[dict]:
    path = Path(out_dir) / "tag-records.jsonl"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [
        r for r in records
        if (qid is None or r["qid"] == qid) and (label is None or r["label"] == label)
    ]
