"""Wikimedia Commons discovery adapter.

Searches Commons for campus photographs of a target university and returns
structured candidate records. Relevance and exclusion rules are explicit and
recorded per candidate; nothing here is a publish decision by itself.

Requests are routed through fetch.Capture by sources.batches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import unescape
from typing import Any

MIN_WIDTH = 800
MIN_HEIGHT = 400

UNSUPPORTED_EXT = re.compile(r"\.(tif|tiff|gif|svg|xcf|pdf)$", re.IGNORECASE)

PLAIN_RE = re.compile(r"<[^>]*>")


def _plain(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    text = unescape(PLAIN_RE.sub(" ", text))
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


def _page_to_candidate(qid: str, page: dict[str, Any]) -> Candidate | None:
    info = (page.get("imageinfo") or [None])[0]
    if not info:
        return None
    meta = info.get("extmetadata") or {}
    artist = _plain(meta.get("Artist", {}).get("value")) or None
    license_name = _plain(meta.get("LicenseShortName", {}).get("value")) or None
    license_url = _plain(meta.get("LicenseUrl", {}).get("value")) or None
    upload_time = info.get("timestamp")
    description = _plain(meta.get("ImageDescription", {}).get("value"))
    categories = _plain(meta.get("Categories", {}).get("value"))
    title = page.get("title", "")
    # enwiki generator=images has no local pageid for shared Commons files.
    short = re.fullmatch(
        r"https://commons\.wikimedia\.org/wiki/Special:Redirect/page/(\d+)",
        info.get("descriptionshorturl", ""),
    )
    pageid = int(short[1]) if short else page.get("pageid")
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
        metadata={
            "pageid": pageid if (pageid or 0) > 0 else None,
            "sha1": info.get("sha1"),
            "thumb": info.get("thumburl"),
            "restrictions": _plain(meta.get("Restrictions", {}).get("value")),
            "attribution": _plain(meta.get("Attribution", {}).get("value")),
            "credit": _plain(meta.get("Credit", {}).get("value")),
        },
    )


def decide(candidate: Candidate, anchors: list[str]) -> tuple[str, str | None]:
    """Apply relevance/exclusion rules. Returns (decision, reason).

    Decision vocabulary: selected / rejected / duplicate / failed.
    Title/description and categories are scored separately so building years in
    Commons categories do not turn modern photos into "historical archive" hits.
    """
    body = f"{candidate.title} {candidate.description}".lower()
    categorized = f"{body} {candidate.categories}".lower()
    conflicts = {
        "Q336264": r"kyoto (city )?university of (the )?arts|京都芸術大学|京都市立芸術大学",
        "Q16955": r"national tsing hua university|國立清華大學|hsinchu",
        "Q49088": r"british columbia|columbia university of paraguay|district of columbia",
        "Q738236": r"nus high school",
    }
    if candidate.qid in conflicts and re.search(conflicts[candidate.qid], categorized):
        return "rejected", "other university (same-name or unrelated institution)"
    if re.search(
        r"\b(?:metro|subway|railway|railroad|train|tram|underground|bus) (?:stop|station|platform)|"
        r"\b(?:campus|university|college) station\b|\bstation[- ](?:exit|hall|platform)\b|"
        r"\b(?:u-bahnhof|bahnsteig|tunnelbanestation)\b|地铁.{0,22}站|地鐵.{0,22}站|地下鉄.{0,22}駅",
        categorized,
    ):
        return "rejected", "transit facility named after a campus"
    # The short school name can be a prefix of a different university's name.
    if (
        anchors
        and anchors[0].casefold().endswith(" university")
        and re.search(
            re.escape(anchors[0].casefold())
            + r" of (?:science|technology|arts|medicine|education|engineering)\b",
            categorized,
        )
    ):
        return "rejected", "different university name with shared prefix"
    number = r"\b(?:building|bldg)\.?\s*(?:no\.?\s*|#\s*)?(\d{1,3})\b"
    title_number = re.search(number, candidate.title, re.IGNORECASE)
    description_number = re.search(number, candidate.description, re.IGNORECASE)
    if title_number and description_number and title_number[1] != description_number[1]:
        return "rejected", "conflicting building numbers"
    # A viewpoint on campus alone does not establish the subject of a city view.
    if re.search(
        r"^(?:a |the )?(?:cityscape|city skyline|city panorama)\b", candidate.description, re.IGNORECASE
    ) or (
        re.search(r"(?:^|\|)(?:views of|panoramas of|skylines of) ", candidate.categories, re.IGNORECASE)
        and re.search(r"\b(?:photographed from|taken from|fotografiert vo[mn])\b", body)
    ):
        return "rejected", "city view or ambiguous campus viewpoint"
    if re.search(
        r"\b(portrait|portraits|logo|seal|shield|coat of arms|emblem|map|maps|"
        r"diagram|painting|drawing|lithograph|watercolour|watercolor|tunnel)\b",
        categorized,
    ):
        return "rejected", "non-photographic or schematic subject"
    if re.search(r"\b(protest|protests|rally|demonstration|strike|occupation|stickers)\b", categorized):
        return "rejected", "protest / social scene, not a campus album subject"
    if re.search(r"daniel radcliffe|kill your darlings|film still|\bactor\b|movie still", body):
        return "rejected", "film still / non-campus portrait subject"
    title_only = candidate.title.lower()
    if re.search(
        r"\bNARA\b|\bLOC\b|library of congress|detroit photographic|cornerstone|"
        r"bird'?s-eye|bird'?s eye|engraving",
        body,
        re.IGNORECASE,
    ) or re.search(r"\b19[0-4]\d\b", title_only):
        return "rejected", "historical archive scan / old print, not a modern campus photo"
    if re.search(r"ambulance|ferry|book drop|hillel|sundial ceremony", body):
        return "rejected", "off-topic scene unrelated to campus album"

    if candidate.width < MIN_WIDTH or candidate.height < MIN_HEIGHT:
        return "rejected", f"below minimum size {MIN_WIDTH}x{MIN_HEIGHT}"

    if UNSUPPORTED_EXT.search(candidate.title):
        return "rejected", "unsupported source format (tiff/gif/svg/...)"
    if candidate.mime and candidate.mime not in ("image/jpeg", "image/png", "image/webp"):
        return "rejected", f"unsupported mime {candidate.mime}"

    if not any(len(t) >= 4 and t.casefold() in categorized.casefold() for t in anchors):
        return "rejected", "no affiliation anchor to the target university"

    reason = rights_issue(candidate)
    if reason:
        return "rejected", reason
    return "selected", "campus and rights evidence"


def rights_issue(c: Candidate) -> str | None:
    """Whitelist matching label + legal URL, keep specified credit intact."""
    if not c.author or re.search(
        r"assumed|unknown|no machine-readable|anonymous", c.author, re.IGNORECASE
    ):
        return "missing or inferred author"
    if c.metadata.get("restrictions"):
        return "additional restrictions"
    if not c.source_url.startswith("https://commons.wikimedia.org/wiki/File:"):
        return "missing file page"
    url = re.sub(r"^http:", "https:", c.license_url or "").rstrip("/").removesuffix("/deed.en")
    if c.license in ("CC0", "CC0 1.0") and url == "https://creativecommons.org/publicdomain/zero/1.0":
        return None
    match = re.fullmatch(r"CC (BY(?:-SA)?) (1\.0|2\.0|2\.5|3\.0|4\.0)", c.license or "")
    if match and url == f"https://creativecommons.org/licenses/{match[1].lower()}/{match[2]}":
        return None
    return "unsupported or conflicting license"
