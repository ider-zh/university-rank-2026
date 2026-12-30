"""School editorial references. Each allowed post binds a school, a channel and a work."""
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .youtube import iso

# Exact reviewed destinations only. A host suffix or an ordinary shared link is insufficient.
APPROVED = {
    ("Q39913", "youtube", "UCJ_3L5ElVq7fI0AAB91tfng", "LcZMk_73fzA"): (
        "https://www.snu.ac.kr/snunow/press?bbsidx=146226&md=v",
        "https://www.snu.ac.kr/snunow/snu_media/social_media",
        "https://youtu.be/LcZMk_73fzA",
        "2024-03-06",
    )
}

PICKS = (
    ("t6wRxOufGhs", "Population change and pensions"),
    ("-aokUzG0XWY", "Fairness and performance pay"),
    ("IL1DmJIP1hI", "Climate change"),
    ("fAvaeFpk8Bw", "Developing the Nuri rocket"),
)


class Selection(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    qid: Literal["Q39913"]
    platform: Literal["youtube"]
    account_id: Literal["UCJ_3L5ElVq7fI0AAB91tfng"]
    id: Literal["PLXY68w-grSxuuZTVuHufEYzLlV0pHzDDc"]
    url: Literal["https://en.snu.ac.kr/snunow/snu_media/news?bbsidx=138633&md=v"]
    original_url: Literal["https://people.snu.ac.kr/69/10"]
    published_date: Literal["2022-11-07"]
    review_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    links: list[str]
    observed_at: datetime
    expires_at: datetime

    def project(self, account, now):
        if (account.key != (self.qid, self.platform, self.account_id)
                or account.review_digest != self.review_digest or not account.current(now)
                or self.links != ["https://youtu.be/" + vid for vid, _ in PICKS]
                or not (self.observed_at.tzinfo and self.expires_at.tzinfo)
                or not self.observed_at <= now < self.expires_at <= self.observed_at + timedelta(days=7)):
            return None
        expiry = min(datetime.fromisoformat(account.expires_at), self.expires_at)
        common = dict(platform=self.platform, account_id=self.account_id, source_kind="university_article",
                      public=True, authorized=True, expires_at=iso(expiry), published_at=None,
                      thumbnail_url=None, duration_seconds=None, embeddable=False)
        episodes = [dict(common, kind="single", id=vid, title=title, episode_count=1,
                         url="https://www.youtube.com/watch?v=" + vid) for vid, title in PICKS]
        card = dict(common, kind="series", id=self.id, title="SNU Catch", url=self.url,
                    published_date=self.published_date, episode_count=None, selected_count=len(episodes))
        return card, dict(card, episodes=episodes)


class Article(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    qid: str
    platform: Literal["youtube", "bilibili"]
    account_id: str
    id: str
    title: str = Field(min_length=1, max_length=300)
    url: str
    hostname: str
    source_kind: Literal["university_article"]
    channel_directory: str
    linked_url: str
    published_date: date
    observed_at: datetime
    expires_at: datetime
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    directory_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    review_digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    def card(self, account, now):
        target = APPROVED.get((*account.key, self.id))
        if (account.key != (self.qid, self.platform, self.account_id)
                or account.review_digest != self.review_digest or not account.current(now)
                or target != (self.url, self.channel_directory, self.linked_url, self.published_date.isoformat())
                or self.hostname != self.url.split("/")[2] or not self.title.strip()
                or not (self.observed_at.tzinfo and self.expires_at.tzinfo)
                or not self.observed_at <= now < self.expires_at <= self.observed_at + timedelta(days=7)):
            return None
        expiry = min(datetime.fromisoformat(account.expires_at), self.expires_at)
        return dict(kind="single", source_kind=self.source_kind, platform=self.platform, id=self.id,
                    title=self.title, url=self.url, thumbnail_url=None, published_at=None,
                    published_date=self.published_date.isoformat(), duration_seconds=None,
                    embeddable=False, episode_count=1, account_id=self.account_id, public=True,
                    authorized=True, expires_at=iso(expiry))
