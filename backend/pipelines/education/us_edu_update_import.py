"""Batch importer for the US-EDU update (item 98), display-only.

Writes ONLY into a new directory under data/updates/us-edu-20261102/.
Never touches public/data/**, public/us-data/**, public/overviews/**,
src/data/release.json, manifests or any published ranking/pointer.
"""

import argparse
import datetime
import json
import shutil
import sys
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import us_edu_update_lib as L

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
BASE = ROOT / "data/updates/us-edu-20261102"
IMPORTED = BASE / "imported"
GENERATED = BASE / "generated"
REPORTS = BASE / "reports"
BASELINE_RELEASE = "catalog-20260913T072051Z"


def _load_baseline_published():
    folder = ROOT / "public/us-data" / BASELINE_RELEASE
    data = {}
    for path in sorted(folder.glob("Q*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        data[doc["id"]] = doc
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources-root", default=str(ROOT))
    args = ap.parse_args()
    sources_root = Path(args.sources_root)

    mapping = json.loads((REPORTS / "baseline_mapping.json").read_text(encoding="utf-8"))["mapping"]
    baseline_report = json.loads((ROOT / "reports" / BASELINE_RELEASE / "supplements.json").read_text(encoding="utf-8"))
    published = _load_baseline_published()

    merged_path = IMPORTED / "MERGED2025_26_PP.csv"
    mrc_path = IMPORTED / "Most-Recent-Cohorts-Institution_20261102.csv"
    merged_reexport_path = IMPORTED / "MERGED2023_24_PP_official_reexport.csv"
    safety_zip = sources_root / "data/updates/us-edu-20261102/raw/OPE_CSS_Custom_Data_20261218.zip"

    merged_rows, merged_fields = L.load_csv_by_unit(merged_path)
    mrc_rows, mrc_fields = L.load_csv_by_unit(mrc_path)
    reexport_rows, _ = L.load_csv_by_unit(merged_reexport_path)

    source_files = {
        "merged": merged_path.name,
        "merged_reexport": merged_reexport_path.name,
        "mrc": mrc_path.name,
    }
    sources = {
        "merged": (merged_rows, merged_fields),
        "merged_reexport": (reexport_rows, []),
        "mrc": (mrc_rows, mrc_fields),
    }

    units = sorted({u for us in mapping.values() for u in us})
    safety, conflicts, safety_stats = L.parse_safety_zip(safety_zip, units)

    # Outcome values per UNITID.  The 2023-24 re-export is used only when the
    # live 2025-26 file is empty, and is explicitly labelled as such.
    outcomes = {}
    metric_stats = {name: {"value": 0, "zero": 0, "missing": 0, "suppressed": 0, "invalid": 0}
                    for name in L.FIELDS}
    for unit in units:
        row_out = {}
        row_out["merged"] = None if unit in merged_rows else "absent"
        for name in L.FIELDS:
            item = L.choose_metric(name, unit, sources, ["merged", "mrc"])
            # Latest MERGED has schema but no outcome values; record that fact
            # without silently substituting a different file for the same year.
            if item["value"] is None and unit in reexport_rows:
                fallback = L.parse_outcome(
                    reexport_rows[unit], L.FIELDS[name][0], L.FIELDS[name][1] == "percent")
                if fallback["status"] in ("value", "zero"):
                    item = dict(item)
                    item["value"] = fallback["value"]
                    item["status"] = fallback["status"]
                    item["raw"] = fallback["raw"]
                    item["sourceLabel"] = "merged_reexport"
                    item["reportingYear"] = "2023–24"
                    item["observationYearKnown"] = True
            row_out[name] = item
            metric_stats[name][item["status"]] = metric_stats[name].get(item["status"], 0) + 1
        outcomes[unit] = row_out

    # Write per-QID generated records (new tree only).
    gen_us = GENERATED / "us-data"
    if gen_us.exists():
        shutil.rmtree(gen_us)
    gen_us.mkdir(parents=True, exist_ok=True)
    changes = []
    for qid, unit_ids in sorted(mapping.items()):
        institutions = []
        for unit in unit_ids:
            row = outcomes.get(unit, {})
            name = (mrc_rows.get(unit) or merged_rows.get(unit) or {}).get("INSTNM", "")
            institutions.append({
                "unitid": unit,
                "name": name,
                "mappingVersion": "baseline-20251201",
                "outcomes": {k: row.get(k) for k in L.FIELDS},
                "safety": sorted(safety.get(unit, []), key=lambda r: (-r["year"], r["campusId"],
                                                                       r["geography"], r["category"],
                                                                       r.get("facility", ""))),
            })
        doc = {
            "id": qid,
            "release": "us-edu-20261102",
            "sourceRelease": "College Scorecard 2026-11-02 / OPE CSS custom 2026-12-18",
            "institutions": institutions,
            "sources": {
                "scorecard": "https://collegescorecard.ed.gov/data/",
                "safety": "https://ope.ed.gov/campussafety/",
                "scorecardFiles": [source_files["merged"], source_files["mrc"]],
                "safetyArchive": safety_zip.name,
            },
            "status": "display-only-not-scored",
            "displayRules": [
                "Housing/ dormitory rows are a subset of on-campus; never summed across geographies.",
                "Blank, PrivacySuppressed, conflict and true zero are distinct states.",
                "One-to-many UNITID mappings are flagged, not auto-allocated.",
                "Metrics are not back-filled from another field or cohort length.",
            ],
        }
        (gen_us / f"{qid}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

        old = published.get(qid, {})
        old_inst = {i["unitid"]: i for i in old.get("institutions", [])}
        for inst in institutions:
            unit = inst["unitid"]
            prev = old_inst.get(unit)
            if not prev:
                continue
            for name in L.FIELDS:
                a = (prev.get("outcomes") or {}).get(name, {}).get("value")
                b = inst["outcomes"][name]["value"]
                if a != b:
                    changes.append({"qid": qid, "unitid": unit, "metric": name,
                                    "before": a, "after": b,
                                    "beforeSource": (prev.get("outcomes") or {}).get(name, {}).get("sourceFile"),
                                    "afterSource": inst["outcomes"][name]["sourceLabel"],
                                    "afterStatus": inst["outcomes"][name]["status"]})

    after_cov = L.coverage(mapping, outcomes, safety)
    before_cov = {
        "usSchools": baseline_report["usSchools"],
        "mappedSchools": baseline_report["mappedSchools"],
        "units": baseline_report["units"],
        "safetyUnits": baseline_report["safetyUnits"],
        "schoolsWithOutcomes": baseline_report["mappedSchools"],
        "schoolsWithSafety": baseline_report["safetyUnits"],
        "conflicts": len(baseline_report.get("conflicts", [])),
    }
    before_cov_conflicts = before_cov["conflicts"]
    guard = L.freeze_check(before_cov, after_cov, conflicts)

    missing_rates = {}
    for name in L.FIELDS:
        s = metric_stats[name]
        total = sum(s.values())
        missing_rates[name] = round((s.get("missing", 0) + s.get("suppressed", 0) + s.get("invalid", 0)) / total, 4) if total else None

    batch = {
        "batchId": "us-edu-20261102",
        "item": "98",
        "createdUtc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parserVersion": L.PARSER_VERSION,
        "status": guard["status"],
        "freezeReasons": guard["reasons"],
        "intake": "display-only; not injected into scoring",
        "sources": [
            {
                "role": "scorecard_merged", "file": str(merged_path.relative_to(ROOT)),
                "version": "MERGED2025_26_PP.csv", "release": "2026-11-02",
                "observation": "2025-26 cohort; outcome columns present but empty (NA)",
                "sha256": L.sha256_file(merged_path),
                "rows": len(merged_rows), "columns": len(merged_fields),
            },
            {
                "role": "scorecard_mrc", "file": str(mrc_path.relative_to(ROOT)),
                "version": "Most-Recent-Cohorts-Institution_11022026.zip", "release": "2026-11-02",
                "observation": "pooled most-recent cohorts; per-metric observation year not published",
                "sha256": L.sha256_file(mrc_path),
                "rows": len(mrc_rows), "columns": len(mrc_fields),
            },
            {
                "role": "scorecard_merged_reexport", "file": str(merged_reexport_path.relative_to(ROOT)),
                "version": "MERGED2023_24_PP.csv (from 2026-11-02 raw archive)",
                "sha256": L.sha256_file(merged_reexport_path),
                "rows": len(reexport_rows),
            },
            {
                "role": "ope_safety", "file": str(safety_zip.relative_to(ROOT)),
                "version": "OPE CSS Custom Data 2026-12-18", "reportingYears": "2001-2024",
                "sha256": L.sha256_file(safety_zip),
            },
        ],
        "fieldMissingRates": missing_rates,
        "fieldStates": metric_stats,
        "mapping": {
            "universe": len(mapping), "matched": after_cov["mappedSchools"],
            "coverageRate": round(after_cov["mappedSchools"] / len(mapping), 4),
            "oneToMany": after_cov["oneToManyQids"], "unmapped": after_cov["unmappedQids"],
        },
        "replayScope": {"strategy": "affected-QID replay only; no full-table overwrite", "changedQids": sorted({c["qid"] for c in changes})},
    }
    (REPORTS / "batch_manifest.json").write_text(json.dumps(batch, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    audit = {
        "before": before_cov,
        "after": after_cov,
        "beforeConflicts": before_cov_conflicts,
        "conflicts": conflicts,
        "safetyStats": safety_stats,
        "outcomeChanges": changes,
        "outcomeChangeCount": len(changes),
        "notes": [
            "211440 Fifth Neville Apartments 2023 fire conflict persists (0 and 1): displayed as conflict/no-data.",
            "MERGED2025_26 outcome columns are NA; values fall back to MRC (or the 2023-24 re-export) with explicit provenance.",
            "No ranking, release manifest or pointer was modified; output is display-only.",
        ],
    }
    (REPORTS / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    manifest = {
        "release": "us-edu-20261102",
        "item": "98",
        "parserVersion": L.PARSER_VERSION,
        "ids": sorted(mapping),
        "files": [],
        "status": "display-only-not-scored",
    }
    for qid in manifest["ids"]:
        p = gen_us / f"{qid}.json"
        manifest["files"].append({
            "path": f"/us-data/us-edu-20261102/{qid}.json",
            "bytes": p.stat().st_size,
            "sha256": L.sha256_file(p),
        })
    (GENERATED / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    print(json.dumps({
        "status": guard["status"], "coverageBefore": before_cov, "coverageAfter": after_cov,
        "conflicts": len(conflicts), "outcomeChanges": len(changes),
        "missingRates": missing_rates, "qidFiles": len(manifest["ids"]),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
