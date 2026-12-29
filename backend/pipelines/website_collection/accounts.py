"""Fail-closed account identity, date bounds and human-review gates."""

import calendar
import re
from datetime import date
from functools import lru_cache
from urllib.parse import urlsplit

from collect import SPEC

RESERVED = set(
    (
        "intent share sharer login signin home search i explore help about privacy terms "
        "signup register account accounts settings hashtag hashtags status follow "
        "dialog reel reels groups posts post events videos video watch live pages people "
        "stories story p tv direct developer developers channel user playlist shorts "
        "redirect link logout photos plugins policies policy music marketplace business "
        "notifications messages ads reports bookmarks campaigns instagram facebook twitter "
        "youtube x meta threads web connect oauth authorize consent sharearticle"
    ).split()
)

RULES = {
    "x": r"[a-z0-9_]{1,15}",
    "instagram": r"[a-z0-9_][a-z0-9_.]{0,29}",
    "facebook": r"[a-z0-9][a-z0-9.]{0,99}",
    "bilibili": r"[1-9][0-9]{0,19}",
    "weibo": r"[1-9][0-9]{0,19}",
    "youtube": r"UC[A-Za-z0-9_-]{22}",
}


def identity(platform, value, yt_handle=False):
    if platform not in RULES or not isinstance(value, str):
        return
    v = value.strip()
    if platform == "weibo" and re.fullmatch(r"u/[1-9][0-9]{0,19}", v):
        v = v[2:]
    field = (
        "account_id" if "account_id" in SPEC[platform] and not yt_handle else "handle"
    )
    if field == "handle":
        v = v.removeprefix("@").lower()
    rule = r"[a-z0-9_][a-z0-9_.-]{2,29}" if yt_handle else RULES[platform]
    if (
        not re.fullmatch(rule, v)
        or v in RESERVED
        or v.endswith((".php", ".html", ".", "-"))
        or ".." in v
        or (yt_handle and platform != "youtube")
    ):
        return
    return SPEC[platform][field] + v


def parse(url):
    if (
        not isinstance(url, str)
        or not url.startswith("https://")
        or re.search(r"[\s\\]", url)
    ):
        return
    try:
        u = urlsplit(url)
        if not u.hostname or u.netloc.lower() != u.hostname:
            return
    except ValueError:
        return
    domain = u.hostname.removeprefix("www.")
    path = u.path.removeprefix("/").removesuffix("/")
    if re.search(
        r"(?:^|&)(?:redirect|u|url|continue|next|target|dest|v|list|share|return_to)=",
        u.query,
        re.IGNORECASE,
    ):
        return
    if domain == "youtube.com":
        if path.startswith("@"):
            return identity("youtube", path, True)
        if path.startswith("channel/"):
            return identity("youtube", path[8:])
    if domain == "weibo.com" and re.fullmatch(r"u/[1-9][0-9]{0,19}", path):
        return identity("weibo", path)
    if u.hostname == "space.bilibili.com":
        return identity("bilibili", path)
    platform = {
        "x.com": "x",
        "twitter.com": "x",
        "instagram.com": "instagram",
        "facebook.com": "facebook",
    }.get(domain)
    if platform and not path.startswith("@"):
        return identity(platform, path)


@lru_cache(maxsize=50000)
def unpack(url):
    if parse(url) != url:
        raise ValueError("Expected canonical profile")
    for platform, fields in SPEC.items():
        for key in ("account_id", "handle"):
            if key in fields and url.startswith(fields[key]):
                return platform, key, url[len(fields[key]) :]
    raise ValueError("Unknown platform")


def validity(claim, today):
    if claim.get("rank") not in ("normal", "preferred"):
        return "deprecated"
    if claim.get("mainsnak", {}).get("snaktype") != "value":
        return "no_value"
    qualifiers = claim.get("qualifiers", {})
    if "P2241" in qualifiers:
        return "disputed"
    for prop in ("P580", "P582"):
        for snak in qualifiers.get(prop, []):
            try:
                value = snak["datavalue"]["value"]
                if (
                    not value["calendarmodel"].endswith("/Q1985727")
                    or value.get("before")
                    or value.get("after")
                    or not value["time"].startswith("+")
                ):
                    return "uncertain"
                y, m, d = map(int, value["time"][1:].split("T")[0].split("-"))
                precision = value["precision"]
                if precision == 9:
                    lo, hi = date(y, 1, 1), date(y, 12, 31)
                elif precision == 10:
                    lo, hi = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
                elif precision == 11:
                    lo = hi = date(y, m, d)
                else:
                    return "uncertain"
            except (ValueError, TypeError, KeyError, AttributeError):
                return "uncertain"
            if prop == "P580" and today < hi:
                return "future" if today < lo else "uncertain"
            if prop == "P582" and today >= lo:
                return "expired" if today >= hi else "uncertain"
    return "active"


def legacy_values(row):
    """Return all variants, preserving override lineage. No channel from course data."""
    for source in ("social_media", "social_medias", "main", "v20250601", "ranking_dev"):
        obj = row.get(source)
        if not isinstance(obj, dict):
            continue
        for p, values in obj.items():
            if p not in SPEC:
                continue
            for value in values if isinstance(values, list) else [values]:
                yield source, p, identity(p, value)
    for p in ("bilibili", "youtube", "weibo"):
        key = p + "_official"
        if row.get(key):
            yield key, p, identity(p, row[key])


def eligible(account):
    u = account["canonical_url"]
    p, key, value = unpack(u)
    return (
        account["scope"] == "institution"
        and account["verification_status"] == "verified"
        and account.get("verified_at")
        and account.get(key) == value
        and account["platform"] == p
        and not (p == "youtube" and key == "handle")
        and any(
            e["source_kind"] in ("official-html", "official-pdf")
            and e["observed_value"] == u
            and e["captured_at"] <= account["verified_at"]
            for e in account["evidence"]
        )
    )
