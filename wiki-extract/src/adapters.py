"""Replaceable 220 adapters, a 227-side revision-keyed body cache, and the pinned extractor.

* 220 returns Wikipedia wikitext and QID -> sitelink mappings only.
* 227 caches raw wikitext keyed by (language, title, oldid) with content hash
  and capture time, enabling offline replay and checkpoint resume.
* Single conservative queue; HTTP 429 uses Retry-After, never concurrent retry.

No credential, token or proxy key lives in this package or its reports.
"""

from __future__ import annotations

import copy
import hashlib
import html as html_mod
import json
import os
import re
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import math
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .atomicio import atomic_write_text
from .cache_locks import CacheKeyLocks

PINNED_MODEL = "newapi/qwen4-35b-a3b"
DEFAULT_USER_AGENT = "UniRankWikiExtract/1.0 (+227 body extraction; evidence-bound)"


class AdapterError(Exception):
    pass


class MissingPage(AdapterError):
    pass


class RateLimited(AdapterError):
    def __init__(self, message: str, retry_after: float = 1.0):
        super().__init__(message)
        self.retry_after = retry_after


class QidMismatch(AdapterError):
    pass


@dataclass(frozen=True)
class Page:
    language: str
    title: str
    page_id: int
    revision_id: int
    source_url: str
    retrieved_at: str
    body: str
    body_sha256: str
    body_format: str = "wikitext"
    qid: str | None = None
    redirected_from: str | None = None
    from_cache: bool = False
    revision_timestamp: str | None = None

    @classmethod
    def from_payload(cls, payload: dict, from_cache: bool = False) -> "Page":
        body = payload.get("wikitext") or payload.get("html") or ""
        if not isinstance(body, str) or not body.strip():
            raise AdapterError("page payload has no body text")
        if "body_sha256" in payload and hashlib.sha256(body.encode()).hexdigest() != payload["body_sha256"]:
            raise AdapterError("cached body checksum mismatch")
        revision = int(payload["revision_id"])
        language = payload["language"].lower()
        return cls(
            language=language,
            title=payload["title"],
            page_id=int(payload["page_id"]),
            revision_id=revision,
            source_url=f"https://{language}.wikipedia.org/w/index.php?oldid={revision}",
            retrieved_at=payload["retrieved_at"].replace("+00:00", "Z"),
            body=body,
            body_sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(),
            body_format="wikitext" if "wikitext" in payload else "parsed-html(deprecated)",
            qid=payload.get("qid"),
            redirected_from=payload.get("redirected_from"),
            from_cache=from_cache,
            revision_timestamp=payload.get("revision_timestamp"),
        )


def cache_key(language: str, title: str, revision_id: int) -> str:
    return hashlib.sha256(f"{language}\0{title}\0{revision_id}".encode("utf-8")).hexdigest()


class RateLimiter:
    """Single conservative queue with one Retry-After backoff, never concurrent."""

    def __init__(self, min_interval: float = 1.0, max_retries: int = 0):
        if min_interval < 0 or max_retries not in (0, 1):
            raise ValueError("invalid rate-limit configuration")
        self.min_interval = min_interval
        self.max_retries = max_retries
        self._last = 0.0
        self.events = 0
        self.retries_used = 0

    def wait(self) -> None:
        if self.min_interval <= 0:
            return
        elapsed = time.monotonic() - self._last
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last = time.monotonic()

    def backoff(self, retry_after: float) -> bool:
        self.events += 1
        if retry_after > 30 or self.max_retries < 1 or self.retries_used >= self.max_retries:
            return False
        self.retries_used += 1
        time.sleep(max(0.0, float(retry_after)))
        self._last = time.monotonic()
        return True


class Fixture220Adapter:
    """Deterministic offline stand-in for the 220 proxy (development only)."""

    version = "fixture-220-v1"

    def __init__(self, path: str | Path):
        self.data = json.loads(Path(path).read_text(encoding="utf-8"))

    def get_wikidata(self, qid: str) -> dict:
        entity = self.data.get("wikidata", {}).get(qid)
        if entity is None:
            raise AdapterError(f"fixture has no Wikidata mapping for {qid}")
        return copy.deepcopy(entity)

    def peek_revision(self, language: str, title: str) -> int:
        record = self.data.get("wikipedia", {}).get(f"{language.lower()}|{title}")
        if record is None or record.get("missing"):
            raise MissingPage(f"fixture has no {language} page titled {title!r}")
        return int(record["revision_id"])

    def get_wikipedia(self, language: str, title: str) -> Page:
        record = self.data.get("wikipedia", {}).get(f"{language.lower()}|{title}")
        if record is None or record.get("missing"):
            raise MissingPage(f"fixture has no {language} page titled {title!r}")
        return Page.from_payload(record)


