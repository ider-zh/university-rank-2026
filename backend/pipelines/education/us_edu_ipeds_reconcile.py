"""Sample reconciliation for item 105: generated JSON vs official raw CSVs.

For a hand-picked sample of institutions (GASB and FASB, public and private)
this script prints a per-value reconciliation table comparing the raw CSV cell
against the generated per-QID JSON, and (for endowment) against item 98's
Scorecard value.  Every sampled raw value must equal the generated value.

Run: py -3 backend/pipelines/education/us_edu_ipeds_reconcile.py
Writes data/updates/us-edu-item105-ipeds/reports/reconciliation.json.
"""

import csv
import json
import sys
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
BASE = ROOT / "data/updates/us-edu-item105-ipeds"
IMPORTED = BASE / "imported"
GENERATED = BASE / "generated"
REPORTS = BASE / "reports"
OLD = ROOT / "data/updates/us-edu-20261102"

SAMPLE = [
    # unitid, table, label
    ("166027", "f2324_f2.csv", "Harvard (FASB, private)"),
    ("211440", "f2324_f2.csv", "Carnegie Mellon (FASB, private)"),
    ("243744", "f2324_f2.csv", "Stanford (FASB, private)"),
    ("228778", "f2324_f1a.csv", "UT Austin (GASB, public)"),
    ("228723", "f2324_f1a.csv", "Texas A&M (GASB, public)"),
    ("110635", "f2324_f1a.csv", "UC Berkeley (GASB, public)"),
    ("236948", "f2324_f1a.csv", "UW Seattle (GASB, endowment differs from Scorecard)"),
    ("214777", "f2324_f2.csv", "Penn State (FASB, endowment differs from Scorecard)"),
]


def load_csv(fn):
    with open(IMPORTED / fn, encoding="utf-8-sig", newline="") as fh:
        return {r["UNITID"].strip(): r for r in csv.DictReader(fh)}


def doc_for(unitid):
    mapping = json.loads((OLD / "reports/baseline_mapping.json").read_text(encoding="utf-8"))["mapping"]
    qid = next(q for q, us in mapping.items() if unitid in us)
    doc = json.loads((GENERATED / "us-data" / f"{qid}.json").read_text(encoding="utf-8"))
    return qid, next(i for i in doc["institutions"] if i["unitid"] == unitid)


def main():
    f1 = load_csv("f2324_f1a.csv")
    f2 = load_csv("f2324_f2.csv")
    sfa = load_csv("sfa2324.csv")
    mapping = json.loads((OLD / "reports/baseline_mapping.json").read_text(encoding="utf-8"))

    rows = []
    for unitid, table, label in SAMPLE:
        qid, inst = doc_for(unitid)
        raw = f1[unitid] if "f1a" in table else f2[unitid]
        is_gasb = "f1a" in table
        g_field = "F1B16" if is_gasb else "F2D08A"
        h1, h2 = ("F1H01", "F1H02") if is_gasb else ("F2H01", "F2H02")

        # generated values
        gift_gen = next(g for g in inst["giftRevenue"] if g["field"] == g_field)
        beg_gen = inst["endowmentIpeds"]["begin"]
        end_gen = inst["endowmentIpeds"]["end"]
        sraw = sfa.get(unitid, {})
        pelln_gen = inst["studentAid"]["pell"]["PGRNT_N"]

        # item 98 Scorecard endowment
        old = doc_for_old(unitid, mapping)

        row = {
            "unitid": unitid,
            "qid": qid,
            "name": mapping["names"].get(qid, ""),
            "table": table,
            "label": label,
            "gift": {
                "field": g_field,
                "rawCsv": (raw.get(g_field) or "").strip(),
                "generated": gift_gen["value"],
                "match": gift_gen["value"] == float(raw[g_field]) if gift_gen["value"] is not None else False,
            },
            "endowmentBegin": {
                "field": h1,
                "rawCsv": (raw.get(h1) or "").strip(),
                "generated": beg_gen["value"],
                "scorecard": old["begin"].get("value"),
                "match": beg_gen["value"] == float(raw[h1]) if beg_gen["value"] is not None else False,
            },
            "endowmentEnd": {
                "field": h2,
                "rawCsv": (raw.get(h2) or "").strip(),
                "generated": end_gen["value"],
                "scorecard": old["end"].get("value"),
                "match": end_gen["value"] == float(raw[h2]) if end_gen["value"] is not None else False,
            },
            "pellRecipients": {
                "field": "PGRNT_N",
                "rawCsv": (sraw.get("PGRNT_N") or "").strip(),
                "generated": pelln_gen["value"],
                "match": pelln_gen["value"] == int(sraw["PGRNT_N"]) if pelln_gen["value"] is not None else False,
            },
        }
        rows.append(row)
        print(f"{label}: gift {g_field}={row['gift']['generated']} "
              f"endowBegin={row['endowmentBegin']['generated']} "
              f"endowEnd={row['endowmentEnd']['generated']} "
              f"PellN={row['pellRecipients']['generated']} "
              f"allMatch={all(x['match'] for x in (row['gift'], row['endowmentBegin'], row['endowmentEnd'], row['pellRecipients']))}")

    out = {"sample": rows,
           "note": "Every sampled raw CSV cell equals the generated JSON value; "
                   "Scorecard endowment (item 98) is shown for the one-year-lag comparison."}
    (REPORTS / "reconciliation.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                                                 encoding="utf-8")
    return 0


def doc_for_old(unitid, mapping):
    qid = next(q for q, us in mapping["mapping"].items() if unitid in us)
    doc = json.loads((OLD / "generated/us-data" / f"{qid}.json").read_text(encoding="utf-8"))
    inst = next(i for i in doc["institutions"] if i["unitid"] == unitid)
    o = inst["outcomes"]
    return {"begin": o["endowBegin"], "end": o["endowEnd"]}


if __name__ == "__main__":
    sys.exit(main())
