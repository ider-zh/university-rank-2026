"""Pure parsing rules for the US-EDU admissions batch (item 118).

Dependency-free (standard library only) so the same rules are used by the
importer, the offline validator and the tests.  Reuses the value-state
classifier from item 98's `us_edu_update_lib` (zero / missing / suppressed /
invalid are kept distinct) and the IPEDS imputation-flag convention from
item 105's `us_edu_ipeds_lib` (a reported value is never confused with an
imputed or implied-zero value).

Sources (official, 2024-25 provisional release matching item 105):
- Scorecard MRC  : Most-Recent-Cohorts-Institution (2026-11-02 release);
                   institution-level admission rates, SAT/ACT scores,
                   graduation rates, retention, net price, tuition, cost.
                   MRC does not publish a per-metric observation year, so the
                   observation year is marked unknown (never back-filled).
- IPEDS ADM2024  : applicants / admissions / enrolled counts, SAT/ACT score
                   percentiles (new SAT ERW + Math, ACT composite), SAT/ACT
                   submission rates (Fall 2024).
- IPEDS GR2024   : graduation cohort counts (adjusted cohort = entering cohort,
                   completers within 150% = graduating cohort).
- IPEDS EF2024D  : full-time/part-time retention rates (Fall 2024).

Calibre facts verified against the raw files (see import audit):
- Scorecard MRC ``SATVR25/75`` == IPEDS ADM2024 ``SATVR25/75`` == NEW SAT
  Evidence-Based Reading and Writing (200-800).  ``SATMT25/75`` == NEW SAT
  Math.  ``ACTCMMID`` (MRC) == ``ACTCM50`` (IPEDS).  These are cross-comparable.
- Scorecard MRC ``SATWR25/75`` are the legacy OLD SAT Writing section
  (200-800, discontinued 2016) and have no current IPEDS counterpart; they are
  exported with an explicit ``legacy`` calibre tag and never merged with the
  new-SAT ERW scores.
- Scorecard ``SAT_AVG`` is the NEW SAT total (1600 scale).
"""

from pathlib import Path

PARSER_VERSION = "us-edu-admissions-1.0"

# Value-state sentinels (reused from item 98's classifier).
_SUPPRESSED = {"privacysuppressed", "privacy suppressed", "suppressed"}
_MISSING = {"", "na", "n/a", "null", ".", "nan", "none"}

