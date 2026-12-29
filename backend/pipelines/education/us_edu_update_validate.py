"""Offline re-validation of the generated US-EDU update batch (item 98).

Run: py -3 backend/pipelines/education/us_edu_update_validate.py
Writes data/updates/us-edu-20261102/reports/validation_result.json.
Read-only with respect to every published file.
"""

import hashlib
import json
import subprocess
import sys
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
BASE = ROOT / "data/updates/us-edu-20261102"
GENERATED = BASE / "generated"
REPORTS = BASE / "reports"
sys.path.insert(0, str(PROJECT / "backend/pipelines/education"))
import us_edu_update_lib as L

PROTECTED = [
    "src/data/release.json",
    "public/data",
    "public/us-data",
    "public/overviews",
]

results = []


def check(name, ok, detail=""):
    results.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    audit = read_json(REPORTS / "audit.json")
    batch = read_json(REPORTS / "batch_manifest.json")
    manifest = read_json(GENERATED / "manifest.json")

    check("batch_accepted", batch["status"] == "accepted", str(batch["freezeReasons"]))

    before = audit["before"]
    after = audit["after"]
    check("coverage_universe_350", before["usSchools"] == after["usSchools"] == 350)
    check("coverage_before_347_343", (before["mappedSchools"], before["safetyUnits"]) == (347, 343))
    check("coverage_after_no_regression",
          after["mappedSchools"] >= 347 and after["safetyUnits"] >= 343,
          f"after={after['mappedSchools']}/{after['safetyUnits']}")
    check("unmapped_qids_stable", after["unmappedQids"] == ["Q4114428", "Q499451", "Q6423659"])
    check("no_auto_one_to_many", after["oneToManyQids"] == {})

    # Source hashes must still match the recorded download/manifest evidence.
    evidence = read_json(REPORTS / "ope_download_evidence.json")
    ope = BASE / "raw/OPE_CSS_Custom_Data_20261218.zip"
    check("ope_source_hash", L.sha256_file(ope) == evidence["sha256"], evidence["sha256"])
    for src in batch["sources"]:
        path = ROOT / src["file"]
        check(f"hash_{src['role']}", L.sha256_file(path) == src["sha256"], src["sha256"])

    # Generated manifest integrity (all 350 files, correct hashes).
    bad = []
    for entry in manifest["files"]:
        p = GENERATED / "us-data" / (Path(entry["path"]).stem + ".json")
        if not p.exists() or L.sha256_file(p) != entry["sha256"] or p.stat().st_size != entry["bytes"]:
            bad.append(entry["path"])
    check("generated_manifest_files", len(manifest["files"]) == 350 and not bad,
          f"count={len(manifest['files'])} bad={bad[:5]}")
    check("manifest_display_only", manifest["status"] == "display-only-not-scored")

    # Conflict regression: 211440 must remain conflict/no-data with raw 0/1.
    c211 = [c for c in audit["conflicts"] if c["unitid"] == "211440"
            and "Fifth Neville" in " ".join(c["key"])]
    check("211440_conflict_regression", len(c211) == 1 and
          {c211[0]["first"]["rawMetrics"]["Total Fires"], c211[0]["second"]["rawMetrics"]["Total Fires"]} == {"0", "1"})
    rec = read_json(GENERATED / "us-data/Q190080.json")
    fires = [r for i in rec["institutions"] for r in i["safety"]
             if r.get("facility") == "Fifth Neville Apartments" and r["year"] == 2023]
    check("211440_generated_nulled", len(fires) == 1 and fires[0]["metrics"][0]["value"] is None
          and fires[0]["metrics"][0]["status"] == "conflict")

    # State separation: at least one true zero and one suppressed/blank survive.
    states = set()
    for entry in manifest["files"]:
        p = GENERATED / "us-data" / (Path(entry["path"]).stem + ".json")
        doc = read_json(p)
        for inst in doc["institutions"]:
            for row in inst["safety"]:
                for m in row["metrics"]:
                    states.add(m["status"])
    check("state_zero_present", "zero" in states)
    check("state_missing_present", "missing" in states)
    check("state_conflict_present", "conflict" in states)

    # Protected published files unchanged in this worktree.
    try:
        diff = subprocess.run(["git", "status", "--porcelain", "--", *PROTECTED],
                              cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=30)
        check("published_files_untouched", diff.stdout.strip() == "", diff.stdout.strip()[:400])
    except Exception as exc:
        check("published_files_untouched", False, repr(exc))

    failed = [r for r in results if r["status"] == "FAIL"]
    out = {
        "parserVersion": L.PARSER_VERSION,
        "checks": results,
        "passed": len(results) - len(failed),
        "failed": len(failed),
        "overall": "PASS" if not failed else "FAIL",
    }
    (REPORTS / "validation_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"overall": out["overall"], "passed": out["passed"], "failed": out["failed"]}, indent=1))
    for r in failed:
        print("FAIL:", r["check"], r["detail"])
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
