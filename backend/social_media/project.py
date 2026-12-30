"""Turn reviewed account and video inventories into per-school public records."""
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from infra.exchange.bundle import encode, require

PLATFORMS = json.loads((Path(__file__).resolve().parents[2] / "contracts" /
                        "website-collection-fields-v1.json").read_bytes())["fields"]["social_accounts"]["platforms"]
IDENTITIES = {
    "youtube": r"UC[A-Za-z0-9_-]{22}",
    "bilibili": r"[1-9][0-9]{0,19}",
    "weibo": r"[1-9][0-9]{0,19}",
    "facebook": r"[a-z0-9][a-z0-9.]{0,99}",
    "instagram": r"[a-z0-9_][a-z0-9_.]{0,29}",
    "x": r"[a-z0-9_]{1,15}",
}
RESERVED = set(("login signin signup logout home search account accounts settings about explore share sharer "
                "privacy intent stories watch reel reels posts pages people groups events i dialog redirect "
                "status direct messages notifications link help terms developer hashtag hashtags p tv").split())
COUNTS = ("schools_total schools_verified accounts_pending conflicts channels_due channels_synced "
          "videos_new videos_removed series_count search_used search_limit read_used read_limit "
          "agent_calls proxy_fallbacks").split()


def utc(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value),
            "invalid UTC timestamp")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def label(value):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 500
            and not re.search(r"[\x00-\x1f\x7f<>]|https?://|(?:token|api[_-]?key|password)\s*[:=]|bearer\s",
                              value, re.I))


def valid_id(platform, value):
    return (isinstance(value, str) and re.fullmatch(IDENTITIES[platform], value)
            and value not in RESERVED and ".." not in value and not value.endswith((".", ".php", ".html")))


def owner(row):
    return row["qid"], row["platform"], row["account_id"]


def public_identity(row):
    return {key: row[key] for key in ("qid", "platform", "account_id", "name", "url")}


def identity(row):
    platform, value = row["platform"], row["account_id"]
    if platform in ("facebook", "instagram", "x"):
        value = value.lower()
    if platform == "facebook":
        value = value.replace(".", "")
    return platform, value


def active(row, now, *, account=False):
    if (row.get("withdrawn", False) is not False or row.get("deleted", False) is not False
            or row.get("private", False) is not False or row.get("visibility", "public") != "public"
            or row.get("public", account) is not True
            or row.get("authorized", account) is not True):
        return False
    expiry = row.get("expires_at")
    return expiry is not None and utc(expiry) > now


def unpack(feeds, details, created):
    now = utc(created)
    videos, groups = [], []
    series = defaultdict(list)
    for row in details:
        series[row["qid"], row["id"]].append(row)
    for feed in feeds:
        qid = feed["qid"]
        require(utc(feed["updated_at"]) <= now, "future feed")
        for card in feed["items"]:
            if card.get("qid", qid) != qid:
                continue
            if card["kind"] == "single":
                videos.append(dict(card, qid=qid, series_id=None))
                continue
            require(card["kind"] == "series", "unknown media kind")
            matches = series[qid, card["id"]]
            if len(matches) != 1 or not active(card, now):
                continue
            group = matches[0]
            if owner(group) != owner(dict(card, qid=qid)) or not active(group, now):
                continue
            limit = min(group["expires_at"], card["expires_at"], key=utc)
            groups.append(dict(group, expires_at=limit))
            for position, episode in enumerate(group["episodes"], 1):
                if (episode.get("qid", qid) != qid or episode.get("kind") != "single"
                        or owner(dict(episode, qid=qid)) != owner(group)):
                    continue
                item = dict(episode, qid=qid, series_id=group["id"], position=position)
                if item.get("expires_at"):
                    item["expires_at"] = min(limit, item["expires_at"], key=utc)
                videos.append(item)
    return videos, groups


def account_record(row, now):
    platform, value = row["platform"], row["account_id"]
    prefix = PLATFORMS[platform].get("account_id") or PLATFORMS[platform]["handle"]
    if (not active(row, now, account=True) or not valid_id(platform, value)
            or row["url"] != prefix + value or not label(row["name"])):
        return None
    return dict(platform=platform, account_id=value, name=row["name"], url=row["url"],
                expires_at=row.get("expires_at"))