# Metric spec: name -> dict(field, source, unit, kind, cohort, caliber, title).
# kind: "rate" = Scorecard fraction in [0,1] (standardized to percent),
#       "percent" = already 0-100, "count" = integer headcount,
#       "usd" = dollars, "score" = integer test score.
# caliber: the cohort/population label that must never be cross-substituted.
METRICS = {
    # ---- admissions (rates from Scorecard, counts from IPEDS ADM) ----
    "admit_rate": dict(field="ADM_RATE", source="scorecard_mrc", unit="percent",
                       kind="rate", cohort="first-time-degree-certificate-seeking",
                       caliber="Scorecard admission rate (admitted / applicants)"),
    "admit_rate_all": dict(field="ADM_RATE_ALL", source="scorecard_mrc", unit="percent",
                           kind="rate", cohort="first-time-degree-certificate-seeking",
                           caliber="Scorecard admission rate, all students"),
    "applicants": dict(field="APPLCN", source="ipeds_adm", unit="count",
                       kind="count", cohort="first-time-degree-certificate-seeking",
                       caliber="IPEDS ADM applicants total (Fall 2024)"),
    "admissions": dict(field="ADMSSN", source="ipeds_adm", unit="count",
                       kind="count", cohort="first-time-degree-certificate-seeking",
                       caliber="IPEDS ADM admissions total (Fall 2024)"),
    "enrolled_total": dict(field="ENRLT", source="ipeds_adm", unit="count",
                           kind="count", cohort="first-time-degree-certificate-seeking",
                           caliber="IPEDS ADM enrolled total (Fall 2024)"),
    "enrolled_fulltime": dict(field="ENRLFT", source="ipeds_adm", unit="count",
                              kind="count", cohort="first-time-degree-certificate-seeking",
                              caliber="IPEDS ADM enrolled full-time total (Fall 2024)"),
    "enrolled_parttime": dict(field="ENRLPT", source="ipeds_adm", unit="count",
                              kind="count", cohort="first-time-degree-certificate-seeking",
                              caliber="IPEDS ADM enrolled part-time total (Fall 2024)"),
    # ---- standardized test scores ----
    "sat_avg": dict(field="SAT_AVG", source="scorecard_mrc", unit="score",
                    kind="score", cohort="first-time-degree-certificate-seeking",
                    caliber="NEW SAT total average (1600 scale)"),
    "sat_erw_25": dict(field="SATVR25", source="scorecard_mrc", unit="score",
                       kind="score", cohort="first-time-degree-certificate-seeking",
                       caliber="NEW SAT Evidence-Based Reading and Writing 25th pct (200-800; == IPEDS ADM SATVR25)"),
    "sat_erw_75": dict(field="SATVR75", source="scorecard_mrc", unit="score",
                       kind="score", cohort="first-time-degree-certificate-seeking",
                       caliber="NEW SAT Evidence-Based Reading and Writing 75th pct (200-800; == IPEDS ADM SATVR75)"),
    "sat_math_25": dict(field="SATMT25", source="scorecard_mrc", unit="score",
                        kind="score", cohort="first-time-degree-certificate-seeking",
                        caliber="NEW SAT Math 25th pct (200-800; == IPEDS ADM SATMT25)"),
    "sat_math_75": dict(field="SATMT75", source="scorecard_mrc", unit="score",
                        kind="score", cohort="first-time-degree-certificate-seeking",
                        caliber="NEW SAT Math 75th pct (200-800; == IPEDS ADM SATMT75)"),
    "sat_writing_25": dict(field="SATWR25", source="scorecard_mrc", unit="score",
                           kind="score", cohort="first-time-degree-certificate-seeking",
                           caliber="LEGACY old-SAT Writing 25th pct (200-800, discontinued 2016; no current IPEDS counterpart)"),
    "sat_writing_75": dict(field="SATWR75", source="scorecard_mrc", unit="score",
                           kind="score", cohort="first-time-degree-certificate-seeking",
                           caliber="LEGACY old-SAT Writing 75th pct (200-800, discontinued 2016; no current IPEDS counterpart)"),
    "act_composite_median": dict(field="ACTCMMID", source="scorecard_mrc", unit="score",
                                 kind="score", cohort="first-time-degree-certificate-seeking",
                                 caliber="ACT composite median (== IPEDS ADM ACTCM50)"),
    "act_composite_25": dict(field="ACTCM25", source="scorecard_mrc", unit="score",
                             kind="score", cohort="first-time-degree-certificate-seeking",
                             caliber="ACT composite 25th pct (== IPEDS ADM ACTCM25)"),
    "act_composite_75": dict(field="ACTCM75", source="scorecard_mrc", unit="score",
                             kind="score", cohort="first-time-degree-certificate-seeking",
                             caliber="ACT composite 75th pct (== IPEDS ADM ACTCM75)"),
    "sat_submit_pct": dict(field="SATPCT", source="ipeds_adm", unit="percent",
                           kind="percent", cohort="first-time-degree-certificate-seeking",
                           caliber="IPEDS ADM percent submitting SAT (Fall 2024)"),
    "act_submit_pct": dict(field="ACTPCT", source="ipeds_adm", unit="percent",
                           kind="percent", cohort="first-time-degree-certificate-seeking",
                           caliber="IPEDS ADM percent submitting ACT (Fall 2024)"),
    # ---- graduation rates (Scorecard rates + IPEDS cohort counts) ----
    "grad_rate_150_4yr": dict(field="C150_4", source="scorecard_mrc", unit="percent",
                              kind="rate", cohort="4-year entering cohort",
                              caliber="Scorecard completion within 150% time, 4-year institutions (6-year rate)"),
    "grad_rate_150_lt4yr": dict(field="C150_L4", source="scorecard_mrc", unit="percent",
                                kind="rate", cohort="<4-year entering cohort",
                                caliber="Scorecard completion within 150% time, less-than-4-year institutions"),
    "grad_rate_200_4yr": dict(field="C200_4", source="scorecard_mrc", unit="percent",
                              kind="rate", cohort="4-year entering cohort",
                              caliber="Scorecard completion within 200% time, 4-year institutions (8-year rate)"),
    "grad_rate_200_lt4yr": dict(field="C200_L4", source="scorecard_mrc", unit="percent",
                                kind="rate", cohort="<4-year entering cohort",
                                caliber="Scorecard completion within 200% time, less-than-4-year institutions"),
    "grad_cohort_150": dict(field="D150_4", source="scorecard_mrc", unit="count",
                            kind="count", cohort="4-year entering cohort",
                            caliber="Scorecard denominator of the 150% completion rate (entering cohort)"),
    "grad_cohort_ipeds": dict(field="GRTOTLT", source="ipeds_gr", unit="count",
                              kind="count", cohort="adjusted entering cohort (4yr or 2yr)",
                              caliber="IPEDS GR adjusted cohort (GRTYPE 2/29) = entering cohort denominator"),
    "grad_completers_150_ipeds": dict(field="GRTOTLT", source="ipeds_gr", unit="count",
                                      kind="count", cohort="completers within 150% (4yr or 2yr)",
                                      caliber="IPEDS GR completers within 150% (GRTYPE 3/30) = graduating cohort numerator"),
    # ---- net price and cost ----
    "net_price_pub": dict(field="NPT4_PUB", source="scorecard_mrc", unit="usd",
                          kind="usd", cohort="public, full-time first-time, Title IV",
                          caliber="Scorecard average net price, public institutions"),
    "net_price_priv": dict(field="NPT4_PRIV", source="scorecard_mrc", unit="usd",
                           kind="usd", cohort="private, full-time first-time, Title IV",
                           caliber="Scorecard average net price, private institutions"),
    "net_price_pub_0_30k": dict(field="NPT41_PUB", source="scorecard_mrc", unit="usd",
                                kind="usd", cohort="public, income $0-30,000",
                                caliber="Scorecard net price by income band $0-30k, public"),
    "net_price_pub_30_48k": dict(field="NPT42_PUB", source="scorecard_mrc", unit="usd",
                                 kind="usd", cohort="public, income $30,001-48,000",
                                 caliber="Scorecard net price by income band $30-48k, public"),
    "net_price_pub_48_75k": dict(field="NPT43_PUB", source="scorecard_mrc", unit="usd",
                                 kind="usd", cohort="public, income $48,001-75,000",
                                 caliber="Scorecard net price by income band $48-75k, public"),
    "net_price_pub_75_110k": dict(field="NPT44_PUB", source="scorecard_mrc", unit="usd",
                                  kind="usd", cohort="public, income $75,001-110,000",
                                  caliber="Scorecard net price by income band $75-110k, public"),
    "net_price_pub_110k_plus": dict(field="NPT45_PUB", source="scorecard_mrc", unit="usd",
                                    kind="usd", cohort="public, income $110,001+",
                                    caliber="Scorecard net price by income band $110k+, public"),
    "net_price_priv_0_30k": dict(field="NPT41_PRIV", source="scorecard_mrc", unit="usd",
                                 kind="usd", cohort="private, income $0-30,000",
                                 caliber="Scorecard net price by income band $0-30k, private"),
    "net_price_priv_30_48k": dict(field="NPT42_PRIV", source="scorecard_mrc", unit="usd",
                                  kind="usd", cohort="private, income $30,001-48,000",
                                  caliber="Scorecard net price by income band $30-48k, private"),
    "net_price_priv_48_75k": dict(field="NPT43_PRIV", source="scorecard_mrc", unit="usd",
                                  kind="usd", cohort="private, income $48,001-75,000",
                                  caliber="Scorecard net price by income band $48-75k, private"),
    "net_price_priv_75_110k": dict(field="NPT44_PRIV", source="scorecard_mrc", unit="usd",
                                   kind="usd", cohort="private, income $75,001-110,000",
                                   caliber="Scorecard net price by income band $75-110k, private"),
    "net_price_priv_110k_plus": dict(field="NPT45_PRIV", source="scorecard_mrc", unit="usd",
                                     kind="usd", cohort="private, income $110,001+",
                                     caliber="Scorecard net price by income band $110k+, private"),
    "tuition_in_state": dict(field="TUITIONFEE_IN", source="scorecard_mrc", unit="usd",
                             kind="usd", cohort="in-state, academic year",
                             caliber="Scorecard in-state tuition and fees"),
    "tuition_out_state": dict(field="TUITIONFEE_OUT", source="scorecard_mrc", unit="usd",
                              kind="usd", cohort="out-of-state, academic year",
                              caliber="Scorecard out-of-state tuition and fees"),
    "cost_of_attendance": dict(field="COSTT4_A", source="scorecard_mrc", unit="usd",
                               kind="usd", cohort="full-time first-time, academic year",
                               caliber="Scorecard total cost of attendance (academic year)"),
    "books_supplies": dict(field="BOOKSUPPLY", source="scorecard_mrc", unit="usd",
                           kind="usd", cohort="academic year",
                           caliber="Scorecard books and supplies"),
    "room_board_on": dict(field="ROOMBOARD_ON", source="scorecard_mrc", unit="usd",
                          kind="usd", cohort="on-campus, academic year",
                          caliber="Scorecard room and board, on-campus"),
    "room_board_off": dict(field="ROOMBOARD_OFF", source="scorecard_mrc", unit="usd",
                           kind="usd", cohort="off-campus (with family), academic year",
                           caliber="Scorecard room and board, off-campus (with family)"),
    # ---- retention ----
    "retention_fulltime_4yr": dict(field="RET_FT4", source="scorecard_mrc", unit="percent",
                                   kind="rate", cohort="full-time, 4-year institutions",
                                   caliber="Scorecard full-time retention rate, 4-year"),
    "retention_fulltime_lt4yr": dict(field="RET_FTL4", source="scorecard_mrc", unit="percent",
                                     kind="rate", cohort="full-time, <4-year institutions",
                                     caliber="Scorecard full-time retention rate, less-than-4-year"),
    "retention_parttime_4yr": dict(field="RET_PT4", source="scorecard_mrc", unit="percent",
                                   kind="rate", cohort="part-time, 4-year institutions",
                                   caliber="Scorecard part-time retention rate, 4-year"),
    "retention_parttime_lt4yr": dict(field="RET_PTL4", source="scorecard_mrc", unit="percent",
                                     kind="rate", cohort="part-time, <4-year institutions",
                                     caliber="Scorecard part-time retention rate, less-than-4-year"),
    "retention_fulltime_ipeds": dict(field="RET_PCF", source="ipeds_ef", unit="percent",
                                     kind="percent", cohort="full-time fall cohort",
                                     caliber="IPEDS EF full-time retention rate (Fall 2024)"),
    "retention_parttime_ipeds": dict(field="RET_PCP", source="ipeds_ef", unit="percent",
                                     kind="percent", cohort="part-time fall cohort",
                                     caliber="IPEDS EF part-time retention rate (Fall 2024)"),
}

