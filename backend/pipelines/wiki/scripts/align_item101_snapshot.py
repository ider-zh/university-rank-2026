#!/usr/bin/env python3
"""Align sealed item101 pilot records with a newer read-only Wikidata projection.

This script never changes tag decisions. It compares claim IDs, ranks, qualifier
counts and revisions between an existing pilot JSONL report and query results
exported from a completed local snapshot.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

LABEL_TARGETS = {
    "ivy_league": ("P463", "Q49113"),
    "project_985": ("P1416", "Q2502602"),
    "project_211": ("P1416", "Q1970502"),
}


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old-records", required=True, type=Path)
    ap.add_argument("--claims", required=True, type=Path)
    ap.add_argument("--revisions", required=True, type=Path)
    ap.add_argument("--metadata", required=True, type=Path)
    ap.add_argument("--out-json", required=True, type=Path)
    ap.add_argument("--out-md", required=True, type=Path)
    args = ap.parse_args()

    old_rows = load_jsonl(args.old_records)
    new_claims = load_json(args.claims)
    revisions = {r["qid"]: r for r in load_json(args.revisions)}
    metadata = load_json(args.metadata)

    claim_index = {}
    for c in new_claims:
        claim_index.setdefault((c["qid"], c["property"], c["target"]), []).append(c)

    rows = []
    counts = Counter()
    decision_counts = Counter()

    for r in old_rows:
        qid, label = r["qid"], r["label"]
        expected_property, expected_target = LABEL_TARGETS[label]
        old_evidence = (r.get("wikidata_evidence") or [{}])[0]
        prop = old_evidence.get("property") or expected_property
        target = old_evidence.get("object") or expected_target
        old_claims = old_evidence.get("claims") or []
        old_ids = [c.get("claim_id") for c in old_claims]
        new = claim_index.get((qid, prop, target), [])
        new_ids = [c["statement_id"] for c in new]
        old_asserted = bool(old_evidence.get("asserted"))
        new_asserted = bool(new)

        if old_asserted and new_asserted:
            if set(old_ids) == set(new_ids):
                alignment = "claim_id_stable"
            else:
                alignment = "claim_id_drift"
        elif not old_asserted and new_asserted:
            alignment = "newly_asserted"
        elif old_asserted and not new_asserted:
            alignment = "claim_disappeared"
        else:
            alignment = "still_absent"

        qualifier_counts = sorted({int(c.get("qualifier_count", -1)) for c in new})
        ranks = sorted({c.get("rank") for c in new})
        if new_asserted and (qualifier_counts != [0] or ranks != ["normal"]):
            alignment += "_needs_detail_review"

        old_source_rev = old_evidence.get("lastrevid")
        new_source_rev = revisions.get(qid, {}).get("lastrevid")
        old_target_rev = old_evidence.get("target_lastrevid")
        new_target_rev = revisions.get(target, {}).get("lastrevid")

        row = {
            "qid": qid,
            "label": label,
            "decision": r.get("decision"),
            "evidence_state": r.get("evidence_state"),
            "expected_property": prop,
            "expected_target": target,
            "old_snapshot_version": old_evidence.get("snapshot_version"),
            "old_asserted": old_asserted,
            "new_asserted": new_asserted,
            "alignment": alignment,
            "old_claim_ids": old_ids,
            "new_claim_ids": new_ids,
            "qualifier_counts": qualifier_counts,
            "ranks": ranks,
            "old_source_lastrevid": old_source_rev,
            "new_source_lastrevid": int(new_source_rev) if new_source_rev is not None else None,
            "source_revision_changed": str(old_source_rev) != str(new_source_rev),
            "old_target_lastrevid": old_target_rev,
            "new_target_lastrevid": int(new_target_rev) if new_target_rev is not None else None,
            "target_revision_changed": str(old_target_rev) != str(new_target_rev),
            "new_modified": revisions.get(qid, {}).get("modified"),
        }
        rows.append(row)
        counts[alignment] += 1
        decision_counts[f"{r.get('decision')}/{r.get('evidence_state')}"] += 1

    qids = sorted({r["qid"] for r in old_rows})
    report = {
        "schema": "item101-snapshot-alignment-v1",
        "generated_without_model_calls": True,
        "decisions_mutated": False,
        "scope": {
            "pilot_records": len(old_rows),
            "qids": len(qids),
            "properties": ["P463", "P1416"],
            "targets": ["Q49113", "Q2502602", "Q1970502"],
        },
        "new_snapshot": metadata,
        "counts": dict(counts),
        "decision_counts": dict(decision_counts),
        "revision_entities": revisions,
        "rows": rows,
        "limitations": [
            "statements parquet exposes qualifier_property_count only; count=0 is equivalent to an empty qualifier map for these claims, but non-empty qualifiers would require raw_json parsing.",
            "publication_allowed remains false; 20261207 is internal verification evidence, not publication approval.",
            "period qualifiers/start-end dates are not inferred from entity descriptions; period_verified remains unchanged.",
            "Wikipedia quote, offset and revision verification is independent and is not rerun by this alignment.",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = []
    md.append("# Item101 20261207 Wikidata 快照对齐\n")
    md.append("本报告只做只读 claim/revision 对账，不改变 pilot31 的 decision、evidence_state、Wikipedia 证据或 period_verified。\n")
    snap = metadata.get("status", {})
    audit = metadata.get("completion_audit", {})
    md.append("## 快照状态\n")
    md.append(f"- snapshot_id: `{snap.get('snapshot_id', '20261207')}`")
    md.append(f"- scan_complete: `{snap.get('scan_complete')}`；completion audit: `{audit.get('status')}`")
    md.append(f"- publication_allowed: `{snap.get('publication_allowed')}`（仅内部核验）")
    md.append(f"- source_sha256: `{audit.get('source_sha256')}`")
    md.append(f"- entities/statements: {audit.get('counts', {}).get('entities'):,} / {audit.get('counts', {}).get('statements'):,}\n")
    md.append("## 对账汇总\n")
    for k, v in sorted(counts.items()):
        md.append(f"- {k}: {v}")
    md.append("\n判定分布（保持旧记录）：\n")
    for k, v in sorted(decision_counts.items()):
        md.append(f"- {k}: {v}")

    md.append("\n## Claim 明细\n")
    md.append("| QID | 标签 | 旧快照 | 对齐 | claim ID | source rev | target rev |")
    md.append("|---|---|---|---|---|---|---|")
    for r in rows:
        if r["old_asserted"] or r["new_asserted"] or r["alignment"] != "still_absent":
            old_ids = "<br>".join(x or "" for x in r["old_claim_ids"]) or "-"
            new_ids = "<br>".join(x or "" for x in r["new_claim_ids"]) or "-"
            ids = f"旧: {old_ids}<br>新: {new_ids}"
            src = f"{r['old_source_lastrevid']} → {r['new_source_lastrevid']}"
            tgt = f"{r['old_target_lastrevid']} → {r['new_target_lastrevid']}"
            md.append(f"| {r['qid']} | {r['label']} | {r['old_snapshot_version']} | {r['alignment']} | {ids} | {src} | {tgt} |")

    changed_revs = [q for q, v in revisions.items() if q not in {"Q49113", "Q2502602", "Q1970502"}]
    md.append("\n## 限制\n")
    for x in report["limitations"]:
        md.append(f"- {x}")
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")

    print(json.dumps({"out_json": str(args.out_json), "out_md": str(args.out_md), "counts": dict(counts)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
