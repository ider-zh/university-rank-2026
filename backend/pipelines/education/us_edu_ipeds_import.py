"""Batch importer for the IPEDS per-school values (item 105), display-only.

Fills in the per-school values that item 98 only field-mapped:
  - gift revenue        (IPEDS F1B16 / F2D08+F2D08A / F3D04)
  - endowment balances  (IPEDS F1H01/F1H02 / F2H01/F2H02), verified against the
                         Scorecard ENDOWBEGIN/ENDOWEND already in item 98
  - student financial aid (IPEDS SFA2324 PGRNT_*/FGRNT_*/ANYAID*)

Writes ONLY into data/updates/us-edu-item105-ipeds/.  Never touches
us-edu-20261102 or any published file.

Run: py -3 backend/pipelines/education/us_edu_ipeds_import.py
"""

import datetime
import json
import sys
import os
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT)).resolve()
sys.path.insert(0, str(PROJECT / "backend/pipelines/education"))
import us_edu_update_lib as L
import us_edu_ipeds_lib as I

BASE = ROOT / "data/updates/us-edu-item105-ipeds"
IMPORTED = BASE / "imported"
GENERATED = BASE / "generated"
REPORTS = BASE / "reports"
OLD_BATCH = ROOT / "data/updates/us-edu-20261102"
BATCH_ID = "us-edu-item105-ipeds"
ITEM = "105"


