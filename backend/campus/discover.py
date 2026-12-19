"""Wikimedia Commons discovery adapter.

Searches Commons for campus photographs of a target university and returns
structured candidate records. Relevance and exclusion rules are explicit and
recorded per candidate; nothing here is a publish decision by itself.

Network: requests honors HTTP(S)_PROXY from the environment. Retries respect
Retry-After; downloads are bounded by config.HTTP_MAX_BYTES.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

import requests

from . import config

API = "https://commons.wikimedia.org/w/api.php"
MIN_WIDTH = 800
MIN_HEIGHT = 400

# Target-affiliation anchors (Columbia University, Morningside Heights).
AFFILIATION_TERMS = [
    "columbia university", "morningside heights", "manhattanville", "butler library",
    "low memorial", "earl hall", "kent hall", "hamilton hall", "st. paul's chapel",
    "john jay hall", "furnald hall", "south field", "alma mater",
]

UNSUPPORTED_EXT = re.compile(r"\.(tif|tiff|gif|svg|xcf|pdf)$", re.I)

PLAIN_RE = re.compile(r"<[^>]*>")


def _plain(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    text = PLAIN_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class Candidate:
    qid: str
    provider: str
    source_url: str
    title: str
    url: str
    width: int
    height: int
    size: int
    mime: str
    author: str | None
    license: str | None
    license_url: str | None
    upload_time: str | None
    description: str
    categories: str
    metadata: dict[str, Any] = field(default_factory=dict)
    decision: str = "pending"
    decision_reason: str | None = None


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": config.HTTP_UA, "Accept": "application/json"})
    return session


# Per-QID Commons category hints (campus categories). Extensible as the
# catalog grows; unknown qids fall back to full-text search only.
CATEGORY_HINTS: dict[str, str] = {
    "Q49088": "Category:Columbia University Morningside Heights campus",
}


def _page_to_candidate(qid: str, page: dict[str, Any]) -> Candidate | None:
    info = (page.get("imageinfo") or [None])[0]
    if not info:
        return None
    meta = info.get("extmetadata") or {}
    artist = _plain(meta.get("Artist", {}).get("value")) or None
    license_name = _plain(meta.get("LicenseShortName", {}).get("value")) or None
    license_url = _plain(meta.get("LicenseUrl", {}).get("value")) or None
    upload_time = _plain(meta.get("DateTime", {}).get("value")) or None
    description = _plain(meta.get("ImageDescription", {}).get("value"))
    categories = _plain(meta.get("Categories", {}).get("value"))
    title = page.get("title", "")
    return Candidate(
        qid=qid,
        provider="commons-wikimedia",
        source_url=info.get("descriptionurl") or title,
        title=title,
        url=info.get("url") or "",
        width=int(info.get("width") or 0),
        height=int(info.get("height") or 0),
        size=int(info.get("size") or 0),
        mime=info.get("mime") or "",
        author=artist,
        license=license_name,
        license_url=license_url,
        upload_time=upload_time,
        description=description,
        categories=categories,
        metadata={"pageid": page.get("pageid")},
    )


def category_members(qid: str, category: str, session: requests.Session,
                     limit: int = 50) -> list[Candidate]:
    params = {
        "action": "query",
        "format": "json",
        "generator": "categorymembers",
        "gcmtitle": category,
        "gcmtype": "file",
        "gcmlimit": str(limit),
        "prop": "imageinfo",
        "iiprop": "url|size|extmetadata|timestamp",
    }
    response = session.get(API, params=params, timeout=config.HTTP_TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    if payload.get("error"):
        raise requests.RequestException(f"Commons category error: {payload['error'].get('code')}")
    pages = payload.get("query", {}).get("pages", {})
    candidates: list[Candidate] = []
    for page in pages.values():
        candidate = _page_to_candidate(qid, page)
        if candidate:
            candidate.metadata["category"] = category
            candidates.append(candidate)
    return candidates


def discover_candidates(qid: str, school_name: str, limit: int = 20,
                        session: requests.Session | None = None,
                        errors: list[str] | None = None) -> list[Candidate]:
    """Combine full-text search and category members; dedupe by source URL."""
    session = session or _session()
    errors = errors if errors is not None else []
    candidates: list[Candidate] = []
    seen: set[str] = set()
    try:
        for candidate in search_commons(qid, school_name, limit=limit, session=session):
            if candidate.source_url not in seen:
                seen.add(candidate.source_url)
                candidates.append(candidate)
    except Exception as exc:  # network, JSON or adapter failure recorded, not fatal
        errors.append(f"search: {type(exc).__name__}: {exc}")
    category = CATEGORY_HINTS.get(qid)
    if category:
        try:
            members = category_members(qid, category, session, limit=50)
            if not members:  # transient empty response: one retry with a fresh session
                members = category_members(qid, category, _session(), limit=50)
            for candidate in members:
                if candidate.source_url not in seen:
                    seen.add(candidate.source_url)
                    candidates.append(candidate)
        except Exception as exc:
            errors.append(f"category: {type(exc).__name__}: {exc}")
    return candidates


def search_commons(qid: str, school_name: str, limit: int = 20,
                   session: requests.Session | None = None) -> list[Candidate]:
    """Run a Commons search and shape candidate records (pre-decision)."""
    session = session or _session()
    query = f'"{school_name}" campus' if school_name else qid
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": "6",
        "gsrlimit": str(limit),
        "prop": "imageinfo",
        "iiprop": "url|size|extmetadata|timestamp",
        "iiurlwidth": "1280",
    }
    last_error: Exception | None = None
    for attempt in range(config.HTTP_RETRIES + 1):
        try:
            response = session.get(API, params=params, timeout=config.HTTP_TIMEOUT)
            if response.status_code in (429, 500, 502, 503, 504):
                retry_after = response.headers.get("Retry-After")
                time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else 2)
                continue
            response.raise_for_status()
            payload = response.json()
            if payload.get("error"):
                raise requests.RequestException(
                    f"Commons search error: {payload['error'].get('code')}")
            break
        except requests.RequestException as exc:
            last_error = exc
            if attempt == config.HTTP_RETRIES:
                raise
            time.sleep(2 ** attempt)
    else:
        raise RuntimeError(f"Commons search failed: {last_error}")

    pages = payload.get("query", {}).get("pages", {})
    candidates: list[Candidate] = []
    for page in pages.values():
        candidate = _page_to_candidate(qid, page)
        if candidate:
            candidate.metadata["query"] = query
            candidates.append(candidate)
    return candidates


def decide(candidate: Candidate) -> tuple[str, str | None]:
    """Apply relevance/exclusion rules. Returns (decision, reason).

    Decision vocabulary: selected / rejected / duplicate / failed.
    Title/description and categories are scored separately so building years in
    Commons categories do not turn modern photos into "historical archive" hits.
    """
    body = " ".join([candidate.title, candidate.description]).lower()
    categorized = " ".join([candidate.title, candidate.description, candidate.categories]).lower()

    if re.search(r"south carolina|university of south carolina|udc|district of columbia", body):
        return "rejected", "other university (same-name or unrelated institution)"
    if re.search(r"\b(portrait|portraits|logo|seal|shield|coat of arms|emblem|map|maps|"
                 r"diagram|painting|drawing|lithograph|watercolour|watercolor|tunnel)\b", categorized):
        return "rejected", "non-photographic or schematic subject"
    if re.search(r"\b(protest|protests|rally|demonstration|strike|occupation|stickers)\b", categorized):
        return "rejected", "protest / social scene, not a campus album subject"
    if re.search(r"daniel radcliffe|kill your darlings|film still|\bactor\b|movie still", body):
        return "rejected", "film still / non-campus portrait subject"
    title_only = candidate.title.lower()
    if re.search(r"\bNARA\b|\bLOC\b|library of congress|detroit photographic|cornerstone|"
                 r"bird'?s-eye|bird'?s eye|engraving", body, re.I) or \
       re.search(r"\b19[0-4]\d\b", title_only):
        return "rejected", "historical archive scan / old print, not a modern campus photo"
    if re.search(r"ambulance|ferry|book drop|hillel|sundial ceremony", body):
        return "rejected", "off-topic scene unrelated to campus album"

    if candidate.width < MIN_WIDTH or candidate.height < MIN_HEIGHT:
        return "rejected", f"below minimum size {MIN_WIDTH}x{MIN_HEIGHT}"

    if UNSUPPORTED_EXT.search(candidate.title):
        return "rejected", "unsupported source format (tiff/gif/svg/...)"
    if candidate.mime and candidate.mime not in ("image/jpeg", "image/png", "image/webp"):
        return "rejected", f"unsupported mime {candidate.mime}"

    if not any(term in body for term in AFFILIATION_TERMS):
        return "rejected", "no affiliation anchor to the target university"

    if not candidate.author:
        return "rejected", "attribution author missing from source record"

    return "selected", "matches campus affiliation and reusable record"