class Replay220Adapter:
    """Reads only the 227 cache, never the network (offline replay)."""

    version = "replay-cache-v1"

    def __init__(self, cache_dir: str | Path):
        self.cache_dir = Path(cache_dir)

    def get_wikidata(self, qid: str) -> dict:
        path = self.cache_dir / "wikidata" / f"{qid}.json"
        if not path.is_file():
            raise AdapterError(f"replay cache missing Wikidata mapping for {qid}")
        return json.loads(path.read_text(encoding="utf-8"))

    def peek_revision(self, language: str, title: str) -> int:
        index_path = self.cache_dir / "wikipedia" / "_index.json"
        if index_path.is_file():
            index = json.loads(index_path.read_text(encoding="utf-8"))
            revision = index.get(f"{language.lower()}\0{title}")
            if revision:
                return int(revision)
        for path in (self.cache_dir / "wikipedia" / language).glob("*.json"):
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("title") == title or payload.get("redirected_from") == title:
                return int(payload["revision_id"])
        raise MissingPage(f"replay cache missing {language} page {title!r}")

    def get_wikipedia(self, language: str, title: str) -> Page:
        revision = self.peek_revision(language, title)
        path = self.cache_dir / "wikipedia" / language / f"{cache_key(language, title, revision)}.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("missing"):
            raise MissingPage(f"cached {language} page {title!r} is marked missing")
        if payload["revision_id"] != revision or payload["language"] != language or title not in (
                payload["title"], payload.get("redirected_from")):
            raise AdapterError("replay page mismatch")
        return Page.from_payload(payload, from_cache=True)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise AdapterError("gate redirect refused")


class Http220Adapter:
    """227 only. No environment proxies, redirects or direct Wikimedia fallback."""

    version = "http-220-content-v2"
    gate = "http://192.168.1.220:8899"

    def __init__(self, base_url=None, timeout=60, limiter=None, pins=None):
        if (base_url or os.getenv("UNIRANK_220_BASE_URL") or self.gate).rstrip("/") != self.gate:
            raise AdapterError("unrecognized 220 gate")
        self.timeout = timeout
        self.limiter = limiter or RateLimiter()
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.pins = pins or {}
        self.pages = {}
        self.requests = []
        self.deferred_until = 0

    def reset_round(self) -> None:
        """Drop pins/pages from a previous discovery round.

        Stale pins (a revision changed since the last scan) must never bind a
        new fetch, so every fresh scan round starts from an empty mapping.
        """
        self.pins = {}
        self.pages = {}
        self.deferred_until = 0
        self.requests = []

    def _get(self, path):
        if self.deferred_until > time.time():
            raise RateLimited("220 queue deferred until Retry-After expires", self.deferred_until - time.time())
        request = Request(self.gate + path, headers={"User-Agent": DEFAULT_USER_AGENT})
        self.limiter.retries_used = 0
        while True:
            self.limiter.wait()
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    self.requests.append([path, response.status, response.headers.get("X-Cache")])
                    return json.load(response)
            except HTTPError as exc:
                self.requests.append([path, exc.code, exc.headers.get("X-Cache")])
                if exc.code == 404:
                    raise MissingPage("220 returned 404") from None
                if exc.code != 429:
                    raise AdapterError(f"220 HTTP {exc.code}") from None
                retry = exc.headers.get("Retry-After", "2")
                try:
                    delay = max(1, int(retry))
                except ValueError:
                    try:
                        delay = max(1, math.ceil(parsedate_to_datetime(retry).timestamp() - time.time()))
                    except (TypeError, ValueError, OverflowError):
                        delay = 2
                if self.limiter.backoff(delay):
                    continue
                self.deferred_until = time.time() + delay
                raise RateLimited(f"220 HTTP 429, defer for {delay}s", delay) from None

    def get_wikidata(self, qid):
        response = self._get("/wikidata/sitelinks?qid=" + quote(qid))
        if response.get("qid") != qid:
            raise QidMismatch("wrong mapping subject")
        entity = {"id": qid, "sitelinks": {site: {"title": title} for site, title in response["sitelinks"].items()
                                          if isinstance(title, str) and site.endswith("wiki")}, "source": self.version}
        return self.bind(qid, entity)

    def bind(self, qid, entity):
        if entity["id"] != qid or entity.get("source") != self.version:
            raise QidMismatch("unverified mapping cache")
        for site, item in entity["sitelinks"].items():
            title = item["title"]
            if isinstance(title, str) and site.endswith("wiki"):
                lang = site[:-4].replace("_", "-")
                self.pages[lang, title] = (qid, self.pins.get(qid, {}).get(lang))
        return entity

    def peek_revision(self, language, title):
        return self.pages[language, title][1]

    def get_wikipedia(self, language, title):
        qid, revision = self.pages[language, title]
        path = f"/wiki/{language}/title/" + quote(title, safe="")
        if revision:
            path += f"?revision={revision}"
        data = self._get(path)
        if (data.get("lang") != language or data["title"].replace("_", " ") != title.replace("_", " ")
                or data.get("content_format") != "wikitext" or int(data["pageid"]) <= 0
                or int(data["revid"]) <= 0 or (revision and int(data["revid"]) != revision)):
            raise AdapterError("220 page identity, revision or format mismatch")
        return Page.from_payload(dict(language=language, title=title, qid=qid,
                                      page_id=data["pageid"], revision_id=data["revid"],
                                      wikitext=data["content"], retrieved_at=data["fetched_at"],
                                      revision_timestamp=data["timestamp"]))


