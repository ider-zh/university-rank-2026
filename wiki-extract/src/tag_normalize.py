"""Interface compatibility normalizer for external tag records (item 101).

The 227 integration branch (`jack/wiki-gate-integration`, draft.4) writes tag
records with a different vocabulary than this branch:

  * axis fields:  `outcome` / `evidence_status`  (integration, deprecated here)
                  vs `decision` / `evidence_state`  (canonical here)
  * period form:  `period` object {start, end, verified}  (record level)
                  vs flat `period_from` / `period_to` / `period_verified`
  * stats keys:   `outcomes` / `statuses`  vs `decisions` / `evidence_states`

This module reads records in either vocabulary and normalizes them to the
canonical axes (`decision` / `evidence_state`) and flat period fields. It also
builds this branch's five live case records from the upstream 227 proof.json
and tag-records.jsonl so the real cases are recorded in the canonical schema
without mutating the integration branch.

The two vocabularies are described machine-readably in
``src/tags.py`` ``VOCABULARY`` (mirrored in ``schemas/tag-output.schema.json``).
"""

from __future__ import annotations

import json
from pathlib import Path

from .tags import VOCABULARY

STATS_RENAME = VOCABULARY["integration_vocabulary"]["stats_rename"]

# The five audited live cases, in report order (case_id, qid, label id).
LIVE_CASES = [
    ("POS-IVY-HARVARD-01", "Q13371", "ivy_league"),
    ("POS-985-PKU-01", "Q16952", "project_985"),
    ("POS-211-PKU-02", "Q16952", "project_211"),
    ("NEG-IVY-MIT-01", "Q49108", "ivy_league"),
    ("UNK-IVY-TSINGHUA-01", "Q16955", "ivy_league"),
]

SCHOOL_NAMES = {
    "Q13371": "Harvard University / 哈佛大学",
    "Q16952": "Peking University / 北京大学",
    "Q49108": "Massachusetts Institute of Technology / 麻省理工学院",
    "Q16955": "Tsinghua University / 清华大学",
}

# opencode_events groups model calls by article subject (title), not QID.
OPENCODE_SUBJECT = {
    "Q13371": "Harvard University",
    "Q16952": "Peking University",
    "Q49108": "Massachusetts Institute of Technology",
    "Q16955": "Tsinghua University",
}


CANONICAL_AXES = ("decision", "evidence_state")
CANONICAL_PERIOD = ("period_from", "period_to", "period_verified")


def normalize_record(record: dict) -> dict:
    """Losslessly normalize one external tag record to the canonical axes.

    Every input field is preserved for audit; the canonical ``decision`` /
    ``evidence_state`` / ``period_from`` / ``period_to`` / ``period_verified``
    fields are added. A legacy-only record (``outcome``/``evidence_status`` and
    a ``period`` object) is mapped to the canonical fields without dropping any
    original field. When both vocabularies are present and disagree, the
    canonical value is kept deterministically and the disagreement is reported
    by :func:`normalize_conflicts` (never silently overwritten, no conclusion
    is changed). A missing or empty period yields null ``period_from`` /
    ``period_to`` and ``period_verified=false`` — no period is fabricated.
    """
    out = dict(record)

    out["decision"] = record["decision"] if "decision" in record else record.get("outcome")
    out["evidence_state"] = (
        record["evidence_state"] if "evidence_state" in record else record.get("evidence_status")
    )

    period = record.get("period")
    if isinstance(period, dict):
        out["period_from"] = period.get("start")
        out["period_to"] = period.get("end")
        out["period_verified"] = bool(period.get("verified", False))
    else:
        out["period_from"] = record.get("period_from")
        out["period_to"] = record.get("period_to")
        out["period_verified"] = bool(record.get("period_verified", False))
    return out


def normalize_conflicts(record: dict) -> list[dict]:
    """Report explicit disagreements when both vocabularies are present.

    Returns a list of conflict dicts (empty when the two vocabularies agree or
    only one is present). A conflict is informational: the consumer routes it
    to review or a conflict list; nothing here overwrites one side silently.
    """
    conflicts: list[dict] = []
    if "decision" in record and "outcome" in record and record["decision"] != record["outcome"]:
        conflicts.append({
            "field": "decision",
            "canonical": record["decision"],
            "legacy": record["outcome"],
        })
    if ("evidence_state" in record and "evidence_status" in record
            and record["evidence_state"] != record["evidence_status"]):
        conflicts.append({
            "field": "evidence_state",
            "canonical": record["evidence_state"],
            "legacy": record["evidence_status"],
        })
    period = record.get("period")
    if isinstance(period, dict) and any(k in record for k in CANONICAL_PERIOD):
        flat = (
            record.get("period_from"),
            record.get("period_to"),
            bool(record.get("period_verified", False)),
        )
        obj = (period.get("start"), period.get("end"), bool(period.get("verified", False)))
        if flat != obj:
            conflicts.append({
                "field": "period",
                "canonical": {"period_from": flat[0], "period_to": flat[1], "period_verified": flat[2]},
                "legacy": period,
            })
    return conflicts