def reviewed(row, now):
    refs, minimum = row.get("review_refs"), row.get("required_reviews")
    return (row.get("scope") == "institution" and row.get("signed_off", True) is True
            and isinstance(row.get("evidence_refs"), list)
            and any(isinstance(ref, str) and ref.strip() for ref in row["evidence_refs"])
            and type(minimum) is int and minimum in (1, 2) and isinstance(refs, list)
            and all(isinstance(ref, str) and re.fullmatch("[0-9a-f]{64}", ref) for ref in refs)
            and len(set(refs)) >= minimum and row.get("verified_at") and utc(row["verified_at"]) <= now)


def media_record(row, now, *, series=False):
    p, key = row["platform"], row["id"]
    if (p not in ("youtube", "bilibili") or not label(row["title"]) or utc(row["expires_at"]) <= now
            or not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_:-]{1,128}", key)):
        return None
    item = dict(platform=p, account_id=row["account_id"], id=key, title=row["title"], expires_at=row["expires_at"])
    if series:
        return item
    if p == "youtube":
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", key):
            return None
        url = f"https://www.youtube.com/watch?v={key}"
    else:
        if not re.fullmatch(r"BV[0-9A-Za-z]{10}", key):
            return None
        url = f"https://www.bilibili.com/video/{key}"
        if "part" in row or "cid" in row:
            if not all(type(row.get(k)) is int and 0 < row[k] < 2**53 for k in ("part", "cid")):
                return None
            item.update(part=row["part"], cid=row["cid"])
            url += f"?p={row['part']}"
    duration, position = row.get("duration_seconds"), row.get("position", item.get("part", 0))
    if (row["url"] != url or utc(row["published_at"]) > now or type(row.get("embeddable")) is not bool
            or (duration is not None and (type(duration) is not int or not 0 <= duration < 2**53))
            or type(position) is not int or not 0 <= position < 2**53):
        return None
    thumbnail = row.get("thumbnail_url")
    if not isinstance(thumbnail, str) or not re.fullmatch(
            r"https://(?:api\.unirank\.net|cdn\.knogen\.com:10444)/[A-Za-z0-9_/-]+\.(?:jpg|png|webp)", thumbnail):
        thumbnail = None
    return dict(item, url=url, thumbnail_url=thumbnail, published_at=row["published_at"], duration_seconds=duration,
                embeddable=row["embeddable"], series_id=row.get("series_id"), position=position)


def status(values, updated_at, schools):
    counts = {k: values.get(k) for k in COUNTS}
    counts.update(schools_verified=len(schools), series_count=sum(len(s["series"]) for s in schools.values()))
    require(all(n is None or type(n) is int and 0 <= n < 2**53 for n in counts.values()), "invalid count")
    require(counts["schools_total"] is None or counts["schools_total"] >= len(schools), "invalid cohort")
    success = values.get("last_success_at")
    require(success is None or utc(success) <= utc(updated_at), "invalid success time")
    state = values.get("state")
    require(state in (None, "ok", "partial", "degraded", "error", "stale", "idle"), "invalid state")
    return dict(counts, updated_at=updated_at, state=state, last_success_at=success)


def project(accounts, videos, series, metrics, created, *, permitted=None):
    now = utc(created)
    for row in (*accounts, *videos, *series):
        qid, platform, key = owner(row)
        require(re.fullmatch(r"Q[1-9][0-9]{0,14}", qid) and platform in PLATFORMS
                and isinstance(key, str) and key, "invalid identity")
    claims, primaries = defaultdict(set), Counter()
    conflicts = set()
    for row in accounts:
        qid, p, key = owner(row)
        require(row["status"] in ("verified", "candidate", "conflict", "inactive", "rejected")
                and type(row["is_primary"]) is bool, "invalid account status")
        if row["status"] not in ("inactive", "rejected"):
            claims[identity(row)].add(qid)
        if row["is_primary"]:
            primaries[qid, p] += 1
        if row["status"] == "conflict":
            conflicts.add((qid, p))
    schools = {}
    duplicated = Counter((a["qid"], identity(a)) for a in accounts)
    for row in accounts:
        qid, p, key = owner(row)
        if (row["status"] != "verified" or not row["is_primary"] or not reviewed(row, now)
                or permitted is not None and encode(public_identity(row)) not in permitted
                or len(claims[identity(row)]) != 1 or duplicated[qid, identity(row)] != 1
                or primaries[qid, p] != 1 or (qid, p) in conflicts):
            continue
        record = account_record(row, now)
        if record:
            schools.setdefault(qid, dict(qid=qid, accounts=[], series=[], videos=[]))["accounts"].append(record)

    attach_media(schools, videos, series, now)
    summary = dict(metrics, accounts_pending=sum(r["status"] in ("candidate", "conflict") for r in accounts),
                   conflicts=sum(r["status"] == "conflict" for r in accounts))
    return schools, status(summary, created, schools)


