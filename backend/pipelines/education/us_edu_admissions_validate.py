"""Offline validation of the US-EDU admissions batch (item 118).

Run: py -3 backend/pipelines/education/us_edu_admissions_validate.py
Writes data/updates/us-edu-admissions-20261102/reports/validation_result.json.
Read-only with respect to every published file and the two prior batches.
"""

import csv
import json
import subprocess
import sys
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
BASE = ROOT / "data/updates/us-edu-admissions-20261102"
GENERATED = BASE / "generated"
REPORTS = BASE / "reports"
IMPORTED = BASE / "imported"
OLD = ROOT / "data/updates/us-edu-20261102"
sys.path.insert(0, str(PROJECT / "backend/pipelines/education"))
import us_edu_admissions_lib as A

PROTECTED = [
    "src/data/release.json",
    "public/data",
    "public/us-data",
    "public/overviews",
    "data/updates/us-edu-20261102",
    "data/updates/us-edu-item105-ipeds",
]

results = []


def check(name, ok, detail=""):
    results.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_by_unit(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return {r["UNITID"].strip(): r for r in csv.DictReader(fh)}


def main():
    batch = read_json(REPORTS / "batch_manifest.json")
    evidence = read_json(REPORTS / "ipeds_download_evidence.json")
    audit = read_json(REPORTS / "audit.json")
    manifest = read_json(GENERATED / "manifest.json")
    index = read_json(GENERATED / "index.json")
    field_dict = read_json(GENERATED / "field_dictionary.json")

    check("batch_display_only", batch["status"] == "display-only-not-scored")
    check("batch_item_118", batch["item"] == "118")

    m = batch["mapping"]
    check("universe_350", m["universe"] == 350)
    check("matched_347", m["matched"] == 347)
    check("unmapped_stable", m["unmapped"] == ["Q4114428", "Q499451", "Q6423659"])
    check("no_one_to_many", m["oneToMany"] == {})

    # metric/record counts
    check("metric_count_50", batch["metricCount"] == 50)
    check("record_count_17350", batch["recordCount"] == 17350)

    # source hashes vs disk
    for src in batch["sources"]:
        path = ROOT / src["file"]
        check(f"source_hash_{src['role']}", path.exists() and A.sha256_file(path) == src["sha256"],
              src["sha256"][:16])
    check("download_http_200", all(f["httpStatus"] == 200 for f in evidence["files"]))
    for f in evidence["files"]:
        zip_path = ROOT / f["file"]
        check(f"zip_hash_{f['table']}", zip_path.exists() and A.sha256_file(zip_path) == f["sha256"],
              f["sha256"][:16])

    # generated files
    gen_us = GENERATED / "us-data"
    files = sorted(gen_us.glob("Q*.json"))
    check("generated_350_files", len(files) == 350, str(len(files)))
    jsonl_lines = sum(1 for _ in (GENERATED / "records.jsonl").open(encoding="utf-8"))
    check("jsonl_17350_records", jsonl_lines == 17350, str(jsonl_lines))
    check("index_350_qids", len(index) == 350, str(len(index)))
    # every QID in index has lineNumbers and unitids consistent with mapping
    mapping = A.read_mapping(OLD / "reports/baseline_mapping.json")
    check("index_lines_consistent", all(len(index[q]["lineNumbers"]) == 50 * len(mapping[q])
                                         for q in mapping), "50 metrics per unitid")

    # state separation
    fs = batch["fieldStates"]
    def has_state(metric, state):
        return fs.get(metric, {}).get(state, 0) >= 1
    check("admit_rate_value", has_state("admit_rate", "value"))
    check("applicants_value", has_state("applicants", "value"))
    check("grad_zero_or_value", has_state("grad_completers_150_ipeds", "value")
          or has_state("grad_completers_150_ipeds", "zero"))
    check("missing_present", any(fs[k].get("missing", 0) >= 1 for k in fs))
    # IPEDS ADM/GR/EF have no explicit privacy marker -> suppressed stays 0
    check("suppressed_none_ipeds", all(fs[k].get("suppressed", 0) == 0 for k in fs),
          "IPEDS ADM/GR/EF and Scorecard MRC carry no PrivacySuppressed marker for these fields")

    # per-metric missing rates must be in [0,1]
    check("missing_rates_bounded", all(v is None or 0 <= v <= 1
                                       for v in batch["fieldMissingRates"].values()))

    # spot values
    def doc_for(unitid):
        qid = next(q for q, us in mapping.items() if unitid in us)
        doc = read_json(gen_us / f"{qid}.json")
        return next(i for i in doc["institutions"] if i["unitid"] == unitid)

    harvard = doc_for("166027")
    check("harvard_admit_rate", harvard["metrics"]["admit_rate"]["value"] == 3.65,
          str(harvard["metrics"]["admit_rate"]["value"]))
    check("harvard_applicants", harvard["metrics"]["applicants"]["value"] == 54008)
    check("harvard_sat_avg", harvard["metrics"]["sat_avg"]["value"] == 1553)
    check("harvard_act_median", harvard["metrics"]["act_composite_median"]["value"] == 35)
    check("harvard_grad_rate", harvard["metrics"]["grad_rate_150_4yr"]["value"] == 97.08)
    check("harvard_context_private", harvard["context"]["control"] == "2"
          and harvard["context"]["iclevel"] == "1")

    ucb = doc_for("110635")
    check("ucb_test_blind_sat_missing", ucb["metrics"]["sat_avg"]["status"] == "missing"
          and ucb["metrics"]["sat_submit_pct"]["status"] == "missing",
          str(ucb["metrics"]["sat_avg"]["status"]))

    # SAT/ACT cross-caliber: MRC SATVR25/SATMT25/ACTCM25 == IPEDS ADM (0 differing pairs)
    mrc = load_by_unit(OLD / "imported/Most-Recent-Cohorts-Institution_20261102.csv")
    adm = load_by_unit(IMPORTED / "adm2024.csv")
    diffs = 0
    for u in mrc:
        a = adm.get(u)
        if not a:
            continue
        for f in ("SATVR25", "SATVR75", "SATMT25", "SATMT75", "ACTCM25", "ACTCM75"):
            mv = (mrc[u].get(f) or "").strip()
            av = (a.get(f) or "").strip()
            if mv not in ("", "NA") and av not in ("", "NA") and mv != av:
                diffs += 1
    check("sat_act_mrc_equals_ipeds", diffs == 0, f"{diffs} differing pairs")

    # admission rate reconciliation: Scorecard == IPEDS within a small tolerance
    admit_recon = audit["reconciliation"]["admitRateComparisons"]
    check("admit_rate_recon_312", admit_recon == 312, str(admit_recon))
    check("admit_rate_max_diff_tiny", audit["reconciliation"]["admitRateMaxAbsDiffPct"] < 0.01,
          str(audit["reconciliation"]["admitRateMaxAbsDiffPct"]))
    check("grad_rate_recon_315", audit["reconciliation"]["gradRateComparisons"] == 315)

    # protected published files unchanged
    try:
        diff = subprocess.run(["git", "status", "--porcelain", "--", *PROTECTED],
                              cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=30)
        check("published_files_untouched", diff.stdout.strip() == "", diff.stdout.strip()[:400])
    except Exception as exc:
        check("published_files_untouched", False, repr(exc))

    failed = [r for r in results if r["status"] == "FAIL"]
    out = {
        "parserVersion": A.PARSER_VERSION,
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