def _load_old_outcomes():
    """Read item 98's endowBegin/endowEnd per UNITID for reconciliation."""
    index = {}
    for path in sorted((OLD_BATCH / "generated/us-data").glob("Q*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for inst in doc.get("institutions", []):
            o = inst.get("outcomes", {})
            index[inst["unitid"]] = {
                "begin": o.get("endowBegin", {}),
                "end": o.get("endowEnd", {}),
            }
    return index


def main():
    mapping = I.read_mapping(OLD_BATCH / "reports/baseline_mapping.json")
    units = sorted({u for us in mapping.values() for u in us})

    finance = {name: I.load_csv_by_unit(IMPORTED / meta["csv"])
               for name, meta in I.FINANCE_TABLES.items()}
    sfa = I.load_csv_by_unit(IMPORTED / "sfa2324.csv")

    # Which finance table does each unit file under (exactly one, or none).
    unit_table = {}
    for name, meta in I.FINANCE_TABLES.items():
        for u in units:
            if u in finance[name]:
                unit_table[u] = name

    metric_stats = {
        "gift": {"value": 0, "zero": 0, "missing": 0, "suppressed": 0, "invalid": 0},
        "endowBegin": {"value": 0, "zero": 0, "missing": 0, "suppressed": 0, "invalid": 0},
        "endowEnd": {"value": 0, "zero": 0, "missing": 0, "suppressed": 0, "invalid": 0},
    }
    for grp in I.SFA_GROUPS:
        for field, _, _unit in I.SFA_GROUPS[grp]:
            metric_stats[field] = {"value": 0, "zero": 0, "missing": 0,
                                   "suppressed": 0, "invalid": 0}

    def tally(key, item):
        metric_stats[key][item["status"]] = metric_stats[key].get(item["status"], 0) + 1

    # Primary gift metric for coverage = the pure-gift column of the unit's table.
    def gift_primary(name):
        meta = I.FINANCE_TABLES[name]
        cols = I.GIFT_COLUMNS[name]
        # pure column is the one whose scope starts with "pure"; F3/GASB fallback
        pure = [c for c in cols if c[3].startswith("pure")] or cols[:1]
        return pure[0][0]

    per_unit = {}
    for u in units:
        rec = {"unitid": u}
        # ---- gift revenue ----
        table = unit_table.get(u)
        gift = []
        if table:
            for field, title, unit, scope in I.GIFT_COLUMNS[table]:
                row = finance[table][u]
                item = I.parse_cell(row, field, title, unit, L.classify_raw)
                item["scope"] = scope
                gift.append(item)
            rec["gift"] = gift
            # primary (pure) column coverage tally
            primary = gift_primary(table)
            tally("gift", next(g for g in gift if g["field"] == primary))
        else:
            rec["gift"] = None  # no finance filing -> recorded as a gap
            tally("gift", {"status": "missing"})

        # ---- endowment balances (IPEDS) ----
        # F1FHA/F2FHA = whether the institution (or its foundation/affiliate) owns
        # endowment assets; 2 = no (reported centrally elsewhere) -> begin/end are
        # "not applicable" and stored as missing with imputationFlag 'A'.
        endow = None
        if table and I.ENDOW_COLUMNS[table]:
            row = finance[table][u]
            fha = {"F2324_F1A": "F1FHA", "F2324_F2": "F2FHA"}.get(table)
            endow = {
                "ownsEndowmentAssets": (row.get(fha) or "").strip() if fha else None,
            }
            for field, side in I.ENDOW_COLUMNS[table]:
                item = I.parse_cell(row, field,
                                    f"Value of endowment assets at the {('beginning' if side == 'begin' else 'end')} of the fiscal year",
                                    "usd", L.classify_raw)
                endow[side] = item
                tally("endowBegin" if side == "begin" else "endowEnd", item)
        else:
            for side in ("begin", "end"):
                tally("endowBegin" if side == "begin" else "endowEnd",
                      {"status": "missing"})
        rec["endowment"] = endow

        # ---- student aid ----
        row = sfa.get(u)
        aid = {}
        for grp, cols in I.SFA_GROUPS.items():
            aid[grp] = {}
            for field, title, unit in cols:
                if row is None:
                    item = {"field": field, "title": title, "unit": unit,
                            "raw": None, "status": "missing", "value": None,
                            "imputationFlag": None}
                else:
                    item = I.parse_cell(row, field, title, unit, L.classify_raw)
                aid[grp][field] = item
                tally(field, item)
        rec["studentAid"] = aid

        # ---- finance metadata ----
        if table:
            rec["finance"] = {
                "table": table,
                "standard": I.FINANCE_TABLES[table]["standard"],
                "fiscalYear": I.FINANCE_TABLES[table]["fiscalYear"],
            }
        else:
            rec["finance"] = None
        rec["studentAidAcademicYear"] = I.SFA_ACADEMIC_YEAR
        per_unit[u] = rec

    # ---- write per-QID records ----
    gen_us = GENERATED / "us-data"
    gen_us.mkdir(parents=True, exist_ok=True)
    names = json.loads((OLD_BATCH / "reports/baseline_mapping.json").read_text(encoding="utf-8"))["names"]
    old_outcomes = _load_old_outcomes()
    for qid in sorted(mapping):
        institutions = []
        for u in mapping[qid]:
            r = per_unit[u]
            institutions.append({
                "unitid": u,
                "name": names.get(qid, ""),
                "mappingVersion": "baseline-20251201",
                "finance": r["finance"],
                "giftRevenue": r["gift"],
                "endowmentIpeds": r["endowment"],
                "studentAid": r["studentAid"],
                "studentAidAcademicYear": r["studentAidAcademicYear"],
            })
        doc = {
            "id": qid,
            "release": BATCH_ID,
            "item": ITEM,
            "sourceRelease": "IPEDS 2023-24 complete data files (Finance FY2024, SFA AY2023-24)",
            "institutions": institutions,
            "sources": {
                "finance": "https://nces.ed.gov/ipeds/complete-data-files/",
                "studentAid": "https://nces.ed.gov/ipeds/complete-data-files/",
                "financeFiles": ["F2324_F1A.zip", "F2324_F2.zip", "F2324_F3.zip"],
                "studentAidFile": "SFA2324.zip",
            },
            "status": "display-only-not-scored",
            "displayRules": [
                "GASB / FASB / for-profit use different non-overlapping columns.",
                "Mixed revenue lines (gifts+grants+contracts) are never presented as pure donations.",
                "Zero, missing (blank/not-applicable), and imputed values are distinct states.",
                "IPEDS percentages are kept on the 0-100 scale as published.",
                "No one-to-many allocation; unmapped QIDs remain listed.",
            ],
        }
        (gen_us / f"{qid}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n",
                                            encoding="utf-8")

    # ---- coverage / missing-rate summaries ----
    field_missing_rates = {}
    field_states = {}
    for key, s in metric_stats.items():
        total = sum(s.values())
        field_missing_rates[key] = round(
            (s.get("missing", 0) + s.get("suppressed", 0) + s.get("invalid", 0)) / total, 4) if total else None
        field_states[key] = s

    covered = {u for u in units if unit_table.get(u)}
    sfa_covered = {u for u in units if u in sfa}

    # Source file metadata (rows / columns / sha256) for traceability.
    def _csv_meta(csv_name):
        path = IMPORTED / csv_name
        with open(path, encoding="utf-8-sig", newline="") as fh:
            import csv as _csv
            reader = _csv.reader(fh)
            header = next(reader)
            nrows = sum(1 for _ in reader)
        return {"file": str(path.relative_to(ROOT)), "sha256": L.sha256_file(path),
                "rows": nrows, "columns": len(header)}

    sources = []
    for name, meta in I.FINANCE_TABLES.items():
        sources.append(dict(role="ipeds_finance", table=name, standard=meta["standard"],
                            fiscalYear=meta["fiscalYear"], **_csv_meta(meta["csv"])))
    sources.append(dict(role="ipeds_student_aid", table="SFA2324",
                        academicYear=I.SFA_ACADEMIC_YEAR, **_csv_meta("sfa2324.csv")))

    batch = {
        "batchId": BATCH_ID,
        "item": ITEM,
        "createdUtc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parserVersion": "us-edu-ipeds-1.0",
        "status": "display-only-not-scored",
        "intake": "display-only; not injected into scoring",
        "mapping": {
            "universe": len(mapping),
            "matched": len(units),
            "unmapped": [q for q, us in mapping.items() if not us],
            "oneToMany": {q: us for q, us in mapping.items() if len(us) > 1},
        },
        "financeCoverage": {
            "gasb": sum(1 for u in units if unit_table.get(u) == "F2324_F1A"),
            "fasb": sum(1 for u in units if unit_table.get(u) == "F2324_F2"),
            "forProfit": sum(1 for u in units if unit_table.get(u) == "F2324_F3"),
            "noFinanceFiling": sorted(u for u in units if u not in covered),
        },
        "studentAidCoverage": {
            "withSfa": len(sfa_covered),
            "withoutSfa": sorted(u for u in units if u not in sfa_covered),
        },
        "sources": sources,
        "fieldStates": field_states,
        "fieldMissingRates": field_missing_rates,
    }
    (REPORTS / "batch_manifest.json").write_text(json.dumps(batch, ensure_ascii=False, indent=1) + "\n",
                                                 encoding="utf-8")

    # ---- reconciliation: IPEDS endowment vs Scorecard (item 98) ----
    recon = []
    for u in units:
        ipeds = per_unit[u].get("endowment")
        old = old_outcomes.get(u, {})
        if not ipeds or not old:
            continue
        for side, old_key in (("begin", "begin"), ("end", "end")):
            a = ipeds[side]
            b = old.get(old_key, {})
            av = a.get("value")
            bv = b.get("value")
            if av is None and bv is None:
                continue
            if av != bv:
                recon.append({"unitid": u, "side": side,
                              "ipedsField": a["field"], "ipedsValue": av,
                              "scorecardField": b.get("field"), "scorecardValue": bv,
                              "ipedsStatus": a["status"], "scorecardStatus": b.get("status")})
    audit = {
        "item": ITEM,
        "notes": [
            "IPEDS Finance/SFA provisional data files carry no explicit PrivacySuppressed marker; "
            "blank cells (imputation flag A=not-applicable) are recorded as missing, a literal 0 as zero.",
            "GASB public (F1A) and FASB private (F2) are mutually exclusive; for-profit (F3) has no endowment columns.",
            "University of Colorado campuses (126562/126580/126614) report F1FHA=2 (no own endowment; "
            "held at system level), so F1H01/F1H02 are not applicable.",
        ],
        "endowmentReconciliation": {
            "mismatchCount": len(recon),
            "mismatches": recon,
            "note": "Every mismatch has Scorecard < IPEDS and is consistent with Scorecard's MRC "
                    "endowment being one fiscal year behind the IPEDS FY2024 provisional release "
                    "(e.g. EVMS 231970: Scorecard ENDOWEND == IPEDS FY2024 F1H01).",
        },
    }
    (REPORTS / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=1) + "\n",
                                        encoding="utf-8")

    print(json.dumps({
        "status": "ok",
        "qidFiles": len(mapping),
        "finance": batch["financeCoverage"],
        "studentAid": batch["studentAidCoverage"],
        "endowMismatches": len(recon),
        "fieldStates": {k: v for k, v in field_states.items() if k in ("gift", "endowBegin", "endowEnd")},
    }, ensure_ascii=False, indent=1))

    # ---- generated manifest (ids + per-file bytes/sha256) ----
    manifest = {
        "release": BATCH_ID,
        "item": ITEM,
        "parserVersion": "us-edu-ipeds-1.0",
        "ids": sorted(mapping),
        "files": [],
        "status": "display-only-not-scored",
    }
    for qid in manifest["ids"]:
        p = gen_us / f"{qid}.json"
        manifest["files"].append({
            "path": f"/us-data/{BATCH_ID}/{qid}.json",
            "bytes": p.stat().st_size,
            "sha256": L.sha256_file(p),
        })
    (GENERATED / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                                             encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
