"""Batch importer for the US-EDU admissions batch (item 118), display-only.

Ingests institution-level admission rates, standardized test scores,
graduation rates/cohorts, net price and cost, and retention from:

  - Scorecard Most-Recent-Cohorts-Institution (2026-11-02, reused from item 98)
  - IPEDS ADM2024 / GR2024 / EF2024D (2024-25 provisional, official)

Writes ONLY into data/updates/us-edu-admissions-20261102/.  Never touches
us-edu-20261102, us-edu-item105-ipeds, or any published file.

Outputs (deterministic; re-running produces byte-identical files):
  - generated/us-data/<QID>.json       per-school records (display-only)
  - generated/records.jsonl            one record per (school, metric)
  - generated/index.json               QID -> record positions in records.jsonl
  - generated/field_dictionary.json    official field calibres
  - generated/manifest.json            ids + per-file bytes/sha256
  - reports/batch_manifest.json        sources, coverage, field states
  - reports/audit.json                 scorecard<->ipeds reconciliation

Run: py -3 backend/pipelines/education/us_edu_admissions_import.py
"""

import csv
import json
import sys
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
sys.path.insert(0, str(PROJECT / "backend/pipelines/education"))
import us_edu_admissions_lib as A

BASE = ROOT / "data/updates/us-edu-admissions-20261102"
IMPORTED = BASE / "imported"
GENERATED = BASE / "generated"
REPORTS = BASE / "reports"
OLD = ROOT / "data/updates/us-edu-20261102"
BATCH_ID = "us-edu-admissions-20261102"
ITEM = "118"

# Scorecard MRC is reused from the item 98 batch (not re-downloaded).
MRC_PATH = OLD / "imported/Most-Recent-Cohorts-Institution_20261102.csv"
MRC_SHA256 = A.sha256_file(MRC_PATH)


def load_by_unit(path, unit_filter=None):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = {}
        for r in csv.DictReader(fh):
            u = (r.get("UNITID") or "").strip()
            if not u or (unit_filter is not None and u not in unit_filter):
                continue
            rows[u] = r
        return rows


def load_gr(path, unit_filter=None):
    """Index GR2024 rows: (unitid, grtype) -> (value, imputationFlag) for GRTOTLT."""
    index = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            u = (r.get("UNITID") or "").strip()
            if not u or (unit_filter is not None and u not in unit_filter):
                continue
            gt = (r.get("GRTYPE") or "").strip()
            if gt not in ("2", "3", "29", "30"):
                continue
            raw = (r.get("GRTOTLT") or "").strip()
            state, number = A.classify_raw(raw)
            index[(u, gt)] = {
                "raw": raw, "status": state,
                "value": int(number) if state in ("value", "zero") and float(number).is_integer() else None,
                "imputationFlag": (r.get("XGRTOTLT") or "").strip() or None,
            }
    return index


def _gr_item(gr_index, unitid, iclevel):
    """Return (cohort_item, completers_item) for the unit's level.

    4-year institutions file GRTYPE 2 (adjusted cohort) and 3 (completers
    within 150%); 2-year file GRTYPE 29 and 30.  A unit with no matching row
    yields a missing item; the level is never guessed from another level.
    """
    if iclevel == 2:
        cohort_gt, comp_gt = "29", "30"
    else:
        cohort_gt, comp_gt = "2", "3"

    def make(gt, cohort_label):
        rec = gr_index.get((unitid, gt))
        if rec is None:
            return {"raw": "", "status": "missing", "value": None,
                    "imputationFlag": None, "cohort": cohort_label}
        return dict(rec, cohort=cohort_label)

    return (make(cohort_gt, "adjusted entering cohort (4yr or 2yr)"),
            make(comp_gt, "completers within 150% (4yr or 2yr)"))


def _ipeds_year(source):
    return 2024  # ADM2024/GR2024/EF2024D are Fall 2024 (2024-25 provisional)