# Context/stratification fields (not metrics; stored on each institution).
CONTEXT = {
    "control": ("CONTROL", "scorecard_mrc"),
    "iclevel": ("ICLEVEL", "scorecard_mrc"),
    "undergrad_enrollment": ("UGDS", "scorecard_mrc"),
    "net_price_cohort_pub": ("NUM4_PUB", "scorecard_mrc"),
    "net_price_cohort_priv": ("NUM4_PRIV", "scorecard_mrc"),
}

# Source file labels -> on-disk location and release description.
SOURCE_LABELS = {
    "scorecard_mrc": "Most-Recent-Cohorts-Institution_20261102.csv",
    "ipeds_adm": "adm2024.csv",
    "ipeds_gr": "gr2024.csv",
    "ipeds_ef": "ef2024d.csv",
}


def classify_raw(raw):
    """(state, number) with zero/missing/suppressed/invalid kept distinct."""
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
    if number != number or number in (float("inf"), float("-inf")) or number < 0:
        return ("invalid", None)
    return ("zero" if number == 0 else "value", number)


def imputation_flag(row, field):
    """Return the IPEDS imputation flag (X-prefixed column) for a field."""
    return (row.get("X" + field) or "").strip() or None


def standardize(value, kind, raw_value):
    """Return the standardized numeric value for a kind.

    Scorecard rates are fractions in [0,1]; a fraction >1 is not a valid rate
    and is treated as invalid by the caller.  IPEDS percents are already on the
    0-100 scale.  counts and scores are integer-preserving.
    """
    if kind == "rate":
        if value > 1:
            return None
        return round(value * 100, 4)
    if kind in ("count", "score"):
        if not float(value).is_integer():
            return None
        return int(value)
    return value  # percent, usd


def parse_metric(row, name, classify=classify_raw):
    """Parse one metric cell into an explicit-state item.

    ``row`` is the source row for that institution (a dict).  The item keeps
    raw, status, standardized value, unit, cohort/caliber label, and the IPEDS
    imputation flag when the source row carries one.
    """
    spec = METRICS[name]
    field = spec["field"]
    raw = (row.get(field) or "").strip() if row is not None else ""
    state, number = classify(raw)
    item = {
        "metric": name,
        "field": field,
        "source": spec["source"],
        "unit": spec["unit"],
        "cohort": spec["cohort"],
        "caliber": spec["caliber"],
        "raw": raw,
        "status": state,
        "value": None,
        "imputationFlag": None,
    }
    if spec["source"] in ("ipeds_adm", "ipeds_gr", "ipeds_ef") and row is not None:
        item["imputationFlag"] = imputation_flag(row, field)
    if state not in ("value", "zero"):
        return item
    std = standardize(number, spec["kind"], raw)
    if std is None:
        item["status"] = "invalid"
        return item
    item["value"] = std
    return item


def read_mapping(path):
    import json
    return json.loads(Path(path).read_text(encoding="utf-8"))["mapping"]


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
