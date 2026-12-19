"""Validate a versioned gaokao-cn dataset; optionally prove idempotent re-import."""
import hashlib
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/gaokao-cn"
SCORE_STATUS = {"numeric", "suppressed", "blank", "zero", "not-applicable", "conflict"}
RANK_STATUS = {"numeric", "suppressed", "blank", "zero", "not-applicable", "conflict"}
QID_STATUS = {"not-applicable", "exact-name", "alias", "unresolved"}
LINE_TYPES = {"投档线", "录取线", "省控线", "特殊招生"}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def load(version):
    vdir = DATA / "versions" / version
    records = [json.loads(x) for x in (vdir / "admission_lines.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    manifest = json.loads((vdir / "manifest.json").read_text(encoding="utf-8"))
    return vdir, records, manifest


def check(version, records, manifest, vdir, allowed_provinces):
    errors, warnings = [], []
    keys = [r.get("dedup_key") for r in records]
    if len(keys) != len(set(keys)):
        errors.append("duplicate dedup_key present")
    for i, r in enumerate(records):
        ss, rs, qs, lt = r.get("score_status"), r.get("rank_status"), r.get("qid_status"), r.get("line_type")
        if ss not in SCORE_STATUS:
            errors.append(f"row {i}: bad score_status {ss}")
        if rs not in RANK_STATUS:
            errors.append(f"row {i}: bad rank_status {rs}")
        if qs not in QID_STATUS:
            errors.append(f"row {i}: bad qid_status {qs}")
        if lt not in LINE_TYPES:
            errors.append(f"row {i}: bad line_type {lt}")
        if ss == "numeric" and not isinstance(r.get("score_min"), int):
            errors.append(f"row {i}: numeric without score_min")
        if ss != "numeric" and r.get("score_min") is not None:
            errors.append(f"row {i}: non-numeric score with score_min={r.get('score_min')}")
        if ss in {"suppressed", "not-applicable"} and not r.get("score_display"):
            errors.append(f"row {i}: {ss} without score_display")
        if ss == "blank" and (r.get("score_display") or r.get("score_min") is not None):
            errors.append(f"row {i}: blank score carries a value")
        if rs == "numeric" and not isinstance(r.get("rank_min"), int):
            errors.append(f"row {i}: numeric rank without rank_min")
        if rs != "numeric" and r.get("rank_min") is not None:
            errors.append(f"row {i}: non-numeric rank with rank_min")
        if qs == "not-applicable" and r.get("qid") is not None:
            errors.append(f"row {i}: not-applicable qid has value")
        if qs != "not-applicable" and r.get("qid") is None and r.get("qid_status") != "unresolved":
            errors.append(f"row {i}: missing qid without unresolved status")
        if r.get("statistics_year") != 2026 or r.get("release_year") != 2026:
            errors.append(f"row {i}: unexpected year fields")
        if not r.get("source_url") or not r.get("source_sha256"):
            errors.append(f"row {i}: missing provenance")
        if r.get("line_type") in {"省控线", "特殊招生"} and r.get("school_name_raw") is not None:
            errors.append(f"row {i}: province line attached to a school")
        if r.get("province") not in allowed_provinces:
            errors.append(f"row {i}: province outside declared version scope")
    if manifest.get("record_count") != len(records):
        errors.append("manifest record_count mismatch")
    for f in manifest.get("files", []):
        p = vdir / f["path"]
        if not p.exists() or sha(p) != f["sha256"]:
            errors.append(f"manifest file hash mismatch: {f['path']}")
    raw_dir = DATA / "raw" / version
    for s in manifest.get("sources", []):
        p = ROOT / s["local_path"] if s.get("local_path") else None
        if not p or not p.exists() or sha(p) != s["sha256"]:
            errors.append(f"source file hash mismatch: {s.get('source_id')}")
    if any(r.get("conflict") for r in records):
        warnings.append("conflicting duplicate groups present; see quality.json")
    if any(r["score_status"] == "suppressed" for r in records):
        warnings.append("suppressed scores present (expected for Shanghai 580+ groups)")
    return {"errors": errors, "warnings": warnings}


def main():
    version = sys.argv[1] if len(sys.argv) > 1 else "v1-2026-batch1"
    rerun = "--rerun-import" in sys.argv
    vdir, records, manifest = load(version)
    spec = json.loads((DATA / "sources" / f"{version}.json").read_text(encoding="utf-8"))
    allowed = {s["province"] for s in spec["sources"]}
    before = {p.name: sha(p) for p in sorted(vdir.glob("*"))}
    report = {
        "version": version, "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "record_count": len(records), **check(version, records, manifest, vdir, allowed),
        "distribution": {
            "by_province": dict(Counter(r["province"] for r in records)),
            "by_line_type": dict(Counter(r["line_type"] for r in records)),
            "by_score_status": dict(Counter(r["score_status"] for r in records)),
            "by_rank_status": dict(Counter(r["rank_status"] for r in records)),
            "by_qid_status": dict(Counter(r["qid_status"] for r in records)),
        },
    }
    if rerun:
        spec = DATA / "sources" / f"{version}.json"
        proc = subprocess.run([sys.executable, str(ROOT / "scripts/gaokao_import.py"), str(spec)],
                              capture_output=True, text=True, timeout=900)
        report["rerun"] = {"returncode": proc.returncode, "stdout_tail": proc.stdout[-1200:],
                           "stderr_tail": proc.stderr[-1200:]}
        after = {p.name: sha(p) for p in sorted(vdir.glob("*"))}
        report["rerun"]["hashes_identical"] = before == after
        if proc.returncode != 0 or before != after:
            report["errors"].append("idempotency re-run failed or output changed")
    out = ROOT / "reports/gaokao-cn" / f"validation_{version}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("validation:", "PASS" if not report["errors"] else "FAIL",
          "| errors:", len(report["errors"]), "| warnings:", len(report["warnings"]))
    if "rerun" in report:
        print("rerun rc:", report["rerun"]["returncode"], "hashes identical:", report["rerun"].get("hashes_identical"))
    print("report:", out.relative_to(ROOT).as_posix())
    for e in report["errors"][:10]:
        print(" ERROR", e)
    sys.exit(1 if report["errors"] else 0)


if __name__ == "__main__":
    main()