class CachedWikipediaAdapter:
    """227 request-layer cache keyed by (language, title, oldid)."""

    def __init__(self, inner, cache_dir: str | Path, limiter: RateLimiter | None = None,
                 *, owner: str = "cached-wikipedia", lock_wait: float | None = None):
        self.inner = inner
        self.version = inner.version
        self.cache_dir = Path(cache_dir)
        self.limiter = limiter
        self.cache_hits = 0
        self.cache_misses = 0
        self._events = 0
        # Cross-process per-key locks.  The small index RMW gets its own lock;
        # network fetches are serialized only for the same title.
        wait_kwargs = {} if lock_wait is None else {"wait": lock_wait}
        self._locks = CacheKeyLocks(self.cache_dir / ".locks", owner, **wait_kwargs)

    @property
    def rate_limit_events(self):
        return self.inner.limiter.events if isinstance(self.inner, Http220Adapter) else self._events

    @staticmethod
    def _read_json(path: Path) -> dict:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # A replaced file is never partially written; this only handles an
            # externally truncated/corrupt file. Callers refetch and overwrite.
            return {}

    def get_wikidata(self, qid: str) -> dict:
        mapping = self.cache_dir / "wikidata" / f"{qid}.json"
        if isinstance(self.inner, Http220Adapter) and self.inner.pins.get(qid) and mapping.is_file():
            return self.inner.bind(qid, self._read_json(mapping))
        with self._locks.acquire("wikidata", qid):
            if isinstance(self.inner, Http220Adapter) and self.inner.pins.get(qid) and mapping.is_file():
                entity = self._read_json(mapping)
                if entity:
                    return self.inner.bind(qid, entity)
            entity = self.inner.get_wikidata(qid)
            atomic_write_text(
                mapping, json.dumps(entity, ensure_ascii=False, sort_keys=True)
            )
            if isinstance(self.inner, Http220Adapter):
                return self.inner.bind(qid, entity)
            return entity

    def _path(self, language: str, title: str, revision: int) -> Path:
        return self.cache_dir / "wikipedia" / language / f"{cache_key(language, title, revision)}.json"

    def get_wikipedia(self, language: str, title: str) -> Page:
        # Peek + body fetch + cache commit for one title form a same-key
        # single-flight section. Other schools and the model phase never take
        # this lock.
        lock_key = f"{language.lower()}\0{title}"
        with self._locks.acquire("wikipedia-title", lock_key):
            return self._get_wikipedia_locked(language, title)

    def _get_wikipedia_locked(self, language: str, title: str) -> Page:
        revision = self.inner.peek_revision(language, title)
        path = self._path(language, title, revision) if revision else None
        if path and path.is_file():
            payload = self._read_json(path)
            if not payload:
                # Fall through to refetch instead of raising on a corrupt cache.
                pass
            elif (payload["language"], payload["title"], payload["revision_id"]) != (language, title, revision):
                raise AdapterError("cached page identity mismatch")
            elif isinstance(self.inner, Http220Adapter) and payload.get("source") != self.inner.version:
                raise AdapterError("mixed fixture/live cache")
            else:
                self.cache_hits += 1
                return Page.from_payload(payload, from_cache=True)
        self.cache_misses += 1
        if self.limiter and not isinstance(self.inner, Http220Adapter):
            self.limiter.wait()
        try:
            page = self.inner.get_wikipedia(language, title)
        except RateLimited:
            self._events += 1
            raise
        if revision and page.revision_id != revision:
            raise AdapterError("revision changed between metadata and body fetch; no cache write")
        path = self._path(language, title, page.revision_id)
        payload = {
            "source": self.version, "revision_timestamp": page.revision_timestamp,
            "language": page.language, "title": page.title, "page_id": page.page_id,
            "revision_id": page.revision_id, "retrieved_at": page.retrieved_at,
            "wikitext": page.body, "body_sha256": page.body_sha256,
            "qid": page.qid, "redirected_from": page.redirected_from,
        }
        atomic_write_text(path, json.dumps(payload, ensure_ascii=False, sort_keys=True))
        index_path = self.cache_dir / "wikipedia" / "_index.json"
        index_key = f"{language.lower()}\0{title}"
        with self._locks.acquire("wikipedia-index", "_index.json"):
            index = self._read_json(index_path) if index_path.is_file() else {}
            index[index_key] = page.revision_id
            atomic_write_text(
                index_path, json.dumps(index, ensure_ascii=False, sort_keys=True)
            )
        return page


