"""Traceable batch sealing, candidate/release isolation and rollback.

A sealed batch is validated against the UniDataPipeline base contract and the
extended profile schema. Candidates live in the isolated ``candidates/``
partition; nothing here writes a release record, ranking pointer or published
label. Baseline diffs against the prior sealed batch so already-computed pilot
schools are not recomputed.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from .fields import EXTRACTION_VERSION
from .pipeline import VERSION, now_iso, write_json
from .profile_store import ProfileStore
from .validate import read_jsonl, validate_output

ROOT = Path(__file__).resolve().parent.parent
PROFILE_SCHEMA = json.loads((ROOT / "schemas" / "profile.schema.json").read_text(encoding="utf-8"))
CHECKER = FormatChecker()


def validate_profiles(batch_dir: str | Path) -> dict[str, Any]:
    out = Path(batch_dir)
    store = ProfileStore(out)
    issues: list[str] = []
    validator = Draft202012Validator(PROFILE_SCHEMA, format_checker=CHECKER)
    for index, record in enumerate(store.load_candidates(), 1):
        for problem in validator.iter_errors(record):
            issues.append(f"candidates line {index}: {problem.message}")
    summary_dir = out / "candidates"
    if summary_dir.is_dir():
        for path in summary_dir.glob("Q*.json"):
            obj = json.loads(path.read_text(encoding="utf-8"))
            for problem in validator.iter_errors(obj):
                issues.append(f"{path.name}: {problem.message}")
    # Evidence references must resolve to base records.
    records = read_jsonl(out / "records.jsonl")
    evidence = {r["id"] for r in records if r["kind"] == "Evidence"}
    for record in store.load_candidates():
        for eid in record.get("evidence_ids", []):
            if eid not in evidence:
                issues.append(f"{record['id']}: dangling evidence {eid}")
    return {"ok": not issues, "issues": issues, "candidates": len(store.load_candidates())}


def _release_isolation_check(batch_dir: Path) -> list[str]:
    issues: list[str] = []
    release = batch_dir / "release"
    if release.is_dir():
        leaked = [p.name for p in release.rglob("*") if p.is_file()]
        if leaked:
            issues.append(f"release partition must stay empty; found {len(leaked)} file(s)")
    return issues


def seal_batch(batch_dir: str | Path, baseline_dir: str | Path | None = None) -> dict[str, Any]:
    out = Path(batch_dir)
    out.mkdir(parents=True, exist_ok=True)

    base_validation = validate_output(out)
    profile_validation = validate_profiles(out)
    isolation = _release_isolation_check(out)

    store = ProfileStore(out)
    baseline_store = ProfileStore(baseline_dir) if baseline_dir and Path(baseline_dir).is_dir() else None
    diff = store.diff_baseline(baseline_store)

    health: dict[str, Any] = {}
    health_path = out / "health.json"
    if health_path.is_file():
        health = json.loads(health_path.read_text(encoding="utf-8"))

    # Seal the status event log into the outbox, deduped by event identity.
    event_log = out / "status-events.jsonl"
    outbox = out / "status-outbox.jsonl"
    seen: set[str] = set()
    if event_log.is_file():
        lines = event_log.read_text(encoding="utf-8").splitlines()
        deduped = []
        for line in lines:
            if not line.strip():
                continue
            event = json.loads(line)
            key = (event["module"], event["kind"], event["id"])
            if key in seen:
                continue
            seen.add(key)
            deduped.append(json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        outbox.write_text("\n".join(deduped) + ("\n" if deduped else ""), encoding="utf-8")

    proof = {
        "contract_version": VERSION,
        "batch_id": None,
        "extraction_version": EXTRACTION_VERSION,
        "model": "newapi/qwen4-35b-a3b",
        "cloud_fallback": False,
        "records_sha256": _records_sha(out),
        "candidates_sha256": store.candidates_sha256(),
        "validation": {
            "base": {"ok": base_validation["ok"], "issues": base_validation["issues"]},
            "profile": {"ok": profile_validation["ok"], "issues": profile_validation["issues"]},
            "isolation": {"ok": not isolation, "issues": isolation},
        },
        "profile": store.summary_counts(),
        "baseline": ({"ref": Path(baseline_dir).name, "diff": diff} if baseline_store else None),
        "queue": health.get("queue", {"counts": {}, "backlog": 0}),
        "emitter": health.get("emitter", {}),
        "partitions": {"candidate": "candidates/", "release": "release/"},
        "release_writes": 0,
        "sealed_at": now_iso(),
    }
    manifest_path = out / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        proof["batch_id"] = manifest.get("run_id")
        proof["input_sha256"] = manifest.get("input_sha256")
    write_json(out / "proof.json", proof)
    proof["validation"]["ok"] = (base_validation["ok"] and profile_validation["ok"] and not isolation)
    return proof


def _records_sha(out: Path) -> str:
    from .pipeline import sha256_bytes

    path = out / "records.jsonl"
    return sha256_bytes(path.read_bytes()) if path.is_file() else sha256_bytes(b"")


def rollback_candidates(batch_dir: str | Path, baseline_dir: str | Path | None = None) -> dict[str, Any]:
    """Roll candidate partition back to the baseline, or clear it pre-batch."""
    out = Path(batch_dir)
    candidate_dir = out / "candidates"
    if baseline_dir and Path(baseline_dir).is_dir():
        baseline = ProfileStore(baseline_dir)
        rows = baseline.load_candidates()
        store = ProfileStore(out)
        store._persist(rows)  # noqa: SLF001  (deliberate baseline restore)
        return {"rolled_back": len(rows), "source": Path(baseline_dir).name}
    if candidate_dir.is_dir():
        shutil.rmtree(candidate_dir)
    return {"rolled_back": 0, "source": None, "cleared": True}


def validate_batch(batch_dir: str | Path) -> dict[str, Any]:
    base_validation = validate_output(batch_dir)
    profile_validation = validate_profiles(batch_dir)
    isolation = _release_isolation_check(Path(batch_dir))
    return {
        "ok": base_validation["ok"] and profile_validation["ok"] and not isolation,
        "base": base_validation,
        "profile": profile_validation,
        "isolation": {"ok": not isolation, "issues": isolation},
    }
