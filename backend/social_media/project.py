"""Turn reviewed account and video inventories into per-school public records."""
import re
from collections import Counter, defaultdict
from datetime import datetime

from backend.social.accounts.review import (FALLBACK_ACTOR, FALLBACK_BLOCK, FALLBACK_POLICY, RULES,
                                            identity as canonical_identity)
from infra.exchange.bundle import encode, require

COUNTS = ("schools_total schools_verified accounts_pending conflicts channels_due channels_synced "
          "videos_new videos_removed series_count search_used search_limit read_used read_limit "
          "agent_calls proxy_fallbacks errors").split()

SNU = ("Q39913", "youtube", "UCJ_3L5ElVq7fI0AAB91tfng")
SELECTION = "PLXY68w-grSxuuZTVuHufEYzLlV0pHzDDc"
PICKS = (
    ("t6wRxOufGhs", "Population change and pensions"),
    ("-aokUzG0XWY", "Fairness and performance pay"),
    ("IL1DmJIP1hI", "Climate change"),
    ("fAvaeFpk8Bw", "Developing the Nuri rocket"),
)
ARTICLES = {
    (*SNU, "LcZMk_73fzA"): (
        "https://www.snu.ac.kr/snunow/press?bbsidx=146226&md=v",
        "2024-03-06", "서울대학교, 비전과 가치 담은 공식 소개영상 새롭게 선보여",
    ),
    (*SNU, SELECTION): (
        "https://en.snu.ac.kr/snunow/snu_media/news?bbsidx=138633&md=v", "2022-11-07", "SNU Catch",
    ),
}


def utc(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value),
            "invalid UTC timestamp")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def label(value):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 500
            and not re.search(r"[\x00-\x1f\x7f<>]|https?://|(?:token|api[_-]?key|password)\s*[:=]|bearer\s",
                              value, re.I))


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
            if "university_article" in (card.get("source_kind"), group.get("source_kind")):
                fields = ("source_kind", "title", "url", "published_date", "published_at", "selected_count",
                          "episode_count", "embeddable", "kind")
                if (any(card.get(k) != group.get(k) for k in fields)
                        or len(group["episodes"]) != len(PICKS)):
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
    try:
        canonical = canonical_identity(platform, row["url"])
    except ValueError:
        return None
    if (not active(row, now, account=True) or value.startswith("@")
            or canonical != (value, row["url"]) or not label(row["name"])):
        return None
    return dict(platform=platform, account_id=value, name=row["name"], url=row["url"],
                expires_at=row.get("expires_at"))


def reviewed(row, now):
    if (row.get("scope") != "institution" or row.get("signed_off", True) is not True
            or not isinstance(row.get("evidence_refs"), list)
            or not any(isinstance(ref, str) and ref.strip() for ref in row["evidence_refs"])
            or not row.get("verified_at") or utc(row["verified_at"]) > now):
        return False
    refs, minimum = row.get("review_refs"), row.get("required_reviews")
    if (type(minimum) is not int or minimum not in (1, 2) or not isinstance(refs, list)
            or not all(isinstance(ref, str) and re.fullmatch("[0-9a-f]{64}", ref) for ref in refs)
            or len(set(refs)) < minimum):
        return False
    source = row.get("verification_method", "human")
    if source == "agent":
        evidence = row["evidence_refs"]
        return (row.get("verification_policy") == "institution-255-v1"
                and row.get("verification_actor") == "social-accounts-agent"
                and row.get("reasons") == [] and minimum == 1
                and {"official", "wikidata"} <= set(row.get("sources", ()))
                and len(set(evidence)) >= 2 and all(re.fullmatch("[0-9a-f]{64}", ref) for ref in evidence)
                and set(refs).isdisjoint(evidence) and re.fullmatch("[0-9a-f]{64}", row.get("review_digest", ""))
                and row.get("evidence_at") and utc(row["evidence_at"]) <= utc(row["verified_at"]))
    if source == "policy":
        return (row.get("verification_policy") == FALLBACK_POLICY
                and row.get("verification_actor") == FALLBACK_ACTOR
                and minimum == 1 and len(set(refs)) == 1
                and "wikidata" in row.get("sources", ()) and "official" not in row.get("sources", ())
                and set(refs).isdisjoint(row["evidence_refs"])
                and not FALLBACK_BLOCK & set(row.get("reasons", ())))
    return source == "human" and row.get("verification_actor") != "social-accounts-agent"


