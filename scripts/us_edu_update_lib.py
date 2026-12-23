"""Pure parsing and normalization rules for the US-EDU update batch.

This module is intentionally dependency-free (standard library only) so the
same rules can be used by the importer, the offline validator and the tests.
It is a NEW file for item 98; the published supplement pipeline is untouched.
"""

import csv
import hashlib
import io
import json
import math
import re
import zipfile
from collections import defaultdict
from pathlib import Path

PARSER_VERSION = "us-edu-update-1.0"

# Outcome calibres are kept strictly separate.  A missing value in one field
# is never substituted by another field or by another cohort length.
FIELDS = {
    "median6": ("MD_EARN_WNE_P6", "usd", "earnings 6 years after entry"),
    "median10": ("MD_EARN_WNE_P10", "usd", "earnings 10 years after entry"),
    "debt": ("GRAD_DEBT_MDN", "usd", "graduate federal loan debt median"),
    "repayment3": ("RPY_3YR_RT", "percent", "share repaying >=$1 principal 3 years after repayment"),
    "pellPct": ("PCTPELL", "percent", "share of undergraduates receiving a Pell grant (Scorecard outcome)"),
    # IPEDS endowment BALANCES carried inside Scorecard.  These are stocks at
    # fiscal-year boundaries, never gift revenue and never student aid.
    "endowBegin": ("ENDOWBEGIN", "usd", "endowment assets at beginning of fiscal year (IPEDS F1H01/F2H01)"),
    "endowEnd": ("ENDOWEND", "usd", "endowment assets at end of fiscal year (IPEDS F1H02/F2H02)"),
}

# Scorecard/NCES sentinels.  "PrivacySuppressed" is a distinct state from a
# blank or from "NA": the latter two are missing, the former is disclosed as
# suppressed by the publisher.
_SUPPRESSED = {"privacysuppressed", "privacy suppressed", "suppressed"}
_MISSING = {"", "na", "n/a", "null", ".", "nan", "none"}