def normalize_records(records: list[dict]) -> list[dict]:
    return [normalize_record(r) for r in records]


def to_legacy(record: dict) -> dict:
    """Reconstruct the legacy (integration) view from a normalized record.

    Drops the canonical axis and flat period fields and rebuilds
    ``outcome`` / ``evidence_status`` / ``period`` from them, so that
    ``to_legacy(normalize_record(legacy)) == legacy`` (round-trip equivalence).
    """
    out = {k: v for k, v in record.items()
           if k not in CANONICAL_AXES and k not in CANONICAL_PERIOD}
    out["outcome"] = record.get("decision")
    out["evidence_status"] = record.get("evidence_state")
    out["period"] = {
        "start": record.get("period_from"),
        "end": record.get("period_to"),
        "verified": bool(record.get("period_verified", False)),
    }
    return out


def roundtrip_equivalent(record: dict) -> bool:
    """True when old -> new -> old reproduces the legacy record exactly."""
    return to_legacy(normalize_record(record)) == record


def normalize_report(report: dict) -> dict:
    """Normalize a tag report: rename stats keys and case axis fields."""
    out = dict(report)
    for section in ("real", "fixture"):
        stats = out.get(section)
        if isinstance(stats, dict):
            for old, new in STATS_RENAME.items():
                if old in stats:
                    stats[new] = stats.pop(old)
    cases = out.get("cases")
    if isinstance(cases, list):
        out["cases"] = [normalize_record(c) for c in cases]
    return out


def _record_key(record: dict) -> tuple:
    return (record.get("qid"), record.get("label"))


def compare_records(path_a: str | Path, path_b: str | Path) -> dict:
    """Normalize two tag record files and diff them record-by-record.

    Records are matched by ``(qid, label)``. The report lists matched count,
    field-level differences on the canonical axes/period, explicit intra-record
    conflicts (both vocabularies disagreeing on one record), and records
    present in only one file. No conclusion is changed by the comparison.
    """
    raw_a = load_jsonl(path_a)
    raw_b = load_jsonl(path_b)
    a = {_record_key(r): normalize_record(r) for r in raw_a}
    b = {_record_key(r): normalize_record(r) for r in raw_b}
    keys = sorted(set(a) | set(b), key=lambda k: (k[0] or "", k[1] or ""))

    differences: list[dict] = []
    conflicts: list[dict] = []
    for key in keys:
        ra, rb = a.get(key), b.get(key)
        for source, rec in ((str(path_a), ra), (str(path_b), rb)):
            if rec is None:
                continue
            for conflict in normalize_conflicts(rec):
                conflicts.append({
                    "source": source, "qid": key[0], "label": key[1], **conflict,
                })
        if ra is not None and rb is not None:
            for field in ("decision", "evidence_state", "period_from", "period_to", "period_verified"):
                if ra.get(field) != rb.get(field):
                    differences.append({
                        "qid": key[0], "label": key[1], "field": field,
                        "a": ra.get(field), "b": rb.get(field),
                    })

    def _side(keys_side):
        return [{"qid": k[0], "label": k[1]} for k in keys_side]

    return {
        "a": str(path_a),
        "b": str(path_b),
        "a_count": len(raw_a),
        "b_count": len(raw_b),
        "matched": sum(1 for k in keys if k in a and k in b),
        "differences": differences,
        "conflicts": conflicts,
        "only_in_a": _side([k for k in keys if k in a and k not in b]),
        "only_in_b": _side([k for k in keys if k in b and k not in a]),
    }


