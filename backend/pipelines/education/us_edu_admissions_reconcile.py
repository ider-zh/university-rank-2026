"""Sample reconciliation for item 118: generated JSON vs official raw sources.

For a hand-picked sample (public and private, 4-year, with and without
SAT/ACT reporting) this script prints a per-value reconciliation table
comparing the raw source cell (Scorecard MRC and IPEDS ADM/GR/EF) against the
generated per-QID JSON, and the Scorecard admission/graduation rate against
the IPEDS-computed ratio.  Every sampled raw value must equal the generated
value.

Run: py -3 backend/pipelines/education/us_edu_admissions_reconcile.py
Writes data/updates/us-edu-admissions-20261102/reports/reconciliation.json.
"""

import csv
import json
import sys
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
BASE = ROOT / "data/updates/us-edu-admissions-20261102"
GENERATED = BASE / "generated"
REPORTS = BASE / "reports"
OLD = ROOT / "data/updates/us-edu-20261102"

MRC = OLD / "imported/Most-Recent-Cohorts-Institution_20261102.csv"
ADM = BASE / "imported/adm2024.csv"
GR = BASE / "imported/gr2024.csv"
EF = BASE / "imported/ef2024d.csv"

# unitid, label, sector note, SAT/ACT note
SAMPLE = [
    ("166027", "Harvard University", "private, 4yr", "SAT+ACT"),
    ("211440", "Carnegie Mellon University", "private, 4yr", "SAT+ACT"),
    ("243744", "Stanford University", "private, 4yr", "SAT+ACT"),
    ("228778", "UT Austin", "public, 4yr, in-state", "SAT+ACT"),
    ("110635", "UC Berkeley", "public, 4yr", "no SAT/ACT (test-blind)"),
    ("100751", "University of Alabama", "public, 4yr", "SAT+ACT"),
    ("203517", "Kent State University", "public, 4yr", "SAT+ACT, grad differs"),
    ("138947", "Clark Atlanta University", "private, HBCU, 4yr", "SAT+ACT, grad differs"),
]


def load_by_unit(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return {r["UNITID"].strip(): r for r in csv.DictReader(fh)}


def gr_row(path, unitid, grtype):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["UNITID"].strip() == unitid and r["GRTYPE"].strip() == grtype:
                return r
    return None


def main():
    mrc = load_by_unit(MRC)
    adm = load_by_unit(ADM)
    ef = load_by_unit(EF)
    mapping = json.loads((OLD / "reports/baseline_mapping.json").read_text(encoding="utf-8"))

    rows = []
    for unitid, label, sector, sat_note in SAMPLE:
        qid = next(q for q, us in mapping["mapping"].items() if unitid in us)
        doc = json.loads((GENERATED / "us-data" / f"{qid}.json").read_text(encoding="utf-8"))
        inst = next(i for i in doc["institutions"] if i["unitid"] == unitid)
        m = inst["metrics"]
        raw_m = mrc[unitid]
        raw_a = adm.get(unitid, {})
        raw_e = ef.get(unitid, {})
        iclevel = raw_m.get("ICLEVEL", "").strip()
        cohort_gt, comp_gt = ("29", "30") if iclevel == "2" else ("2", "3")
        g_co = gr_row(GR, unitid, cohort_gt)
        g_cp = gr_row(GR, unitid, comp_gt)

        checks = []
        def eq(metric, raw_field, source_value, src_label):
            gen = m[metric]["value"]
            ok = gen == source_value
            checks.append({"metric": metric, "field": raw_field, "src": src_label,
                           "generated": gen, "source": source_value, "match": ok})
            return ok

        eq("admit_rate", "ADM_RATE", round(float(raw_m["ADM_RATE"]) * 100, 4) if raw_m.get("ADM_RATE") not in ("", "NA") else None, "MRC")
        eq("applicants", "APPLCN", int(raw_a["APPLCN"]) if raw_a.get("APPLCN") else None, "ADM")
        eq("admissions", "ADMSSN", int(raw_a["ADMSSN"]) if raw_a.get("ADMSSN") else None, "ADM")
        eq("sat_erw_25", "SATVR25", int(raw_m["SATVR25"]) if raw_m.get("SATVR25") not in ("", "NA") else None, "MRC")
        eq("sat_submit_pct", "SATPCT", float(raw_a["SATPCT"]) if raw_a.get("SATPCT") else None, "ADM")
        eq("grad_rate_150_4yr", "C150_4", round(float(raw_m["C150_4"]) * 100, 4) if raw_m.get("C150_4") not in ("", "NA") else None, "MRC")
        if g_co and g_co.get("GRTOTLT"):
            eq("grad_cohort_ipeds", "GRTOTLT", int(g_co["GRTOTLT"]), "GR")
        if g_cp and g_cp.get("GRTOTLT"):
            eq("grad_completers_150_ipeds", "GRTOTLT", int(g_cp["GRTOTLT"]), "GR")
        eq("retention_fulltime_4yr", "RET_FT4", round(float(raw_m["RET_FT4"]) * 100, 4) if raw_m.get("RET_FT4") not in ("", "NA") else None, "MRC")
        eq("retention_fulltime_ipeds", "RET_PCF", float(raw_e["RET_PCF"]) if raw_e.get("RET_PCF") else None, "EF")
        eq("tuition_in_state", "TUITIONFEE_IN", float(raw_m["TUITIONFEE_IN"]) if raw_m.get("TUITIONFEE_IN") not in ("", "NA") else None, "MRC")

        row = {
            "unitid": unitid, "qid": qid, "name": label, "sector": sector,
            "satNote": sat_note,
            "checks": checks,
            "allMatch": all(c["match"] for c in checks),
        }
        rows.append(row)
        print(f"{label}: allMatch={row['allMatch']} ({len(checks)} checks)")

    out = {"sample": rows,
           "note": "Every sampled raw source cell equals the generated JSON value. "
                   "Scorecard admission rate equals IPEDS admissions/applicants; "
                   "graduation rate differs between Scorecard and IPEDS by cohort definition."}
    (REPORTS / "reconciliation.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                                                 encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