# The exact crime/geography taxonomy used by the published baselines.
CRIMES = [
    "Murder/Non-negligent manslaughter", "Negligent manslaughter", "Rape",
    "Fondling", "Incest", "Statutory rape", "Robbery", "Aggravated assault",
    "Burglary", "Motor vehicle theft", "Arson",
]
CATEGORIES = {
    "Criminal_Offenses": CRIMES,
    "VAWA_Offenses": ["Domestic violence", "Dating violence", "Stalking"],
    "Disciplinary_Actions": ["Illegal weapons possession", "Drug law violations", "Liquor law violations"],
    # Offence totals are kept; bias-category breakdowns are never added to them.
    "Hate_Crimes": CRIMES + ["Simple assault", "Larceny-theft", "Intimidation", "Destruction/damage/ vandalism of property"],
}
GEOGRAPHIES = {
    "On_campus": "campus",
    "On_campus_Student_Housing_Facilities": "housing",
    "Student_Housing_Facilities": "housing",
    "Noncampus": "noncampus",
    "Public_Property": "public",
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def classify_raw(raw):
    """Return (state, numeric_value).

    States: value | zero | missing | suppressed | invalid.
    `zero` is a distinct *value* state so callers can prove a true 0 was kept.
    """
    if raw is None:
        return ("missing", None)
    token = str(raw).strip()
    low = token.lower()
    if low in _SUPPRESSED or "privacy" in low:
        return ("suppressed", None)
    if low in _MISSING:
        return ("missing", None)
    try:
        number = float(token)
    except (TypeError, ValueError):
        return ("invalid", None)
    if not math.isfinite(number) or number < 0:
        return ("invalid", None)
    return ("zero" if number == 0 else "value", number)


def parse_outcome(row, field, rate=False):
    """Parse one outcome cell with explicit state and raw provenance."""
    raw = row.get(field)
    state, number = classify_raw(raw)
    item = {"field": field, "raw": raw, "status": state, "value": None}
    if state not in ("value", "zero"):
        return item
    if rate and number > 1:  # Scorecard rates are fractions in [0, 1].
        item["status"] = "invalid"
        return item
    item["value"] = round(number * 100, 4) if rate else number
    return item


def parse_safety_file(filename):
    for category in CATEGORIES:
        prefix = category + "_"
        if filename.startswith(prefix) and filename.endswith(".csv"):
            geography = GEOGRAPHIES.get(filename[len(prefix):-4])
            return (category, geography) if geography else None
    if filename == "Total_Fires_On_campus_Student_Housing_Facilities.csv":
        return ("Fires", "housing")
    return None


def safety_metrics(row, category):
    """One entry per crime category; blank/suppressed/zero kept distinct."""
    keys = CATEGORIES.get(category, ["Total Fires"])
    result = []
    for key in keys:
        raw = row.get(key)
        state, number = classify_raw(raw)
        if state in ("value", "zero") and not float(number).is_integer():
            state, number = "invalid", None
        result.append({
            "key": key,
            "raw": raw,
            "status": state,
            "value": int(number) if state in ("value", "zero") else None,
        })
    return result


def _dedup_key(unit, year, item, row):
    return (
        unit, year, item["campusId"], item["category"], item["geography"],
        item.get("facility", ""), row.get("Street Address", ""),
    )


def _same_metrics(a, b):
    return [(m["key"], m["raw"], m["status"], m["value"]) for m in a] == \
           [(m["key"], m["raw"], m["status"], m["value"]) for m in b]


def parse_safety_zip(path, units):
    """Parse the OPE custom-data ZIP with per-location dedup and conflicts.

    Housing (dormitory) rows are stored as geography=housing and are never
    rolled into geography=campus; consumers must not sum across geographies.
    A duplicate key with different values becomes an explicit conflict whose
    metrics are nulled; the original raw values remain in the audit record.
    """
    units = set(units)
    safety = defaultdict(list)
    seen = {}
    conflicts = []
    stats = {"rows_read": 0, "rows_in_scope": 0, "files": 0}
    with zipfile.ZipFile(path) as archive:
        for filename in archive.namelist():
            parsed = parse_safety_file(filename)
            if not parsed:
                continue
            stats["files"] += 1
            category, geography = parsed
            with archive.open(filename) as fh:
                for original in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8-sig")):
                    stats["rows_read"] += 1
                    # OPE headers can carry a leading space (" Campus Name").
                    row = {k.strip(): v for k, v in original.items() if k}
                    unit = row.get("Unitid", "").strip()
                    if unit not in units:
                        continue
                    year = row.get("Survey year", "").strip()
                    if not re.fullmatch(r"20\d\d", year):
                        continue
                    item = {
                        "year": int(year),
                        "campusId": row.get("Campus ID", "").strip(),
                        "campusName": row.get("Campus Name", "").strip(),
                        "category": category,
                        "geography": geography,
                        "metrics": safety_metrics(row, category),
                        "rawMetrics": {m["key"]: m["raw"] for m in safety_metrics(row, category)},
                        "sourceFile": filename,
                    }
                    if category == "Fires":
                        item["facility"] = row.get("Name of Facility", "").strip()
                    key = _dedup_key(unit, year, item, row)
                    if key in seen:
                        if not _same_metrics(seen[key]["metrics"], item["metrics"]) and not seen[key].get("conflict"):
                            conflicts.append({
                                "unitid": unit,
                                "key": list(key),
                                "reason": "conflicting safety row",
                                "first": json.loads(json.dumps(seen[key])),
                                "second": json.loads(json.dumps(item)),
                            })
                            seen[key]["conflict"] = True
                            for m in seen[key]["metrics"]:
                                m["value"] = None
                                m["status"] = "conflict"
                        continue
                    seen[key] = item
                    safety[unit].append(item)
                    stats["rows_in_scope"] += 1
    for rows in safety.values():
        rows.sort(key=lambda r: (-r["year"], r["campusId"], r["geography"], r["category"], r.get("facility", "")))
    stats["unique_keys"] = len(seen)
    stats["conflicts"] = len(conflicts)
    return safety, conflicts, stats


def load_csv_by_unit(path):
    """Read a Scorecard CSV into a UNITID -> row index (utf-8-sig BOM safe)."""
    index = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = reader.fieldnames or []
        for row in reader:
            unit = (row.get("UNITID") or "").strip()
            if unit:
                index[unit] = row
    return index, fields


def choose_metric(metric_name, unit, sources, source_order):
    """MERGED first, then MRC fallback; never mix cohorts or substitute fields."""
    field, unit_name, _ = FIELDS[metric_name]
    rate = unit_name == "percent"
    for label in source_order:
        rows, _ = sources[label]
        row = rows.get(unit)
        if row is None:
            continue
        parsed = parse_outcome(row, field, rate=rate)
        if parsed["status"] in ("value", "zero"):
            return {
                "value": parsed["value"], "field": field, "unit": unit_name,
                "raw": parsed["raw"], "status": parsed["status"],
                "sourceLabel": label,
                # MERGED carries an explicit reporting year; MRC does not, so it
                # is marked unknown rather than back-filled with download time.
                "reportingYear": "2025–26" if label == "merged" else None,
                "observationYearKnown": label == "merged",
            }
    last = parse_outcome((sources[source_order[-1]][0].get(unit) or {}), field, rate=rate)
    return {
        "value": None, "field": field, "unit": unit_name,
        "raw": last["raw"], "status": last["status"],
        "sourceFile": None, "sourceLabel": None,
        "reportingYear": None, "observationYearKnown": False,
    }


def coverage(mapping, outcomes_by_unit, safety_by_unit):
    """Before/after coverage counts over the fixed 350-QID universe."""
    total = len(mapping)
    matched = sum(1 for units in mapping.values() if units)
    with_outcomes = sum(1 for units in mapping.values() if any(u in outcomes_by_unit for u in units))
    with_safety = sum(1 for units in mapping.values() if any(u in safety_by_unit for u in units))
    one_to_many = {q: u for q, u in mapping.items() if len(u) > 1}
    return {
        "usSchools": total,
        "mappedSchools": matched,
        "units": len({u for us in mapping.values() for u in us}),
        "schoolsWithOutcomes": with_outcomes,
        "schoolsWithSafety": with_safety,
        "safetyUnits": len(safety_by_unit),
        "oneToManyQids": one_to_many,
        "unmappedQids": [q for q, u in mapping.items() if not u],
    }


def freeze_check(before, after, conflicts):
    """Batch guardrail: freeze on coverage collapse or conflict explosion."""
    reasons = []
    if after["mappedSchools"] < before["mappedSchools"]:
        reasons.append("mapping coverage decreased")
    if after["schoolsWithOutcomes"] + 3 < before["mappedSchools"]:
        reasons.append("outcome coverage dropped by more than 3 schools")
    if after["schoolsWithSafety"] + 3 < before["safetyUnits"]:
        reasons.append("safety coverage dropped by more than 3 units")
    if len(conflicts) > before.get("conflicts", 0) + 5:
        reasons.append("conflict count increased by more than 5")
    return {"status": "frozen" if reasons else "accepted", "reasons": reasons}
