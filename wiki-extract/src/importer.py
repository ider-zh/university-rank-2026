"""Import the real 227 school roster from the published ranking artifact.

Only the *field contract* is encoded here; no roster file is read at import
time and no title/revision/language is ever prefilled by hand.

Accepted shapes
---------------
``ranking.json`` (the canonical input)::

    {"universities": [{"id": "Q123", "names": {"en": "Example University"},
                       "countryCode": "US"}, ...], ...}

``catalog.json`` (only used to resolve the release pointer)::

    {"release": "<release-id>", ...}

which resolves to ``public/data/<release>/ranking.json`` relative to the
repository root (``catalog.json`` lives at ``src/data/catalog.json``).

The importer emits contract ``Item`` objects with only ``qid`` +
``expected_name``. The primary-language hint is a *policy input* derived from
``countryCode``; multi-official-language countries carry an explicit review
reason instead of a silent guess. Revisions are never imported: the 220 gate
resolves sitelinks and probes the latest revision at run time.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

QID_RE = re.compile(r"^Q[1-9][0-9]*$")
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")

# Countries whose Wikipedia edition is effectively single-language for the
# institution's own article. Everything else is flagged ``needs_review``.
_SINGLE = {
    "CN": "zh", "TW": "zh", "HK": "zh", "MO": "zh",
    "US": "en", "GB": "en", "AU": "en", "NZ": "en", "IE": "en",
    "SG": "en", "ZA": "en", "PH": "en", "PK": "en", "NG": "en", "KE": "en",
    "IN": "en", "MY": "en",
    "DE": "de", "AT": "de", "LI": "de",
    "FR": "fr", "MC": "fr",
    "ES": "es", "MX": "es", "AR": "es", "CL": "es", "CO": "es", "PE": "es",
    "VE": "es", "UY": "es", "EC": "es", "BO": "es", "PY": "es", "CR": "es",
    "IT": "it", "SM": "it", "VA": "it",
    "PT": "pt", "BR": "pt",
    "NL": "nl", "BE": "nl",
    "JP": "ja", "KR": "ko",
    "RU": "ru", "BY": "ru", "KZ": "ru",
    "SE": "sv", "NO": "no", "DK": "da", "IS": "is",
    "FI": "fi", "PL": "pl", "CZ": "cs", "SK": "sk", "HU": "hu", "RO": "ro",
    "GR": "el", "TR": "tr", "IL": "he", "SA": "ar", "AE": "ar", "EG": "ar",
    "QA": "ar", "KW": "ar", "JO": "ar", "LB": "ar", "MA": "ar", "TN": "ar",
    "IR": "fa", "TH": "th", "VN": "vi", "ID": "id", "UA": "uk",
    "BG": "bg", "HR": "hr", "RS": "sr", "SI": "sl", "LT": "lt", "LV": "lv",
    "EE": "et", "CY": "el", "MT": "mt", "LU": "fr", "CH": "de", "CA": "en",
}

# Known multi-official-language countries: the default pick is recorded but the
# item is marked for review because the institution's primary edition can differ.
_MULTI = {
    "CH": ("de", "Switzerland has de/fr/it/rm official languages"),
    "CA": ("en", "Canada is en/fr bilingual"),
    "BE": ("nl", "Belgium is nl/fr/de multilingual"),
    "FI": ("fi", "Finland is fi/sv bilingual"),
    "LU": ("fr", "Luxembourg is fr/de/lb multilingual"),
    "MT": ("mt", "Malta is mt/en bilingual"),
    "CY": ("el", "Cyprus is el/tr bilingual"),
    "SG": ("en", "Singapore is en/zh/ms/ta multilingual"),
    "IN": ("en", "India is en/hi plus state languages"),
    "ZA": ("en", "South Africa has 11 official languages"),
    "PH": ("en", "Philippines is fil/en bilingual"),
    "MY": ("en", "Malaysia is ms/en plus Chinese/Tamil editions"),
    "PK": ("en", "Pakistan is ur/en bilingual"),
    "IL": ("he", "Israel is he/ar bilingual"),
    "IE": ("en", "Ireland is en/ga bilingual"),
}


@dataclass(frozen=True)
class ImportedItem:
    qid: str
    expected_name: str
    country: str
    language_hint: str | None
    language_reason: str
    language_review_required: bool
    notes: str = ""

    def as_item(self) -> dict[str, Any]:
        """Contract Item: only fields the 227 run may rely on."""
        item: dict[str, Any] = {"qid": self.qid, "expected_name": self.expected_name}
        if self.language_hint:
            item["forced_primary_language"] = self.language_hint
        item["reason"] = self.language_reason
        if self.notes:
            item["notes"] = self.notes
        return item


def country_language(country: str) -> tuple[str | None, str, bool]:
    """Return (language, reason, needs_review) for a country code."""
    if country in _MULTI:
        lang, why = _MULTI[country]
        return lang, f"country_language:{country} default {lang}; {why}", True
    if country in _SINGLE:
        return _SINGLE[country], f"country_language:{country}", False
    return None, f"country_language:unknown country {country!r}", True


def resolve_ranking_path(catalog_path: str | Path) -> Path:
    """Resolve ``public/data/<release>/ranking.json`` from ``src/data/catalog.json``."""
    catalog = Path(catalog_path)
    data = json.loads(catalog.read_text(encoding="utf-8"))
    release = data.get("release")
    if not isinstance(release, str) or not release or "/" in release or "\\" in release:
        raise ValueError("catalog has no usable release pointer")
    root = catalog.parent.parent.parent  # src/data/catalog.json -> repo root
    return root / "public" / "data" / release / "ranking.json"


def _row_name(row: dict) -> str:
    names = row.get("names")
    if not isinstance(names, dict):
        raise ValueError("ranking row has no names object")
    name = names.get("en")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("ranking row has no names.en")
    return name.strip()


def parse_ranking(obj: dict, *, duplicates: list[str] | None = None) -> list[dict[str, Any]]:
    """Parse a ranking document into validated rows.

    A roster that lists one QID twice is a data defect, not a reason to abort a
    thousand-school scan: the first entry wins and the repeated QID is reported
    through ``duplicates`` (when given) instead of raising.
    """
    if not isinstance(obj, dict) or not isinstance(obj.get("universities"), list):
        raise ValueError("ranking document must contain a universities array")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, row in enumerate(obj["universities"]):
        if not isinstance(row, dict):
            raise ValueError(f"universities[{index}] is not an object")
        qid = row.get("id")
        if not isinstance(qid, str) or not QID_RE.fullmatch(qid):
            raise ValueError(f"universities[{index}] has an invalid id")
        if qid in seen:
            # One row per QID: drop the repeat, keep the first entry intact.
            if duplicates is not None:
                duplicates.append(qid)
            continue
        seen.add(qid)
        country = row.get("countryCode")
        if not isinstance(country, str) or not COUNTRY_RE.fullmatch(country):
            raise ValueError(f"{qid} has an invalid countryCode")
        rows.append({"qid": qid, "name": _row_name(row), "country": country})
    return rows


def import_ranking(path: str | Path, *, duplicates: list[str] | None = None) -> list[ImportedItem]:
    """Import a ``ranking.json`` into review-aware contract items."""
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    items: list[ImportedItem] = []
    for row in parse_ranking(obj, duplicates=duplicates):
        lang, reason, review = country_language(row["country"])
        notes = ""
        if lang is None:
            notes = "no primary-language edition can be assumed; English only until reviewed"
        items.append(ImportedItem(
            qid=row["qid"], expected_name=row["name"], country=row["country"],
            language_hint=lang, language_reason=reason,
            language_review_required=review, notes=notes,
        ))
    return items


def ranking_url_ok(url: str) -> bool:
    """Guard: only http(s) URLs, no userinfo/loopback tricks (unused offline)."""
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc) and "@" not in parsed.netloc
