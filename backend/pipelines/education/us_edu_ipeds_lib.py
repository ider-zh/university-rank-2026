"""Pure parsing rules for the IPEDS per-school values (item 105).

Dependency-free (standard library only) so the same rules are used by the
importer, the offline validator and the tests.  Reuses the value-state
classifier from item 98's `us_edu_update_lib` (zero / missing / suppressed /
invalid are kept distinct) and adds the IPEDS imputation flag so a reported
value is never confused with an imputed or implied-zero value.

Sources (official IPEDS "complete data files", provisional release):
- Finance GASB  : F2324_F1A  (public institutions)      fiscal year 2024
- Finance FASB  : F2324_F2   (private NFP + FASB public) fiscal year 2024
- Finance for-profit: F2324_F3                           fiscal year 2024
- Student aid   : SFA2324                               academic year 2023-24
"""

from pathlib import Path

# Accounting-standard table an institution files under determines which finance
# column carries its gift revenue and endowment balances.  GASB and FASB use
# different, non-overlapping columns; for-profit (F3) has no endowment columns.
FINANCE_TABLES = {
    "F2324_F1A": {"csv": "f2324_f1a.csv", "standard": "GASB", "fiscalYear": "2024"},
    "F2324_F2": {"csv": "f2324_f2.csv", "standard": "FASB", "fiscalYear": "2024"},
    "F2324_F3": {"csv": "f2324_f3.csv", "standard": "FASB (for-profit)", "fiscalYear": "2024"},
}

# Gift revenue (流量).  `scope` records whether a column is a pure gift line or
# a mixed line that also contains grants and/or contracts; mixed lines must
# never be presented as pure donations.
GIFT_COLUMNS = {
    "F2324_F1A": [
        ("F1B16", "Gifts, including contributions from affiliated organizations",
         "usd", "gifts-including-affiliated-organizations"),
    ],
    "F2324_F2": [
        ("F2D08A", "Private gifts - Total", "usd", "pure-private-gifts"),
        ("F2D08", "Private gifts, grants, and contracts - Total", "usd",
         "mixed-gifts-grants-contracts"),
    ],
    "F2324_F3": [
        ("F3D04", "Private gifts, grants, and contracts", "usd",
         "mixed-gifts-grants-contracts"),
    ],
}

# Endowment asset balances (存量).  begin/end map to fiscal-year start/end.
ENDOW_COLUMNS = {
    "F2324_F1A": [("F1H01", "begin"), ("F1H02", "end")],
    "F2324_F2": [("F2H01", "begin"), ("F2H02", "end")],
    "F2324_F3": [],  # for-profit institutions do not report endowment assets
}

# Student financial aid, academic year 2023-24.  N/P/T/A are count / percent /
# total / average for full-time first-time degree-seeking undergraduates.
SFA_GROUPS = {
    "pell": [
        ("PGRNT_N", "Number of full-time first-time undergraduates awarded Pell grants", "count"),
        ("PGRNT_P", "Percent of full-time first-time undergraduates awarded Pell grants", "percent"),
        ("PGRNT_T", "Total amount of Pell grant aid awarded to full-time first-time undergraduates", "usd"),
        ("PGRNT_A", "Average amount of Pell grant aid awarded to full-time first-time undergraduates", "usd"),
    ],
    "federalGrant": [
        ("FGRNT_N", "Number of full-time first-time undergraduates awarded federal grant aid", "count"),
        ("FGRNT_P", "Percent of full-time first-time undergraduates awarded federal grant aid", "percent"),
        ("FGRNT_T", "Total amount of federal grant aid awarded to full-time first-time undergraduates", "usd"),
        ("FGRNT_A", "Average amount of federal grant aid awarded to full-time first-time undergraduates", "usd"),
    ],
    "anyAid": [
        ("ANYAIDN", "Number of full-time first-time undergraduates awarded any financial aid", "count"),
        ("ANYAIDP", "Percent of full-time first-time undergraduates awarded any financial aid", "percent"),
    ],
}

SFA_ACADEMIC_YEAR = "2023-24"


def imputation_flag(row, field):
    """Return the IPEDS imputation flag (X-prefixed column) for a field."""
    return (row.get("X" + field) or "").strip()


def _is_int(number):
    return float(number).is_integer()


def parse_cell(row, field, title, unit, classify):
    """Parse one IPEDS cell into an explicit-state item.

    `classify` is item 98's `classify_raw` (returns (state, number)); blank
    cells are 'missing' and a literal 0 is 'zero'.  The IPEDS imputation flag
    is preserved so 'R' (reported) vs 'Z' (implied zero) vs imputation codes
    remain distinguishable, and percentages are kept on the 0-100 scale as
    published (IPEDS percentages are not fractions).
    """
    raw = (row.get(field) or "").strip()
    state, number = classify(raw)
    item = {
        "field": field, "title": title, "unit": unit,
        "raw": raw, "status": state, "value": None,
        "imputationFlag": imputation_flag(row, field) or None,
    }
    if state not in ("value", "zero"):
        return item
    if unit == "count" and not _is_int(number):
        item["status"] = "invalid"
        return item
    item["value"] = int(number) if unit == "count" else number
    return item


def load_csv_by_unit(path):
    import csv
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return {row["UNITID"].strip(): row for row in csv.DictReader(fh)}


def read_mapping(path):
    import json
    return json.loads(Path(path).read_text(encoding="utf-8"))["mapping"]
