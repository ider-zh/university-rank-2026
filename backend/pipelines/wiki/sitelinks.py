"""Sitelink parsing and deterministic, evidence-backed primary-language choice.

The sitelink filter and revision-binding ideas follow 229 UniDataPipeline
(src/wikidata_research/candidates.py and wikipedia.py) rather than re-inventing
them, but the primary-language decision here is a deterministic policy with a
recorded reason, not an untraceable model preference.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

EXCLUDED_SITES = {
    "commons", "species", "meta", "mediawiki", "wikidata", "incubator",
    "foundation", "outreach", "sources", "test", "test2", "nostalgia",
}

# Indicative Wikidata language-item -> ISO 639-1 map for P37 claims.
OFFICIAL_LANG_QID_TO_CODE = {
    "Q1860": "en",  # English
    "Q7850": "zh",  # Chinese
    "Q188": "de",   # German
    "Q150": "fr",   # French
    "Q1321": "es",  # Spanish
    "Q5287": "ja",  # Japanese
    "Q7738": "ru",  # Russian
    "Q9176": "ko",  # Korean
}

# Country -> preferred language when P37 is absent.
COUNTRY_QID_TO_CODE = {
    "Q145": "zh", "Q183": "de", "Q142": "fr", "Q392": "ja",
    "Q17": "ja", "Q30": "en", "Q155": "es", "Q159": "ru", "Q884": "ko",
}

LANG_RE = re.compile(r"^[a-z][a-z0-9-]{0,19}$")


def wikipedia_sitelinks(entity: dict) -> dict[str, str]:
    result: dict[str, str] = {}
    for site, item in entity.get("sitelinks", {}).items():
        if not site.endswith("wiki") or not isinstance(item, dict):
            continue
        language = site[:-4].replace("_", "-")
        if language in EXCLUDED_SITES or not LANG_RE.fullmatch(language):
            continue
        title = item.get("title")
        if isinstance(title, str) and title.strip():
            result[language] = title.strip()
    return result


@dataclass
class Selection:
    qid: str
    en_sitelink: str | None
    primary_language: str | None
    supplemental_languages: list[str] = field(default_factory=list)
    reason: str = ""
    evidence: list[str] = field(default_factory=list)
    redirects: list[str] = field(default_factory=list)
    deduped: list[str] = field(default_factory=list)
    status: str = "resolved"

    def to_json(self, version: str) -> dict:
        return {
            "contract_version": version,
            "qid": self.qid,
            "en_sitelink": self.en_sitelink,
            "primary_language": self.primary_language,
            "supplemental_languages": self.supplemental_languages,
            "reason": self.reason,
            "evidence": self.evidence,
            "redirects": self.redirects,
            "deduped": self.deduped,
            "status": self.status,
        }


def _claim_codes(entity: dict, prop: str, mapping: dict[str, str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for claim in entity.get("claims", {}).get(prop, []) or []:
        snak = claim.get("mainsnak", {})
        if snak.get("snaktype") != "value":
            continue
        value = (snak.get("datavalue") or {}).get("value") or {}
        code = mapping.get(value.get("id"))
        if code:
            pairs.append((code, str(claim.get("id") or f"{prop}:{code}")))
    return pairs


def choose_primary(
    qid: str,
    entity: dict,
    policy: dict,
    forced_language: str | None = None,
    forced_reason: str | None = None,
) -> tuple[Selection, list[dict]]:
    """Return (selection, errors). Errors isolate; they never invent a choice."""
    links = wikipedia_sitelinks(entity)
    en_link = links.get("en")
    errors: list[dict] = []
    priority = list(policy.get("fixed_priority") or [])

    def err(code: str, detail: str, scope: str = "sitelink") -> dict:
        return {"code": code, "qid": qid, "scope": scope, "detail": detail, "action": "isolate"}

    if not en_link and not (forced_language and forced_language in links):
        errors.append(err("MISSING_EN_SITELINK", f"{qid} has no English Wikipedia sitelink"))

    if forced_language:
        if forced_language not in links:
            errors.append(
                err("AMBIGUOUS_PRIMARY_LANGUAGE",
                    f"forced language {forced_language!r} has no sitelink for {qid}")
            )
            return Selection(qid, en_link, None, status="isolated",
                             reason="operator override has no sitelink"), errors
        selection = Selection(
            qid=qid,
            en_sitelink=en_link,
            primary_language=forced_language,
            reason=forced_reason or "operator override",
            evidence=["operator_override"],
        )
        if forced_language == "en":
            selection.deduped.append("en")
        return selection, errors

    candidates: list[tuple[str, str, str]] = []
    for code, statement_id in _claim_codes(entity, "P37", OFFICIAL_LANG_QID_TO_CODE):
        if code in links:
            candidates.append((code, statement_id, "official_language_claim"))
    for code, statement_id in _claim_codes(entity, "P17", COUNTRY_QID_TO_CODE):
        if code in links and not any(c[0] == code for c in candidates):
            candidates.append((code, statement_id, "country_language_fallback"))

    seen: set[str] = set()
    unique: list[tuple[str, str, str]] = []
    for item in candidates:
        if item[0] not in seen:
            seen.add(item[0])
            unique.append(item)

    primary: str | None = None
    if unique:
        rank = {code: index for index, code in enumerate(priority)}
        unique.sort(key=lambda item: (rank.get(item[0], len(priority)), item[0]))
        best_rank = rank.get(unique[0][0], len(priority))
        tied = [item for item in unique if rank.get(item[0], len(priority)) == best_rank]
        if len(tied) > 1 and best_rank == len(priority):
            errors.append(
                err("AMBIGUOUS_PRIMARY_LANGUAGE",
                    f"{qid} has equally ranked language claims: {sorted(i[0] for i in tied)}")
            )
            return Selection(qid, en_link, None, status="isolated",
                             reason="equally ranked language claims"), errors
        best = unique[0]
        primary = best[0]
        evidence = [item[1] for item in unique if item[0] == primary]
        reason = f"{best[2]}: {primary} chosen from available sitelinks"
    elif "zh" in links:
        primary = "zh"
        evidence = ["zh_sitelink"]
        reason = "zh sitelink available and no official-language or country-language claim matched"
    else:
        for code in priority:
            if code in links:
                primary = code
                evidence = ["fixed_priority"]
                reason = f"fixed_priority fallback selected {code}"
                break

    if primary is None:
        errors.append(err("NO_PRIMARY_SITELINK", f"{qid} has no usable primary-language sitelink"))
        return Selection(qid, en_link, None, status="isolated",
                         reason="no primary language from evidence or fallback"), errors

    selection = Selection(
        qid=qid,
        en_sitelink=en_link,
        primary_language=primary,
        reason=reason,
        evidence=evidence,
    )
    if primary == "en":
        selection.deduped.append("en")
    return selection, errors
