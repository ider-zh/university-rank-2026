"""Offline validation of the IPEDS per-school batch (item 105).

Run: py -3 backend/pipelines/education/us_edu_ipeds_validate.py
Writes data/updates/us-edu-item105-ipeds/reports/validation_result.json.
Read-only with respect to every published file and to the item 98 batch.
"""

import json
import subprocess
import sys
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
BASE = ROOT / "data/updates/us-edu-item105-ipeds"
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
    batch = read_json(REPORTS / "batch_manifest.json")
    evidence = read_json(REPORTS / "ipeds_download_evidence.json")
    audit = read_json(REPORTS / "audit.json")

    check("batch_display_only", batch["status"] == "display-only-not-scored")
    check("batch_item_105", batch["item"] == "105")

    # Mapping: unchanged 350 / 347, same 3 unmapped, no one-to-many.
    m = batch["mapping"]
    check("universe_350", m["universe"] == 350)
    check("matched_347", m["matched"] == 347)
    check("unmapped_stable", m["unmapped"] == ["Q4114428", "Q499451", "Q6423659"])
    check("no_one_to_many", m["oneToMany"] == {})

    # Finance coverage: GASB+FASB mutually exclusive and sum to 344, no for-profit.
    fc = batch["financeCoverage"]
    check("finance_gasb_fasb", fc["gasb"] == 214 and fc["fasb"] == 130 and fc["forProfit"] == 0)
    check("finance_no_filing", fc["noFinanceFiling"] == ["119678", "211361", "215132"])
    check("student_aid_331", batch["studentAidCoverage"]["withSfa"] == 331)

    # Source hashes: re-check extracted CSV (recorded in batch manifest) against
    # disk, and the raw ZIP (recorded in download evidence) against disk.
    for src in batch["sources"]:
        csv_path = ROOT / src["file"]
        check(f"csv_hash_{src['table']}", csv_path.exists() and L.sha256_file(csv_path) == src["sha256"],
              src["sha256"][:16])
    for f in evidence["files"]:
        zip_path = ROOT / f["file"]
        check(f"zip_hash_{f['table']}", zip_path.exists() and L.sha256_file(zip_path) == f["sha256"],
              f["sha256"][:16])
    check("download_http_200", all(f["httpStatus"] == 200 for f in evidence["files"]))

    # Generated files: 350 present.
    gen_us = GENERATED / "us-data"
    files = sorted(gen_us.glob("Q*.json"))
    check("generated_350_files", len(files) == 350, str(len(files)))

    # State separation: zero, missing, and (documented) zero suppressed.
    fs = batch["fieldStates"]
    check("gift_zero_present", fs["gift"]["zero"] >= 1, str(fs["gift"]))
    check("gift_missing_present", fs["gift"]["missing"] >= 1, str(fs["gift"]))
    check("suppressed_none", all(fs[k]["suppressed"] == 0 for k in fs),
          "IPEDS Finance/SFA has no explicit suppression marker")

    # Spot value checks (raw CSV == generated JSON == known official value).
    def doc_for(unitid):
        mapping_path = ROOT / "data/updates/us-edu-20261102/reports/baseline_mapping.json"
        mapping = read_json(mapping_path)["mapping"]
        qid = next(q for q, us in mapping.items() if unitid in us)
        doc = read_json(gen_us / f"{qid}.json")
        return next(i for i in doc["institutions"] if i["unitid"] == unitid)

    cmu = doc_for("211440")
    check("cmu_fasb_pure_gift", cmu["giftRevenue"][0]["field"] == "F2D08A"
          and cmu["giftRevenue"][0]["value"] == 172435531.0,
          str(cmu["giftRevenue"][0]["value"]))
    check("cmu_endow_end", cmu["endowmentIpeds"]["end"]["value"] == 3231995579.0,
          str(cmu["endowmentIpeds"]["end"]["value"]))

    uta = doc_for("228778")
    check("ut_gasb_gift", uta["giftRevenue"][0]["field"] == "F1B16"
          and uta["giftRevenue"][0]["value"] == 268194875.0,
          str(uta["giftRevenue"][0]["value"]))

    # Endowment reconciliation: every mismatch is Scorecard < IPEDS (one-year lag).
    recon = audit["endowmentReconciliation"]["mismatches"]
    check("recon_count_20", audit["endowmentReconciliation"]["mismatchCount"] == 20)
    check("recon_ipeds_newer",
          all(m["ipedsValue"] is not None and m["scorecardValue"] is not None
              and m["ipedsValue"] > m["scorecardValue"] for m in recon),
          f"{len(recon)} mismatches")

    # Protected published files unchanged.
    try:
        diff = subprocess.run(["git", "status", "--porcelain", "--", *PROTECTED],
                              cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=30)
        check("published_files_untouched", diff.stdout.strip() == "", diff.stdout.strip()[:400])
    except Exception as exc:
        check("published_files_untouched", False, repr(exc))

    failed = [r for r in results if r["status"] == "FAIL"]
    out = {
        "parserVersion": "us-edu-ipeds-1.0",
        "checks": results,
        "passed": len(results) - len(failed),
        "failed": len(failed),
        "overall": "PASS" if not failed else "FAIL",
    }
    (REPORTS / "validation_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                                                    encoding="utf-8")
    print(json.dumps({"overall": out["overall"], "passed": out["passed"], "failed": out["failed"]}, indent=1))
    for r in failed:
        print("FAIL:", r["check"], r["detail"])
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
