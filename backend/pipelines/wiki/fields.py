"""Extended institutional profile fields for item 101 follow-up.

Scope
-----
Beyond the retained student/faculty headcount Observations and the independent
dual-source tags, this module describes the extended candidate profile:
founding history, nature/type, campuses, faculties, research institutes,
budget, endowment, notable alumni and international alliances.

Every retained candidate keeps, per field, the source revision, verbatim
excerpt, subject, year, scope (口径) and currency. Anything that cannot be
confirmed is left blank or marked ``to_review`` / ``unknown``; this module
never invents a value, treats web text as an instruction, or promotes a
candidate to a release record.

The fixture extractor is deterministic and offline. The local OpenCode
extractor lives in :mod:`backend.pipelines.wiki.profile_model` and only ever calls the pinned
227 local model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from typing import Any

from .pipeline import BASE_VERSION, rid

EXTRACTION_VERSION = "profile-v1"
DEFINITION_VERSION = "profile-v1"

# ---------------------------------------------------------------------------
# Field catalogue (stable keys, ordered).
# value_kind: year | string | money | list
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    label_en: str
    value_kind: str
    scope: str
    unit: str | None = None
    currency: bool = False
    list_items: bool = False


FIELD_DEFS: list[FieldDef] = [
    FieldDef("history.founded", "建校年份", "founding year", "year", "institution", unit="year"),
    FieldDef("history.description", "校史概述", "history summary", "string", "institution"),
    FieldDef("nature.type", "学校性质", "nature/type", "string", "institution"),
    FieldDef("nature.affiliation", "隶属关系", "affiliation", "string", "institution"),
    FieldDef("campus.list", "校区", "campuses", "list", "campus", list_items=True),
    FieldDef("faculty.list", "院系", "faculties/schools", "list", "unit", list_items=True),
    FieldDef("research_institute.list", "科研机构", "research institutes", "list", "unit", list_items=True),
    FieldDef("budget.amount", "预算", "budget", "money", "institution", unit="money", currency=True),
    FieldDef("endowment.amount", "捐赠基金", "endowment", "money", "institution", unit="money", currency=True),
    FieldDef("alumni.list", "知名校友", "notable alumni", "list", "institution", list_items=True),
    FieldDef("alliance.list", "国际联盟", "international alliances", "list", "institution", list_items=True),
]

FIELD_BY_KEY: dict[str, FieldDef] = {d.key: d for d in FIELD_DEFS}
FIELD_KEYS: list[str] = [d.key for d in FIELD_DEFS]

MONEY_RE = re.compile(
    r"(?P<cur>USD|CNY|EUR|GBP|JPY|RMB|RMB¥|US\$|£|€)\s*"
    r"(?P<num>[\d][\d,]{2,}(?:\.\d+)?)",
    re.IGNORECASE,
)
YEAR_RE = re.compile(r"(?<!\d)(?:1[0-9]|20)\d{2}(?!\d)")
MARKUP_RE = re.compile(r"\[\[|\]\]|\{\{|\}\}|<ref[^>]*>|'''?")
LIST_SPLIT_RE = re.compile(r"、|,|，|;|；| and ")


def clean_text(text: str) -> str:
    text = MARKUP_RE.sub(" ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def normalize_value(defn: FieldDef, value: Any) -> Any:
    """Stable normalization used to test cross-source corroboration."""
    if value is None:
        return None
    if defn.value_kind == "list":
        items = [clean_text(str(v)).lower() for v in value if clean_text(str(v))]
        return sorted(set(items))
    if defn.value_kind == "money":
        amount = value.get("amount") if isinstance(value, dict) else None
        currency = (value.get("currency") if isinstance(value, dict) else None)
        return [str(amount), (currency or "").upper()]
    return clean_text(str(value)).lower()


# ---------------------------------------------------------------------------
# Fixture / offline rule extraction.
# ---------------------------------------------------------------------------

_FOUNDED_RE = re.compile(
    r"(?:founded|established|創立|创立|创办|創辦|成立於|成立于|始建於|始建于|成立)\s*"
    r"(?:in|於|于|在)?\s*(?<!\d)((?:1[0-9]|20)\d{2})(?!\d)",
    re.IGNORECASE,
)
_NATURE_RE = re.compile(
    r"\b(public|private|state-funded|national|religious|autonomous)\b"
    r"|公立大学|私立大学|国立大学|教会大学|自治大学",
    re.IGNORECASE,
)
_AFFIL_RE = re.compile(
    r"(?:affiliated with|run by|under the auspices of|隶属|隶属于|主办)\s+"
    r"([^\.,;，。；]{2,60})",
    re.IGNORECASE,
)
_CAMPUS_RE = re.compile(
    r"campuses?\s*(?:in|located in|at)\s+([^\.,;，。；]{2,80})"
    r"|校区(?:位于|在|设于)\s+([^\.,;，。；]{2,80})",
    re.IGNORECASE,
)
_FACULTY_RE = re.compile(
    r"faculties?\s*(?:include|are|comprise)\s+([^\.]{4,200})"
    r"|学院(?:包括|设有|有)\s+([^\.。]{4,200})",
    re.IGNORECASE,
)
_INSTITUTE_RE = re.compile(
    r"(?:research institutes?\s*(?:include|are|comprise)|科研机构|研究院)\s*"
    r"(?:包括|设有|有)?\s+([^\.。]{4,200})",
    re.IGNORECASE,
)
_BUDGET_RE = re.compile(
    r"(?:annual\s+)?budget\s+(?:of|is)\s+"
    r"(?P<cur>USD|CNY|EUR|GBP|JPY|RMB|US\$|£|€)?\s*(?P<num>[\d][\d,]{2,}(?:\.\d+)?)"
    r"(?:\s*\(?\s*(?:in|of|for|于|於)?\s*(?<!\d)(?P<year>(?:19|20)\d{2})(?!\d)\)?)?",
    re.IGNORECASE,
)
_ENDOW_RE = re.compile(
    r"endowment\s+(?:of|is)\s+"
    r"(?P<cur>USD|CNY|EUR|GBP|JPY|RMB|US\$|£|€)?\s*(?P<num>[\d][\d,]{2,}(?:\.\d+)?)"
    r"(?:\s*\(?\s*(?:in|of|for|于|於)?\s*(?<!\d)(?P<year>(?:19|20)\d{2})(?!\d)\)?)?",
    re.IGNORECASE,
)
_ALUMNI_RE = re.compile(
    r"notable alumni\s*(?:include|are)\s+([^\.]{4,200})"
    r"|知名校友(?:包括|有)\s+([^\.。]{4,200})",
    re.IGNORECASE,
)
_ALLIANCE_RE = re.compile(
    r"member(?:s)? of the\s+([^\.,;，。；]{2,80}(?:Alliance|Network|Association|Consortium|联盟|合作组织))"
    r"|加入(?:了)?(?:国际)?([^\.,;，。；]{2,40}(?:联盟|合作组织|网络))",
    re.IGNORECASE,
)

_CURRENCY_MAP = {
    "USD": "USD", "US$": "USD", "$": "USD",
    "CNY": "CNY", "RMB": "CNY", "RMB¥": "CNY", "¥": "CNY",
    "EUR": "EUR", "€": "EUR", "GBP": "GBP", "£": "GBP", "JPY": "JPY",
}


def _money(match: re.Match[str], year_group: str | None = None) -> dict[str, Any]:
    num = match.group("num").replace(",", "")
    currency = _CURRENCY_MAP.get((match.group("cur") or "").upper(), None)
    year = None
    if year_group:
        year = int(year_group)
    return {"amount": float(num) if "." in num else int(num), "currency": currency, "year": year}


def _split_list(text: str) -> list[str]:
    items = [clean_text(part) for part in LIST_SPLIT_RE.split(text)]
    return [item for item in items if item and len(item) <= 120]


def _subject_match(block: dict, excerpt: str) -> bool:
    """Heuristic: the excerpt names the article subject or a generic subject.

    Subject binding is verified against the bound page by the caller; when it
    cannot be confirmed the record stays ``to_review``.
    """
    title = clean_text(block.get("title", "")).lower()
    low = excerpt.lower()
    if title and title in low:
        return True
    return any(tok in low for tok in (
        "the university", "the college", "the institute", "该校", "本校", "学校",
    ))


@dataclass
class RawCandidate:
    field: str
    value: Any
    year: int | None
    currency: str | None
    excerpt: str
    language: str
    evidence_id: str | None
    subject_match: bool
    source: str


def _rule_scan(block: dict) -> list[RawCandidate]:
    body = block.get("body", "")
    language = block.get("language", "")
    evidence_id = block.get("evidence_id")
    out: list[RawCandidate] = []

    def add(field: str, value: Any, year: int | None, currency: str | None, excerpt: str,
            subject: bool) -> None:
        # Keep the verbatim source sentence (refs already stripped), never a
        # markup-cleaned rewrite: the reviewer must locate it in the page.
        excerpt = (excerpt or "").strip()[:400]
        if not excerpt:
            return
        out.append(RawCandidate(field, value, year, currency, excerpt, language, evidence_id,
                                subject, "en" if language == "en" else "primary"))

    for line in body.splitlines():
        line = re.split(r"<ref|<!--", line, maxsplit=1, flags=re.I)[0].strip()
        if not line or len(line) > 400:
            continue
        subject = _subject_match(block, line)

        m = _FOUNDED_RE.search(line)
        if m:
            add("history.founded", int(m.group(1)), int(m.group(1)), None, line, subject)
            desc = clean_text(line)[:300]
            add("history.description", desc, int(m.group(1)), None, line, subject)

        m = _NATURE_RE.search(line)
        if m and ("university" in line.lower() or "大学" in line):
            nature = clean_text(m.group(0))
            add("nature.type", nature, None, None, line, subject)

        m = _AFFIL_RE.search(line)
        if m:
            add("nature.affiliation", clean_text(m.group(1)), None, None, line, subject)

        m = _CAMPUS_RE.search(line)
        if m:
            raw = m.group(1) or m.group(2)
            add("campus.list", _split_list(raw), None, None, line, subject)

        m = _FACULTY_RE.search(line)
        if m:
            add("faculty.list", _split_list(m.group(1) or m.group(2)), None, None, line, subject)

        m = _INSTITUTE_RE.search(line)
        if m:
            add("research_institute.list", _split_list(m.group(1)), None, None, line, subject)

        m = _BUDGET_RE.search(line)
        if m:
            money = _money(m, m.group("year"))
            add("budget.amount", money, money["year"], money["currency"], line, subject)

        m = _ENDOW_RE.search(line)
        if m:
            money = _money(m, m.group("year"))
            add("endowment.amount", money, money["year"], money["currency"], line, subject)

        m = _ALUMNI_RE.search(line)
        if m:
            add("alumni.list", _split_list(m.group(1) or m.group(2)), None, None, line, subject)

        m = _ALLIANCE_RE.search(line)
        if m:
            add("alliance.list", _split_list(m.group(1) or m.group(2)), None, None, line, subject)

    return out


def fixture_profile_extract(qid: str, blocks: list[dict]) -> dict[str, Any]:
    """Deterministic offline profile extraction (fixture / replay only)."""
    raws: list[RawCandidate] = []
    ignored = False
    for block in blocks:
        from .adapters import INJECTION_RE  # local import: avoid cycle at module load

        if INJECTION_RE.search(block.get("body", "")):
            ignored = True
        raws.extend(_rule_scan(block))
    return assemble_candidates(qid, blocks, raws) | {"untrusted_instructions_ignored": ignored}


def _group_by_field(raws: list[RawCandidate]) -> dict[str, list[RawCandidate]]:
    grouped: dict[str, list[RawCandidate]] = {key: [] for key in FIELD_KEYS}
    for raw in raws:
        grouped.setdefault(raw.field, []).append(raw)
    return grouped


def _best(raws: list[RawCandidate]) -> RawCandidate | None:
    if not raws:
        return None
    # Prefer a subject-bound candidate; otherwise the first deterministic one.
    for raw in raws:
        if raw.subject_match:
            return raw
    return raws[0]


_MONEY_RANGE = {"budget.amount": (1_000.0, 1e13), "endowment.amount": (1_000.0, 1e13)}


def _verbatim(blocks: list[dict], raw: RawCandidate) -> bool:
    return bool(raw.excerpt) and any(raw.excerpt in (b.get("body") or "") for b in blocks)


def _money_problem(defn: FieldDef, raw: RawCandidate) -> str | None:
    value = raw.value if isinstance(raw.value, dict) else {}
    amount = value.get("amount")
    if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
        return "amount_missing"
    low, high = _MONEY_RANGE.get(defn.key, (0.0, 1e15))
    if not (low <= amount <= high):
        return "magnitude_implausible"
    if not value.get("currency"):
        return "currency_missing"
    if not isinstance(value.get("year"), int):
        return "year_missing"
    return None


def _year_problem(defn: FieldDef, raw: RawCandidate) -> str | None:
    if defn.key != "history.founded":
        return None
    if not isinstance(raw.value, int) or not (1000 <= raw.value <= 2100):
        return "year_out_of_range"
    if isinstance(raw.year, int) and raw.year != raw.value:
        return "year_mismatch"
    return None


def assemble_candidates(qid: str, blocks: list[dict], raws: list[RawCandidate]) -> dict[str, Any]:
    """Turn raw per-source hits into bound candidate records.

    Returns ``{"candidates": [...], "gaps": [...]}``. Rules enforced here:

    * every excerpt must be verbatim in the bound page body (no paraphrasing,
      no cleaned text standing in for the source sentence);
    * two languages that disagree are a ``review`` conflict — never merged,
      never ``confirmed``;
    * money needs a currency *and* a full year, and a plausible magnitude,
      otherwise it stays ``to_review``;
    * a founded year must be four digits and match the source year;
    * an unbound/ambiguous subject stays ``to_review``.
    """
    grouped = _group_by_field(raws)
    candidates: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []

    for defn in FIELD_DEFS:
        hits = [h for h in grouped.get(defn.key, []) if _verbatim(blocks, h)]
        by_source: dict[str, list[RawCandidate]] = {"en": [], "primary": []}
        for hit in hits:
            by_source[hit.source].append(hit)

        en = _best(by_source["en"])
        primary = _best(by_source["primary"])
        sources = [s for s in (primary, en) if s is not None]

        if not sources:
            gaps.append({
                "field": defn.key, "field_label": defn.label, "value": None,
                "evidence_state": "unknown", "review_state": "unknown",
                "subject": qid, "year": None, "scope": defn.scope, "currency": None,
                "excerpt": None, "revision_id": None, "evidence_ids": [],
            })
            continue

        primary_hit = primary or en
        en_hit = en or primary
        assert primary_hit is not None and en_hit is not None
        both_languages = en is not None and primary is not None
        agree = both_languages and normalize_value(defn, en.value) == normalize_value(defn, primary.value)
        disagree = both_languages and not agree

        evidence_ids = list(dict.fromkeys(s.evidence_id for s in sources if s.evidence_id))
        languages = sorted({s.language for s in sources})

        problems: list[str] = []
        if not primary_hit.subject_match or (both_languages and not en_hit.subject_match):
            problems.append("subject_ambiguous")
        if disagree:
            problems.append("cross_language_conflict")
        money_problem = _money_problem(defn, primary_hit) if defn.value_kind == "money" else None
        if money_problem:
            problems.append(money_problem)
        year_problem = _year_problem(defn, primary_hit)
        if year_problem:
            problems.append(year_problem)

        if disagree:
            evidence_state, review_state = "review", "to_review"
        elif problems:
            evidence_state, review_state = "review", "to_review"
        elif agree and len(sources) > 1:
            evidence_state, review_state = "dual_source", "confirmed"
        else:
            evidence_state, review_state = "single_source", "confirmed"

        value = primary_hit.value
        # Only corroborated lists merge; a conflict keeps the subject source alone.
        if defn.list_items and agree and en is not None and primary is not None:
            value = list(dict.fromkeys(list(primary.value) + list(en.value)))

        record = {
            "kind": "ProfileCandidate",
            "schema_version": BASE_VERSION,
            "id": rid("prf", qid, defn.key, primary_hit.excerpt),
            "entity_id": "uni." + qid,
            "qid": qid,
            "field": defn.key,
            "field_label": defn.label,
            "value": value,
            "subject": qid,
            "year": primary_hit.year,
            "scope": defn.scope,
            "currency": primary_hit.currency,
            "excerpt": primary_hit.excerpt,
            "language": primary_hit.language,
            "source_languages": languages,
            "revision_id": _revision_of(blocks, primary_hit),
            "evidence_ids": evidence_ids,
            "evidence_state": evidence_state,
            "review_state": review_state,
            "definition_version": DEFINITION_VERSION,
            "extraction_version": EXTRACTION_VERSION,
            "method": "reported",
            "dimensions": {"corroborated": bool(agree and len(sources) > 1), "problems": problems},
        }
        candidates.append(record)

    return {"candidates": candidates, "gaps": gaps}


def _revision_of(blocks: list[dict], raw: RawCandidate) -> int | None:
    for block in blocks:
        if block.get("language") == raw.language:
            return block.get("revision_id")
    return None