INJECTION_RE = re.compile(
    r"ignore (?:all |any )?(?:previous|prior|above) instructions|"
    r"忽略(?:之前|以上|前面).{0,12}(?:指令|要求)|system prompt|you must now",
    re.IGNORECASE,
)


class FixtureExtractionAdapter:
    """Deterministic extraction used by fixtures and offline replay."""

    version = "fixture-extract-v1"

    def extract(self, qid: str, blocks: list[dict]) -> dict:
        facts: list[dict] = []
        ignored = False
        for block in blocks:
            raw = block.get("body", "")
            if INJECTION_RE.search(raw):
                ignored = True
            text = html_mod.unescape(re.sub(r"<[^>]*>", " ", raw))
            text = re.sub(r"\s+", " ", text)
            for pattern, metric in (
                (r"(?:total\s+)?students?\D{0,30}([\d][\d,\s]*)\D{0,20}(\d{4})", "students.headcount"),
                (r"(?:在校学生|学生人数|students?)\D{0,20}([\d][\d,\s]*)\D{0,20}(\d{4})", "students.headcount"),
                (r"(?:studierende|faculty|academic staff|教师人数)\D{0,30}([\d][\d,\s]*)\D{0,20}(\d{4})", "faculty.headcount"),
            ):
                for match in re.finditer(pattern, text, re.IGNORECASE):
                    value = int(match.group(1).replace(",", "").replace(" ", ""))
                    facts.append({
                        "metric": metric,
                        "value": value,
                        "unit": "person",
                        "scope": "institution",
                        "year": int(match.group(2)),
                        "excerpt": match.group(0).strip()[:400],
                        "language": block.get("language"),
                        "evidence_id": block.get("evidence_id"),
                    })
        return {"facts": facts, "untrusted_instructions_ignored": ignored}


class OpenCodeExtractionAdapter:
    """Run on 227 itself, with a read-only replay mode."""

    version = "opencode-local-v2"

    def __init__(self, cache=None, replay=False, model=PINNED_MODEL):
        if model != PINNED_MODEL:
            raise AdapterError("only the pinned 227 local model is permitted")
        self.cache = cache
        self.replay = replay

    def extract(self, qid, blocks):
        from .model import extract_facts
        return extract_facts(qid, blocks, self.cache, self.replay)