def attach_media(schools, videos, series, now):
    approved = {(qid, a["platform"], a["account_id"]) for qid, s in schools.items() for a in s["accounts"]}
    groups = {}
    group_ids = Counter((s["qid"], s["id"]) for s in series)
    authors = defaultdict(set)
    for row in series:
        authors[row["platform"], row["id"]].add(owner(row))
    for row in series:
        k = row["qid"], row["id"]
        if (owner(row) in approved and group_ids[k] == 1
                and len(authors[row["platform"], row["id"]]) == 1 and active(row, now)):
            record = media_record(row, now, series=True)
            if record:
                groups[k] = record

    sources = defaultdict(set)
    parts = defaultdict(dict)
    blocked = set()
    for row in videos:
        k = row["platform"], row["id"]
        sources[k].add(owner(row))
        if owner(row) not in approved:
            continue
        item = media_record(row, now) if active(row, now) else None
        part = row.get("part")
        if not item or part in parts[k] and parts[k][part] != item:
            blocked.add(k)
        parts[k][part] = item
    for k, by_part in parts.items():
        if k in blocked or len(sources[k]) != 1 or None in by_part and len(by_part) > 1:
            continue
        if len({i.get("cid") for i in by_part.values()}) != len(by_part):
            continue
        (qid, p, account_id), = sources[k]
        school = schools[qid]
        for item in by_part.values():
            group = groups.get((qid, item["series_id"]))
            if group and (group["platform"], group["account_id"]) == (p, account_id):
                if group not in school["series"]:
                    school["series"].append(group)
            else:
                item["series_id"] = None
            school["videos"].append(item)
    for school in schools.values():
        for field in ("accounts", "series", "videos"):
            school[field].sort(key=encode)


def validate(schools, summary, created):
    now = utc(created)
    seen, media, groups = set(), set(), set()
    for qid, school in schools.items():
        require(set(school) == {"qid", "accounts", "videos", "series"} and school["qid"] == qid
                and re.fullmatch(r"Q[1-9][0-9]{0,14}", qid) and school["accounts"], "invalid school")
        primary = {}
        for account in school["accounts"]:
            p = account["platform"]
            require(p not in primary and identity(account) not in seen
                    and encode(account_record(account, now)) == encode(account), "invalid primary account")
            seen.add(identity(account))
            primary[p] = account["account_id"]
        by_id, used = {}, set()
        parts = defaultdict(dict)
        for field in ("series", "videos"):
            for item in school[field]:
                p, key = item["platform"], item["id"]
                require(primary.get(p) == item["account_id"]
                        and encode(media_record(item, now, series=field == "series")) == encode(item),
                        "invalid media")
                if field == "series":
                    require(key not in by_id and (p, key) not in groups, "duplicate series")
                    by_id[key] = p
                    groups.add((p, key))
                    continue
                series_id = item["series_id"]
                if series_id is not None:
                    require(by_id.get(series_id) == p, "unknown series")
                    used.add(series_id)
                previous = parts[p, key]
                part = item.get("part")
                require((p, key) not in media and part not in previous and
                        (not previous or part and None not in previous and item["cid"] not in previous.values()),
                        "duplicate video")
                previous[part] = item.get("cid")
        media.update(parts)
        require(used == by_id.keys(), "empty series")
    require(encode(status(summary, created, schools)) == encode(summary), "invalid public status")