def media_record(row, now, *, qid, series=False):
    p, key = row["platform"], row["id"]
    if (p not in ("youtube", "bilibili") or not label(row["title"]) or utc(row["expires_at"]) <= now
            or not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_:-]{1,128}", key)):
        return None
    item = dict(platform=p, account_id=row["account_id"], id=key, title=row["title"], expires_at=row["expires_at"])
    source = row.get("source_kind")
    if source == "university_article":
        item.update(source_kind=source, published_at=None, embeddable=False, thumbnail_url=None, duration_seconds=None)
        if row.get("embeddable") is not False or row.get("published_at") is not None:
            return None
        if row.get("series_id") is not None:
            position = row.get("position")
            if (series or row["series_id"] != SELECTION or (qid, p, row["account_id"]) != SNU
                    or type(position) is not int or not 1 <= position <= len(PICKS)
                    or (key, row["title"]) != PICKS[position - 1] or row.get("published_date") is not None
                    or row["url"] != f"https://www.youtube.com/watch?v={key}"):
                return None
            return dict(item, url=row["url"], series_id=SELECTION, position=position)
        article = ARTICLES.get((qid, p, row["account_id"], key))
        if (article != (row.get("url"), row.get("published_date"), row["title"])
                or series != (key == SELECTION)):
            return None
        url, day, _ = article
        if day > now.date().isoformat():
            return None
        if series:
            if row.get("episode_count") is not None or row.get("selected_count") != len(PICKS):
                return None
            return dict(item, url=url, published_date=day, selected_count=len(PICKS), episode_count=None)
        return dict(item, url=url, published_date=day, series_id=None, position=0)
    if source is not None and (series or row.get("series_id") is not None or row.get("kind", "single") != "single"):
        return None
    if source == "youtube_atom":
        if p != "youtube" or row.get("channel_id", row["account_id"]) != row["account_id"]:
            return None
        item["source_kind"] = source
    elif source is not None:
        return None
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
            part, cid = row.get("part"), row.get("cid")
            if (type(part) is not int or not 0 < part < 2**53 or
                    not (type(cid) is int and 0 < cid < 2**53 or
                         isinstance(cid, str) and re.fullmatch("[1-9][0-9]{0,19}", cid))):
                return None
            item.update(part=part, cid=str(cid))
            url += f"?p={row['part']}"
    duration, position = row.get("duration_seconds"), row.get("position", item.get("part", 0))
    if (row["url"] != url or not row.get("published_at") or utc(row["published_at"]) > now
            or type(row.get("embeddable")) is not bool
            or (duration is not None and (type(duration) is not int or not 0 <= duration < 2**53))
            or type(position) is not int or not 0 <= position < 2**53):
        return None
    if p == "youtube":
        thumbnail = f"https://wsrv.nl/?url=https://i.ytimg.com/vi/{key}/hqdefault.jpg"
    else:
        thumbnail = row.get("thumbnail_url")
        if not isinstance(thumbnail, str) or not re.fullmatch(
                r"https://(?:api\.unirank\.net|cdn\.knogen\.com:10444)/[A-Za-z0-9_/-]+\.(?:jpg|png|webp)", thumbnail):
            thumbnail = None
    atom = source == "youtube_atom"
    return dict(item, url=url, thumbnail_url=None if atom else thumbnail, published_at=row["published_at"],
                duration_seconds=None if atom else duration, embeddable=not atom and row["embeddable"],
                series_id=row.get("series_id"), position=position)


def status(values, updated_at, schools):
    counts = {k: values.get(k) for k in COUNTS}
    sources = Counter(v.get("source_kind") for s in schools.values() for v in s["videos"]
                      if v.get("series_id") is None or v.get("source_kind") != "university_article")
    counts["university_selections"] = sum(g.get("source_kind") == "university_article"
                                         for s in schools.values() for g in s["series"])
    counts.update(university_articles=sources["university_article"] + counts["university_selections"],
                  youtube_atom_items=sources["youtube_atom"],
                  platform_videos=sources[None])
    counts.update(schools_verified=len(schools),
                  series_count=sum(len(s["series"]) for s in schools.values()) - counts["university_selections"])
    require(all(n is None or type(n) is int and 0 <= n < 2**53 for n in counts.values()), "invalid count")
    require(counts["schools_total"] is None or counts["schools_total"] >= len(schools), "invalid cohort")
    success = values.get("last_success_at")
    require(success is None or utc(success) <= utc(updated_at), "invalid success time")
    state = values.get("state")
    require(state in (None, "ok", "partial", "degraded", "error", "stale", "idle"), "invalid state")
    api_state = values.get("youtube_api_state")
    if values.get("youtube_api_error") == "API_KEY_INVALID":
        api_state = "restricted"
    require(api_state in (None, "ok", "restricted", "unavailable"), "invalid API state")
    if api_state in ("restricted", "unavailable") and state in ("ok", None):
        state = "degraded"
    return dict(counts, updated_at=updated_at, state=state, last_success_at=success, youtube_api_state=api_state)


def project(accounts, videos, series, metrics, created, *, permitted=None):
    now = utc(created)
    for row in (*accounts, *videos, *series):
        qid, platform, key = owner(row)
        require(re.fullmatch(r"Q[1-9][0-9]{0,14}", qid) and platform in RULES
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
            record = media_record(row, now, qid=row["qid"], series=True)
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
        item = media_record(row, now, qid=row["qid"]) if active(row, now) else None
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
            if item["series_id"] and (not group or group.get("source_kind") != item.get("source_kind")):
                continue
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
                        and encode(media_record(item, now, qid=qid, series=field == "series")) == encode(item),
                        "invalid media")
                if field == "series":
                    require(key not in by_id and (p, key) not in groups, "duplicate series")
                    by_id[key] = (p, item.get("source_kind"))
                    groups.add((p, key))
                    continue
                series_id = item["series_id"]
                if series_id is not None:
                    require(by_id.get(series_id) == (p, item.get("source_kind")), "unknown series")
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