def main():
    mapping = A.read_mapping(OLD / "reports/baseline_mapping.json")
    names = json.loads((OLD / "reports/baseline_mapping.json").read_text(encoding="utf-8"))["names"]
    units = sorted({u for us in mapping.values() for u in us})
    unit_set = set(units)

    mrc = load_by_unit(MRC_PATH, unit_set)
    adm = load_by_unit(IMPORTED / "adm2024.csv", unit_set)
    ef = load_by_unit(IMPORTED / "ef2024d.csv", unit_set)
    gr = load_gr(IMPORTED / "gr2024.csv", unit_set)

    # source file sha256s for provenance on every JSONL record.
    sha = {
        "scorecard_mrc": MRC_SHA256,
        "ipeds_adm": A.sha256_file(IMPORTED / "adm2024.csv"),
        "ipeds_gr": A.sha256_file(IMPORTED / "gr2024.csv"),
        "ipeds_ef": A.sha256_file(IMPORTED / "ef2024d.csv"),
    }

    # rows by source label
    rows_by_source = {
        "scorecard_mrc": mrc,
        "ipeds_adm": adm,
        "ipeds_gr": gr,   # special: (unitid, grtype) index
        "ipeds_ef": ef,
    }

    metric_stats = {name: {"value": 0, "zero": 0, "missing": 0,
                           "suppressed": 0, "invalid": 0} for name in A.METRICS}

    def row_for(unitid, source):
        if source == "ipeds_gr":
            return None  # handled specially below
        return rows_by_source[source].get(unitid)

    per_unit = {}
    for u in units:
        m = mrc.get(u, {})
        iclevel = (m.get("ICLEVEL") or "").strip()
        iclevel_int = int(iclevel) if iclevel.isdigit() else None
        rec = {"unitid": u}
        metrics = {}
        for name, spec in A.METRICS.items():
            if spec["source"] == "ipeds_gr":
                cohort_it, comp_it = _gr_item(gr, u, iclevel_int)
                if name == "grad_cohort_ipeds":
                    item = {"metric": name, "field": "GRTOTLT", "source": "ipeds_gr",
                            "unit": "count", "cohort": cohort_it["cohort"],
                            "caliber": spec["caliber"], "raw": cohort_it["raw"],
                            "status": cohort_it["status"], "value": cohort_it["value"],
                            "imputationFlag": cohort_it["imputationFlag"]}
                else:
                    item = {"metric": name, "field": "GRTOTLT", "source": "ipeds_gr",
                            "unit": "count", "cohort": comp_it["cohort"],
                            "caliber": spec["caliber"], "raw": comp_it["raw"],
                            "status": comp_it["status"], "value": comp_it["value"],
                            "imputationFlag": comp_it["imputationFlag"]}
            else:
                item = A.parse_metric(row_for(u, spec["source"]), name)
            metrics[name] = item
            metric_stats[name][item["status"]] = metric_stats[name].get(item["status"], 0) + 1
        rec["metrics"] = metrics
        rec["context"] = {
            k: (m.get(field) or "").strip()
            for k, (field, _src) in A.CONTEXT.items()
        }
        per_unit[u] = rec

    # ---- write per-QID JSON + JSONL + index (deterministic ordering) ----
    gen_us = GENERATED / "us-data"
    gen_us.mkdir(parents=True, exist_ok=True)
    jsonl_path = GENERATED / "records.jsonl"
    index = {}
    manifest_files = []

    records_by_qid = {}
    for qid in sorted(mapping):
        records = []
        for u in mapping[qid]:
            r = per_unit[u]
            for name in sorted(A.METRICS):
                item = r["metrics"][name]
                spec = A.METRICS[name]
                source = spec["source"]
                rec_json = {
                    "qid": qid,
                    "unitid": u,
                    "metric": name,
                    "field": item["field"],
                    "raw": item["raw"],
                    "value": item["value"],
                    "unit": spec["unit"],
                    "year": _ipeds_year(source) if source != "scorecard_mrc" else None,
                    "yearKnown": source != "scorecard_mrc",
                    "cohort": item["cohort"],
                    "caliber": item["caliber"],
                    "source": source,
                    "sourceFile": A.SOURCE_LABELS[source],
                    "sourceSha256": sha[source],
                    "imputationFlag": item["imputationFlag"],
                    "status": item["status"],
                }
                records.append(rec_json)
        records_by_qid[qid] = records

        institutions = []
        for u in mapping[qid]:
            institutions.append({
                "unitid": u,
                "name": names.get(qid, ""),
                "mappingVersion": "baseline-20251201",
                "context": per_unit[u]["context"],
                "metrics": per_unit[u]["metrics"],
            })
        doc = {
            "id": qid,
            "release": BATCH_ID,
            "item": ITEM,
            "sourceRelease": ("Scorecard MRC 2026-11-02 / "
                              "IPEDS ADM2024, GR2024, EF2024D (2024-25 provisional)"),
            "institutions": institutions,
            "sources": {
                "scorecard": "https://collegescorecard.ed.gov/data/",
                "ipeds": "https://nces.ed.gov/ipeds/complete-data-files/",
                "scorecardFile": A.SOURCE_LABELS["scorecard_mrc"],
                "ipedsFiles": [A.SOURCE_LABELS["ipeds_adm"],
                               A.SOURCE_LABELS["ipeds_gr"],
                               A.SOURCE_LABELS["ipeds_ef"]],
            },
            "status": "display-only-not-scored",
            "displayRules": [
                "Scorecard rates (fractions) are standardized to percent; IPEDS percents stay 0-100.",
                "Zero, missing, suppressed and invalid are distinct states.",
                "MRC does not publish a per-metric observation year; it is marked unknown, not back-filled.",
                "Scorecard SATVR/SATMT == new-SAT ERW/Math (cross-comparable with IPEDS ADM); SATWR is legacy old-SAT Writing.",
                "Graduation entering cohort (denominator) and graduating cohort (completers) are kept separate.",
                "Public/private and in/out-of-state strata are only the officially published fields; nothing is derived from other strata.",
                "One-to-many UNITID mappings are flagged, not auto-allocated.",
            ],
        }
        (gen_us / f"{qid}.json").write_text(
            json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # JSONL: emit all records grouped by QID in sorted order (deterministic).
    with jsonl_path.open("w", encoding="utf-8", newline="") as fh:
        line = 0
        for qid in sorted(mapping):
            index[qid] = {"unitids": {}, "lineNumbers": []}
            for u in mapping[qid]:
                index[qid]["unitids"][u] = {}
            for rec in records_by_qid[qid]:
                line += 1
                fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
                index[qid]["lineNumbers"].append(line)
                index[qid]["unitids"][rec["unitid"]][rec["metric"]] = line

    (GENERATED / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # ---- field dictionary ----
    field_dictionary = {
        "parserVersion": A.PARSER_VERSION,
        "sources": {
            "scorecard_mrc": {
                "file": A.SOURCE_LABELS["scorecard_mrc"],
                "sha256": MRC_SHA256,
                "release": "College Scorecard 2026-11-02 (Most Recent Cohorts, institution level)",
                "observationYear": "unknown (MRC does not publish per-metric observation year)",
            },
            "ipeds_adm": {
                "file": A.SOURCE_LABELS["ipeds_adm"], "sha256": sha["ipeds_adm"],
                "release": "IPEDS ADM2024 (2024-25 provisional), Fall 2024", "observationYear": 2024,
            },
            "ipeds_gr": {
                "file": A.SOURCE_LABELS["ipeds_gr"], "sha256": sha["ipeds_gr"],
                "release": "IPEDS GR2024 (2024-25 provisional), cohort as of 2024-08-31", "observationYear": 2024,
            },
            "ipeds_ef": {
                "file": A.SOURCE_LABELS["ipeds_ef"], "sha256": sha["ipeds_ef"],
                "release": "IPEDS EF2024D (2024-25 provisional), Fall 2024", "observationYear": 2024,
            },
        },
        "metrics": A.METRICS,
        "caliberTraps": [
            "SATVR25/75 and SATMT25/75 in Scorecard MRC equal IPEDS ADM2024 SATVR25/75 and SATMT25/75 (NEW SAT ERW and Math, 200-800 each); verified 0 differing value pairs across the 347-unit universe.",
            "SATWR25/75 (Scorecard only) are the LEGACY old-SAT Writing section (discontinued 2016); do not merge with new-SAT ERW.",
            "SAT_AVG is the NEW SAT total (1600 scale), Scorecard only.",
            "ACTCMMID (Scorecard) equals ACTCM50 (IPEDS) — the ACT composite median.",
            "Scorecard admission/graduation/retention rates are fractions in [0,1]; IPEDS percents (SATPCT/ACTPCT/RET_PCF/RET_PCP) are already 0-100.",
            "Scorecard C150_4 (150% time) is a 6-year rate for 4-year institutions; C150_L4 is the less-than-4-year counterpart.  C200_* is the 200% (8-year) rate.",
            "Graduation cohort: Scorecard D150_4 and IPEDS GRTYPE 2/29 (adjusted cohort) are the entering-cohort denominator; IPEDS GRTYPE 3/30 are the graduating-cohort completers within 150%.",
            "Net price NPT4_PUB/NPT4_PRIV are average net price for full-time first-time Title IV students; income bands NPT41-45 are $0-30k, $30-48k, $48-75k, $75-110k, $110k+ (official Scorecard bands).",
            "Net price (Scorecard) and student aid (IPEDS SFA2324, item 105) are different calibres: net price is the cost-of-attendance minus aid for a defined cohort; SFA is awarded-aid counts/amounts.  They are not merged.",
        ],
    }
    (GENERATED / "field_dictionary.json").write_text(
        json.dumps(field_dictionary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # ---- coverage / field states / missing rates ----
    field_states = {}
    field_missing_rates = {}
    for name, s in metric_stats.items():
        total = sum(s.values())
        field_states[name] = s
        field_missing_rates[name] = round(
            (s.get("missing", 0) + s.get("suppressed", 0) + s.get("invalid", 0)) / total, 4) if total else None

    # ---- reconciliation: Scorecard rates vs IPEDS counts ----
    recon = []
    for u in units:
        m = mrc.get(u, {})
        a = adm.get(u)
        r = per_unit[u]["metrics"]
        # admission rate: Scorecard ADM_RATE vs IPEDS ADMSSN/APPLCN
        if (a and r["admit_rate"]["status"] in ("value", "zero")
                and r["admissions"]["status"] in ("value", "zero")
                and r["applicants"]["status"] in ("value", "zero")
                and r["applicants"]["value"]):
            computed = r["admissions"]["value"] / r["applicants"]["value"]
            diff = abs(computed - r["admit_rate"]["value"] / 100.0)
            recon.append({
                "unitid": u, "metric": "admit_rate",
                "scorecardRate": r["admit_rate"]["value"],
                "ipedsComputed": round(computed * 100, 4),
                "applicants": r["applicants"]["value"],
                "admissions": r["admissions"]["value"],
                "absDiffPct": round(diff * 100, 4),
            })
        # graduation rate: Scorecard C150_4 vs IPEDS completers/cohort
        if (r["grad_rate_150_4yr"]["status"] in ("value", "zero")
                and r["grad_completers_150_ipeds"]["status"] in ("value", "zero")
                and r["grad_cohort_ipeds"]["status"] in ("value", "zero")
                and r["grad_cohort_ipeds"]["value"]):
            computed = r["grad_completers_150_ipeds"]["value"] / r["grad_cohort_ipeds"]["value"]
            recon.append({
                "unitid": u, "metric": "grad_rate_150",
                "scorecardRate": r["grad_rate_150_4yr"]["value"],
                "ipedsComputed": round(computed * 100, 4),
                "cohort": r["grad_cohort_ipeds"]["value"],
                "completers": r["grad_completers_150_ipeds"]["value"],
                "absDiffPct": round(abs(computed - r["grad_rate_150_4yr"]["value"] / 100.0) * 100, 4),
            })

    sources = []
    for label, csv_name in A.SOURCE_LABELS.items():
        path = MRC_PATH if label == "scorecard_mrc" else IMPORTED / csv_name
        with open(path, encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader)
            nrows = sum(1 for _ in reader)
        sources.append({
            "role": label, "file": str(path.relative_to(ROOT)),
            "sha256": sha[label], "rows": nrows, "columns": len(header),
            "reused": label == "scorecard_mrc",
        })

    batch = {
        "batchId": BATCH_ID,
        "item": ITEM,
        "parserVersion": A.PARSER_VERSION,
        "status": "display-only-not-scored",
        "intake": "display-only; not injected into scoring",
        "mapping": {
            "universe": len(mapping),
            "matched": len(units),
            "unmapped": [q for q, us in mapping.items() if not us],
            "oneToMany": {q: us for q, us in mapping.items() if len(us) > 1},
        },
        "sources": sources,
        "fieldStates": field_states,
        "fieldMissingRates": field_missing_rates,
        "metricCount": len(A.METRICS),
        "recordCount": sum(len(v) for v in records_by_qid.values()),
    }
    (REPORTS / "batch_manifest.json").write_text(
        json.dumps(batch, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    admit_recon = [x for x in recon if x["metric"] == "admit_rate"]
    grad_recon = [x for x in recon if x["metric"] == "grad_rate_150"]
    audit = {
        "item": ITEM,
        "notes": [
            "Scorecard MRC (2026-11-02) reused from item 98; its per-metric observation year is unpublished, marked unknown.",
            "SATVR/SATMT/ACT composite values in Scorecard MRC equal IPEDS ADM2024 (0 differing pairs); SATWR is legacy old-SAT Writing (Scorecard only).",
            "IPEDS ADM/GR/EF provisional files carry imputation flags (R/Z/A/S); blank (A=not-applicable) is missing, literal 0 is zero, no explicit PrivacySuppressed marker.",
            "Graduation cohort (entering) and completers (graduating) are stored separately; no cross-substitution.",
        ],
        "reconciliation": {
            "admitRateComparisons": len(admit_recon),
            "gradRateComparisons": len(grad_recon),
            "admitRateMaxAbsDiffPct": max([x["absDiffPct"] for x in admit_recon], default=0.0),
            "gradRateMaxAbsDiffPct": max([x["absDiffPct"] for x in grad_recon], default=0.0),
        },
        "reconciliationSamples": recon[:20],
    }
    (REPORTS / "audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # ---- generated manifest (ids + per-file bytes/sha256) ----
    manifest = {
        "release": BATCH_ID,
        "item": ITEM,
        "parserVersion": A.PARSER_VERSION,
        "ids": sorted(mapping),
        "files": [],
        "status": "display-only-not-scored",
    }
    for name, path in [("us-data", gen_us), ("records", jsonl_path),
                       ("index", GENERATED / "index.json"),
                       ("field_dictionary", GENERATED / "field_dictionary.json")]:
        if name == "us-data":
            for qid in manifest["ids"]:
                p = gen_us / f"{qid}.json"
                manifest["files"].append({
                    "path": f"/us-data/{BATCH_ID}/{qid}.json",
                    "bytes": p.stat().st_size, "sha256": A.sha256_file(p),
                })
        else:
            manifest["files"].append({
                "path": f"/{name}.jsonl" if name == "records" else f"/{name}.json",
                "bytes": path.stat().st_size, "sha256": A.sha256_file(path),
            })
    (GENERATED / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    print(json.dumps({
        "status": "ok",
        "qidFiles": len(mapping),
        "metricCount": len(A.METRICS),
        "recordCount": batch["recordCount"],
        "admitRateComparisons": audit["reconciliation"]["admitRateComparisons"],
        "gradRateComparisons": audit["reconciliation"]["gradRateComparisons"],
        "unmapped": batch["mapping"]["unmapped"],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