def load_jsonl(path: str | Path) -> list[dict]:
    p = Path(path)
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def _quote_source_path(proof: dict, qid: str) -> str:
    """Label-model quote acquisition path for one school.

    The 227 CLI drops ``text`` events on some model calls; the original quote
    is then recovered from the same-session local export. We record which path
    produced the quote from ``opencode_events.tags`` (the label calls).
    """
    subject = OPENCODE_SUBJECT.get(qid, qid)
    events = proof.get("opencode_events", {}).get("tags", {}).get(subject, [])
    return "cli_text_event" if "text" in events else "local_export_path"


def build_live_cases(proof: dict, tag_records: list[dict]) -> list[dict]:
    """Build the five audited live cases from upstream proof.json + tag-records.

    Decision/evidence_state and relation metadata come from the normalized
    integration tag-records; quotes and Wikidata claims come from proof.json
    ``item103``; page metadata (revision timestamp, retrieved_at, body hash)
    come from proof.json ``pages``. Nothing here mutates the integration branch.
    """
    pages = {(p["qid"], p["language"]): p for p in proof.get("pages", [])}
    item103 = proof.get("item103", {})
    by_key = {(r["qid"], r["label"]): normalize_record(r) for r in tag_records}

    cases = []
    for case_id, qid, label in LIVE_CASES:
        item = item103[case_id]
        record = by_key[(qid, label)]
        wd = item["wikidata"]
        claims = wd.get("claims", [])
        first_claim = claims[0] if claims else {}

        quotes = []
        for q in item.get("quotes", []):
            page = pages.get((qid, q["language"]), {})
            quotes.append({
                "language": q["language"],
                "title": page.get("title"),
                "page_id": page.get("page_id"),
                "revision_id": q.get("revision_id") or page.get("revision_id"),
                "revision_timestamp": page.get("revision_timestamp"),
                "retrieved_at": page.get("retrieved_at"),
                "body_sha256": page.get("body_sha256"),
                "quote": q.get("quote"),
                "offset": q.get("offset"),
                "uri": q.get("uri"),
                "status": q.get("status"),
            })

        wiki_evidence = record.get("wikipedia_evidence", [])
        wiki_status = wiki_evidence[0].get("status") if wiki_evidence else item.get("status")

        cases.append({
            "case_id": case_id,
            "qid": qid,
            "school": SCHOOL_NAMES.get(qid, qid),
            "label": label,
            "stable_id": record.get("stable_id", item.get("label")),
            "relation_type": record.get("relation_type"),
            "decision": record["decision"],
            "evidence_state": record["evidence_state"],
            "period_from": record.get("period_from"),
            "period_to": record.get("period_to"),
            "period_verified": bool(record.get("period_verified", False)),
            "period_note": "no P580/P582 qualifiers on the claim; validity dates are label reference, not snapshot-bound",
            "conclusion_note": (
                "dual_source only means the two channels agree on the relation, "
                "not that the 20261026 snapshot and the Wikipedia revision "
                "describe the same-date state; unknown means not established, "
                "never a proven negative"
            ),
            "wikidata": {
                "asserted": wd.get("asserted"),
                "property": wd.get("property"),
                "object": wd.get("object"),
                "claim_id": first_claim.get("claim_id"),
                "qualifiers": first_claim.get("qualifiers", {}),
                "rank": first_claim.get("rank"),
                "checked_statements": wd.get("checked_statements"),
                "lastrevid": wd.get("lastrevid"),
                "target_lastrevid": wd.get("target_lastrevid"),
                "snapshot_version": wd.get("snapshot_version"),
                "snapshot_verified": wd.get("snapshot_verified"),
                "publication_allowed": False,
                "publication_note": "20261026 snapshot is internal verification only (publication_allowed=false)",
            },
            "wikipedia": {
                "subject": qid,
                "status": wiki_status,
                "checked_revisions": item.get("revisions", {}),
                "quote_source_path": _quote_source_path(proof, qid),
                "quote_source_note": (
                    "cli_text_event = label model call captured a text event; "
                    "local_export_path = CLI dropped the text event and the quote "
                    "was recovered from the same-session local export"
                ),
                "quotes": quotes,
            },
            "data_source": "227 integration commit 018269352cbc9ce4c0ff6521094d061fcc4ef8cd (read-only)",
        })
    return cases


def write_live_cases(proof_path: str | Path, tag_records_path: str | Path, out_path: str | Path) -> list[dict]:
    proof = json.loads(Path(proof_path).read_text(encoding="utf-8"))
    tag_records = load_jsonl(tag_records_path)
    cases = build_live_cases(proof, tag_records)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "".join(json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n" for c in cases),
        encoding="utf-8",
    )
    return cases
