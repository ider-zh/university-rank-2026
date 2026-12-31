import re
from datetime import UTC, datetime, timedelta

from .quota import Deferred

CHANNEL = re.compile(r"UC[A-Za-z0-9_-]{22}")
VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")
PLAYLIST = re.compile(r"[A-Za-z0-9_-]{10,128}")
COURSE = re.compile(r"\b(courses?|lectures?|seminars?|classes|lessons?|tutorials?)\b|课程|課程|讲座|講座|授業|講義", re.I)
RECOMMENDED_LIMIT = 12


def iso(value):
    if value.tzinfo is None:
        raise ValueError("timezone")
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def seconds(duration):
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", duration)
    if not match:
        return None
    return sum(int(v or 0) * unit for v, unit in zip(match.groups(), (86400, 3600, 60, 1)))


def batches(values):
    values = sorted(set(values))
    for start in range(0, len(values), 50):
        yield values[start:start+50]


def channels(ledger, ids):
    return {row["id"]: row for row in ledger.get(
        "channels", part="snippet,contentDetails,status", id=",".join(sorted(set(ids)))
    )["items"] if row["id"] in ids}


def discover(ledger, names, identity=None):
    if identity and CHANNEL.fullmatch(identity):
        return list(channels(ledger, [identity]))
    if identity:
        key = "forHandle" if identity.startswith("@") else "forUsername"
        data = ledger.get("channels", part="id", **{key: identity.removeprefix("user/")})
        return [x["id"] for x in data["items"] if CHANNEL.fullmatch(x["id"])][:1]
    for name in dict.fromkeys(names):
        if not name.strip():
            continue
        data = ledger.get("search", part="snippet", q=name[:200], type="channel", maxResults=5)
        ids = [x["id"].get("channelId", "") for x in data["items"][:5]]
        if result := list(dict.fromkeys(i for i in ids if CHANNEL.fullmatch(i))):
            return result
    return []


def pages(ledger, method, **params):
    seen = set()
    while True:
        results = ledger.get(method, maxResults=50, **params)
        yield results["items"]
        token = results.get("nextPageToken")
        if not token:
            return
        if token in seen or len(seen) >= 99:
            raise Deferred("pagination")
        seen.add(token)
        params["pageToken"] = token


def episode(item, owner, now):
    snippet, status = item["snippet"], item["status"]
    if (snippet["channelId"] != owner or status.get("privacyStatus") != "public"
            or status.get("uploadStatus") != "processed" or not snippet["title"].strip()):
        return None
    identifier = item["id"]
    return dict(kind="single", platform="youtube", id=identifier, account_id=owner,
                title=snippet["title"], url="https://www.youtube.com/watch?v=" + identifier,
                thumbnail_url=f"https://wsrv.nl/?url=https://i.ytimg.com/vi/{identifier}/hqdefault.jpg",
                published_at=iso(datetime.fromisoformat(snippet["publishedAt"])),
                duration_seconds=seconds(item["contentDetails"]["duration"]),
                embeddable=status.get("embeddable") is True, episode_count=1,
                public=True, authorized=True, expires_at=iso(now + timedelta(days=28)))


def collect(ledger, channel, now, revoked):
    owner = channel["id"]
    if channel["status"].get("privacyStatus") != "public":
        return [], []
    uploads = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    known = {}

    def playlist(identifier, limit=None):
        ids = {}
        for page in pages(ledger, "playlistItems", playlistId=identifier, part="contentDetails,status"):
            for entry in page:
                vid = entry["contentDetails"].get("videoId", "")
                if not VIDEO.fullmatch(vid):
                    continue
                if entry.get("status", {}).get("privacyStatus") in ("private", "unlisted"):
                    revoked.add(vid)
                    continue
                ids[vid] = None
            for chunk in batches(ids.keys() - known.keys() - revoked):
                response = ledger.get("videos", id=",".join(chunk), part="snippet,contentDetails,status")
                found = {i["id"]: i for i in response["items"] if i["id"] in chunk}
                for vid in chunk:
                    known[vid] = episode(found[vid], owner, now) if vid in found else None
                    if not known[vid]:
                        revoked.add(vid)
            available = [known[k] for k in ids if k not in revoked]
            if limit and len(available) >= limit:
                return available[:limit]
        return [known[k] for k in ids if k not in revoked]

    singles = playlist(uploads, RECOMMENDED_LIMIT)
    series = []
    seen = {uploads}
    for page in pages(ledger, "playlists", channelId=owner, part="snippet,status,contentDetails"):
        for row in page:
            pid, snippet = row["id"], row["snippet"]
            if (pid in seen or not PLAYLIST.fullmatch(pid) or snippet["channelId"] != owner
                    or row["status"].get("privacyStatus") != "public"
                    or row["contentDetails"]["itemCount"] < 2 or not COURSE.search(snippet["title"])):
                continue
            seen.add(pid)
            try:
                episodes = playlist(pid)
            except Deferred as exc:
                if str(exc) == "missing":
                    continue
                raise
            if len(episodes) >= 2:
                series.append(dict(id=pid, title=snippet["title"], platform="youtube",
                                   account_id=owner, episodes=episodes))
            else:
                singles.extend(episodes)
    return singles, series
