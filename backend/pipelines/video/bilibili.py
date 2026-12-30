"""Consume an authorized archive export with the school's independently captured links."""
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, PositiveInt

from .youtube import iso


class Part(BaseModel):
    model_config = ConfigDict(strict=True)
    cid: PositiveInt = Field(le=9007199254740991)
    part: PositiveInt
    title: str = Field(min_length=1)
    duration_seconds: PositiveInt


class Archive(BaseModel):
    model_config = ConfigDict(strict=True)
    uid: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    bvid: str = Field(pattern=r"^BV[A-Za-z0-9]{10}$")
    title: str = Field(min_length=1)
    published_at: AwareDatetime
    expires_at: AwareDatetime
    public: bool
    authorized: bool
    grant_ref: str = Field(min_length=1)
    school_page: str
    linked_url: str
    pages: list[Part] = Field(min_length=1)
    season_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,19}$")
    season_title: str | None = None
    season_position: PositiveInt | None = None
    thumbnail_url: str | None = None


def collect(account, archives, now: datetime):
    singles, groups, seen = [], {}, set()
    for row in archives:
        if row.uid != account.account_id:
            continue
        page = urlsplit(row.school_page)
        url = "https://www.bilibili.com/video/" + row.bvid
        if (not row.public or not row.authorized or not row.grant_ref.strip()
                or row.expires_at <= now or row.published_at > now
                or page.scheme != "https" or page.username or page.password
                or f"site:{page.hostname}" not in account.evidence_refs or not page.hostname
                or row.linked_url.rstrip("/") != url):
            continue
        if row.bvid in seen or len({p.cid for p in row.pages}) != len(row.pages):
            raise ValueError("duplicate archive")
        seen.add(row.bvid)
        cover = row.thumbnail_url
        if cover and not re.fullmatch(r"https://(?:api\.unirank\.net|cdn\.knogen\.com:10444)"
                                      r"/[A-Za-z0-9/_-]+\.(jpg|png|webp)", cover):
            cover = None
        multi = len(row.pages) > 1
        items = []
        for index, p in enumerate(sorted(row.pages, key=lambda p: p.part), 1):
            if index != p.part:
                raise ValueError("non-contiguous parts")
            items.append(dict(kind="single", platform="bilibili", account_id=row.uid,
                              id=row.bvid, **(dict(cid=p.cid, part=p.part) if multi else {}),
                              title=p.title if multi else row.title,
                              url=url + (f"?p={p.part}" if multi else ""), thumbnail_url=cover,
                              published_at=iso(row.published_at), duration_seconds=p.duration_seconds,
                              embeddable=False, episode_count=1, public=True, authorized=True,
                              expires_at=iso(min(row.expires_at, now + timedelta(days=1)))))
        if row.season_id and row.season_title and row.season_position:
            sid = "bili_" + row.season_id
            title, positions = groups.setdefault(sid, (row.season_title, {}))
            if title != row.season_title or row.season_position in positions:
                raise ValueError("season conflict")
            positions[row.season_position] = items
        elif multi:
            groups[row.bvid] = (row.title, {1: items})
        else:
            singles.extend(items)
    series = []
    for sid, (title, positions) in groups.items():
        episodes = [e for pos in sorted(positions) for e in positions[pos]]
        if len(episodes) < 2:
            singles.extend(episodes)
            continue
        series.append(dict(id=sid, title=title, platform="bilibili",
                           account_id=account.account_id, episodes=episodes))
    return singles, series
