"""Validated school roster and locale selection."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import FIXED_QIDS, PRIORITY_QIDS

QID_RE = re.compile(r"^Q[1-9][0-9]*$")

# ISO-3166 alpha-2 country -> Wikipedia primary language, used only when no
# operator override exists. This is a conservative default; missing primary
# pages degrade to a recorded gap instead of a guess.
COUNTRY_LANG = {
    "CN": "zh",
    "HK": "zh",
    "TW": "zh",
    "MO": "zh",
    "JP": "ja",
    "DE": "de",
    "AT": "de",
    "CH": "de",
    "NL": "nl",
    "GB": "en",
    "US": "en",
    "SG": "en",
    "AU": "en",
    "CA": "en",
}


class RosterError(ValueError):
    pass


@dataclass
class Roster:
    release: str
    schema_version: str
    universities: dict[str, dict]
    eligible: set[str]
    primary_lang: dict[str, str] = field(default_factory=dict)

    def name(self, qid: str, lang: str = "zh") -> str | None:
        row = self.universities.get(qid)
        if not row:
            return None
        names = row.get("names") or {}
        return names.get(lang) or names.get("en")

    def country(self, qid: str) -> str | None:
        row = self.universities.get(qid) or {}
        return row.get("countryCode")

    def primary_language(self, qid: str, override: dict[str, str] | None = None) -> str:
        if override and qid in override:
            return override[qid]
        cc = self.country(qid)
        return COUNTRY_LANG.get((cc or "").upper(), "en")


def build_batch_plan(
    roster: "Roster",
    *,
    overrides: dict[str, str] | None = None,
    fixed_qids: list[str] | None = None,
    priority_qids: list[str] | None = None,
) -> dict:
    """Deterministic full-roster scheduling plan (no network/model calls).

    Eligible QIDs are emitted in ranking order; this proves no eligible school
    is omitted or scheduled twice before any expensive generation starts.
    """
    fixed = set(fixed_qids or [])
    priority = set(priority_qids or [])
    items = []
    lang_counts: dict[str, int] = {}
    for qid, row in roster.universities.items():
        if qid not in roster.eligible:
            continue
        lang = roster.primary_language(qid, overrides)
        lang_counts[lang] = lang_counts.get(lang, 0) + 1
        items.append(
            {
                "qid": qid,
                "primary_language": lang,
                "countryCode": row.get("countryCode"),
                "name_zh": roster.name(qid, "zh"),
                "name_en": roster.name(qid, "en"),
                "fixed_batch": qid in fixed,
                "priority": qid in priority,
            }
        )
    qids = [i["qid"] for i in items]
    if len(qids) != len(set(qids)):
        raise RosterError("duplicate eligible QID in batch plan")
    return {
        "schemaVersion": "school-profile-batch-plan-v1",
        "release": roster.release,
        "eligible_total": len(items),
        "excluded_total": len(roster.universities) - len(items),
        "primary_language_counts": dict(sorted(lang_counts.items())),
        "fixed_qids": [q for q in (fixed_qids or []) if q in set(qids)],
        "priority_qids": [q for q in (priority_qids or []) if q in set(qids)],
        "items": items,
    }


def load_ranking(path: str | Path) -> Roster:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("universities"), list):
        raise RosterError("ranking.json missing universities array")
    release = data.get("release")
    if not isinstance(release, str) or not release:
        raise RosterError("ranking.json missing release")
    universities: dict[str, dict] = {}
    eligible: set[str] = set()
    for row in data["universities"]:
        qid = row.get("id") or row.get("qid")
        if not isinstance(qid, str) or not QID_RE.fullmatch(qid):
            continue
        if qid in universities:
            raise RosterError(f"duplicate QID in ranking: {qid}")
        universities[qid] = row
        status = (row.get("eligibility") or {}).get("status")
        if status == "eligible":
            eligible.add(qid)
    return Roster(
        release=release,
        schema_version=str(data.get("schemaVersion") or ""),
        universities=universities,
        eligible=eligible,
    )


def reconcile_fixed_batch(roster: Roster, qids: list[str] | None = None) -> dict:
    """Check the ACCEPTANCE fixed list against the sealed eligible roster.

    Returns a serializable report. Name/QID contradictions (e.g. the spec
    calling Q13371 "Tsinghua" while the sealed roster says Harvard) are
    surfaced as ``mismatches``; the caller decides, nothing is rewritten.
    """
    qids = list(qids or FIXED_QIDS)
    rows = []
    missing, ineligible = [], []
    for qid in qids:
        row = roster.universities.get(qid)
        if row is None:
            missing.append(qid)
            rows.append({"qid": qid, "in_ranking": False, "eligible": False})
            continue
        status = (row.get("eligibility") or {}).get("status")
        item = {
            "qid": qid,
            "in_ranking": True,
            "eligible": status == "eligible",
            "eligibility_status": status,
            "name_zh": roster.name(qid, "zh"),
            "name_en": roster.name(qid, "en"),
            "country": roster.country(qid),
            "primary_language_default": roster.primary_language(qid),
        }
        rows.append(item)
        if status != "eligible":
            ineligible.append(qid)

    # ACCEPTANCE prose priority names vs fixed QID order.
    expected_priority = {
        "Q16955": ("清华大学", "Tsinghua University"),
        "Q49088": ("哥伦比亚大学", "Columbia University"),
        "Q336264": ("京都大学", "Kyoto University"),
    }
    mismatches = []
    for qid, (zh, en) in expected_priority.items():
        actual_zh, actual_en = roster.name(qid, "zh"), roster.name(qid, "en")
        if actual_zh and zh not in actual_zh:
            mismatches.append({"qid": qid, "expected_zh": zh, "actual_zh": actual_zh})
        if actual_en and en.lower() not in actual_en.lower():
            mismatches.append({"qid": qid, "expected_en": en, "actual_en": actual_en})

    # The first three QIDs in the spec are not the three prose priority schools.
    first3 = qids[:3]
    if first3 != PRIORITY_QIDS:
        prose_names = [roster.name(q) for q in PRIORITY_QIDS]
        mismatches.append(
            {
                "code": "SPEC_FIRST3_VS_PRIORITY_NAMES",
                "fixed_first3_qids": first3,
                "fixed_first3_names": [roster.name(q) for q in first3],
                "prose_priority_qids": PRIORITY_QIDS,
                "prose_priority_names": prose_names,
                "note": "ACCEPTANCE lists Q13371/Q49088/Q34433 first but says prioritize "
                "Tsinghua/Columbia/Kyoto; Q13371=Harvard, Q34433=Oxford, "
                "Tsinghua=Q16955, Kyoto=Q336264. All six are in the fixed 12; "
                "execution uses the prose priority QIDs and keeps all 12.",
            }
        )

    return {
        "release": roster.release,
        "fixed_count": len(qids),
        "rows": rows,
        "missing_from_ranking": missing,
        "not_eligible": ineligible,
        "mismatches": mismatches,
        "priority_qids": PRIORITY_QIDS,
    }


def reconcile_site_manifest(roster: Roster, manifest_path: str | Path | None) -> dict:
    """Compare roster QIDs with the latest exported website manifest.

    The site catalog is read-only. A missing manifest is reported as a gap,
    never treated as an empty site.
    """
    if not manifest_path:
        return {"site_manifest": None, "status": "not_provided"}
    path = Path(manifest_path)
    if not path.is_file():
        return {"site_manifest": str(path), "status": "missing"}
    manifest = json.loads(path.read_text(encoding="utf-8"))
    site_ids = {q for q in (manifest.get("universityIds") or []) if isinstance(q, str)}
    manifest_format = "universityIds"
    if not site_ids and isinstance(manifest.get("files"), list):
        # Current data manifests enumerate per-university JSON files:
        # {"path": "/data/<release>/universities/Q13371.json", ...}.
        for item in manifest["files"]:
            if not isinstance(item, dict):
                continue
            match = re.search(r"/universities/(Q[1-9][0-9]*)\.json$", str(item.get("path", "")))
            if match:
                site_ids.add(match.group(1))
        manifest_format = "files.universities"
    eligible = roster.eligible
    result = {
        "site_manifest": str(path),
        "status": "ok",
        "manifest_format": manifest_format,
        "manifest_release": manifest.get("release"),
        "declared_university_count": manifest.get("universityCount"),
        "site_count": len(site_ids),
        "eligible_count": len(eligible),
        "eligible_not_on_site": sorted(eligible - site_ids),
        "site_not_eligible": sorted(q for q in site_ids if q not in eligible),
        "fixed_batch_on_site": {q: (q in site_ids) for q in FIXED_QIDS},
    }
    if manifest.get("universityCount") is not None and manifest["universityCount"] != len(site_ids):
        result["count_warning"] = (
            f"universityCount={manifest['universityCount']} but parsed {len(site_ids)} QIDs"
        )
    return result
