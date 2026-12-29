#!/usr/bin/env python3
"""Apply deterministic sanitizer repairs to already exported profiles.

This command never calls a model and never reads turn prompts.  It is intended
for review fixes that can be made by ``validate_profile`` after a profile has
already been exported from cached model turns.  Original claim/conflict/source
evidence remains untouched; repair hashes and the previous run status are
preserved for audit.

All JSON files are written as UTF-8/LF bytes.  On Windows, text-mode writes can
otherwise turn ``\\n`` into CRLF while evidence records the LF hash.  The hashes
in this script therefore describe actual on-disk bytes, and CRLF-only drift is
normalized without changing profile data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", "."))

from backend.agents.profiles.sanitize import validate_profile


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def write_json_atomic(path: Path, value: dict) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    payload = body.encode("utf-8")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(payload)
    os.replace(tmp, path)
    return sha256_file(path)


def line_endings(payload: bytes) -> dict:
    crlf = payload.count(b"\r\n")
    return {
        "crlf": crlf,
        "bare_cr": payload.count(b"\r") - crlf,
        "lf": payload.count(b"\n"),
        "policy": "lf",
    }


def qid_list(raw: str) -> list[str]:
    return [x.strip() for x in raw.split(",") if x.strip()]


def repair_one(
    *,
    backend_root: Path,
    release: str,
    qid: str,
    state_root: Path | None,
    repair_id: str,
    tests: str,
) -> dict:
    public_path = backend_root / "public" / "school-profiles" / "v1" / release / f"{qid}.json"
    evidence_path = backend_root / "evidence" / release / f"{qid}.json"
    if not public_path.is_file():
        raise FileNotFoundError(public_path)
    if not evidence_path.is_file():
        raise FileNotFoundError(evidence_path)

    old_public_bytes = public_path.read_bytes()
    old_public_sha = sha256_bytes(old_public_bytes)
    old_public_lf_bytes = old_public_bytes.replace(b"\r\n", b"\n")
    old_public_lf_sha = sha256_bytes(old_public_lf_bytes)
    old_public = json.loads(old_public_bytes.decode("utf-8-sig"))

    normalized = validate_profile(old_public, release, qid)
    new_public_text = json.dumps(normalized, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    new_public_bytes = new_public_text.encode("utf-8")
    new_public_sha = sha256_bytes(new_public_bytes)
    changed = old_public_bytes != new_public_bytes
    semantic_content_changed = old_public != normalized
    line_ending_only_changed = (
        changed and not semantic_content_changed and old_public_lf_bytes == new_public_bytes
    )

    old_evidence_bytes = evidence_path.read_bytes()
    old_evidence_sha = sha256_bytes(old_evidence_bytes)
    from backend.agents.profiles.session import check_evidence

    evidence = json.loads(old_evidence_bytes.decode("utf-8-sig"))
    check_evidence(evidence)

    result = {
        "qid": qid,
        "changed": changed,
        "semantic_content_changed": semantic_content_changed,
        "line_ending_only_changed": line_ending_only_changed,
        "public_path": str(public_path),
        "evidence_path": str(evidence_path),
        "base_public_sha256": old_public_sha,
        "base_public_lf_normalized_sha256": old_public_lf_sha,
        "repaired_public_sha256": new_public_sha,
        "base_evidence_sha256": old_evidence_sha,
        "line_endings_before": line_endings(old_public_bytes),
        "line_endings_after": line_endings(new_public_bytes),
        "model_calls": 0,
        "repair_id": repair_id,
    }

    if changed:
        tmp_public = public_path.with_name(public_path.name + ".tmp")
        tmp_public.write_bytes(new_public_bytes)
        os.replace(tmp_public, public_path)
        actual_public_sha = sha256_file(public_path)

        method = (
            "canonical UTF-8/LF byte normalization; no profile field changed"
            if line_ending_only_changed
            else "deterministic validate_profile/normalize_public_prose replay on exported JSON"
        )
        repair_record = {
            "id": repair_id,
            "repaired_at": now_iso(),
            "method": method,
            "model_calls": 0,
            "tests": tests,
            "base_public_sha256": old_public_sha,
            "base_public_lf_normalized_sha256": old_public_lf_sha,
            "public_sha256": actual_public_sha,
            "line_endings_before": line_endings(old_public_bytes),
            "line_endings_after": line_endings(new_public_bytes),
            "note": "Claims, source quotes, conflicts, sessions and turn metadata are unchanged.",
        }
        repairs = evidence.setdefault("deterministic_repairs", [])
        if not isinstance(repairs, list):
            repairs = []
            evidence["deterministic_repairs"] = repairs
        repairs.append(repair_record)
        evidence["public_sha256"] = actual_public_sha
        new_evidence_sha = write_json_atomic(evidence_path, evidence)
        result["repaired_public_sha256"] = actual_public_sha
        result["repaired_evidence_sha256"] = new_evidence_sha

    if state_root is not None:
        status_path = state_root / "schools" / qid / "status.json"
        previous_status = None
        if status_path.is_file():
            previous_status = json.loads(status_path.read_text(encoding="utf-8"))
        keys = [
            item.get("key")
            for item in normalized.get("locales", {}).get("zh", {}).get("infobox", [])
            if isinstance(item, dict) and item.get("key")
        ]
        repair_ids = [
            item.get("id") for item in evidence.get("deterministic_repairs", []) if isinstance(item, dict)
        ]
        applied_repair_id = (
            repair_id if repair_id in repair_ids else (repair_ids[-1] if repair_ids else None)
        )
        status = {
            "qid": qid,
            "status": "exported",
            "repaired_without_model": changed or applied_repair_id is not None,
            "repair_id": applied_repair_id,
            "source_hash": (previous_status or {}).get("source_hash"),
            "public": str(public_path),
            "evidence": str(evidence_path),
            "keys": keys,
            "public_sha256": new_public_sha,
            "updated_at": now_iso(),
            "previous_status": previous_status,
        }
        status_sha = write_json_atomic(status_path, status)
        result["status_path"] = str(status_path)
        result["status_sha256"] = status_sha

    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-root", default=str(ROOT))
    parser.add_argument("--release", required=True)
    parser.add_argument("--qids", required=True, help="comma-separated QIDs")
    parser.add_argument("--state-root", help="optional pipeline state root; status.json is repaired")
    parser.add_argument("--repair-id", default="review5-prose-20261221")
    parser.add_argument("--tests", default="")
    parser.add_argument("--report", help="write JSON report to this path")
    args = parser.parse_args(argv)

    backend_root = Path(args.backend_root).resolve()
    state_root = Path(args.state_root).expanduser().resolve() if args.state_root else None
    results = []
    for qid in qid_list(args.qids):
        try:
            results.append(
                repair_one(
                    backend_root=backend_root,
                    release=args.release,
                    qid=qid,
                    state_root=state_root,
                    repair_id=args.repair_id,
                    tests=args.tests,
                )
            )
        except Exception as exc:
            results.append({"qid": qid, "changed": False, "error": f"{type(exc).__name__}: {exc}"})

    report = {
        "release": args.release,
        "repair_id": args.repair_id,
        "generated_at": now_iso(),
        "model_calls": 0,
        "counts": {
            "repaired": sum(1 for x in results if x.get("changed")),
            "unchanged": sum(1 for x in results if not x.get("changed") and "error" not in x),
            "failed": sum(1 for x in results if "error" in x),
        },
        "schools": results,
    }
    payload = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_bytes(payload)
    sys.stdout.buffer.write(payload)
    return 1 if report["counts"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
