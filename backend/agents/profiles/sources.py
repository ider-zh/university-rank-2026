"""220 content-gate client with revision-keyed 227 cache and offline replay.

Reuses the existing gate contract:

* GET /wikidata/sitelinks?qid=...
* GET /wiki/<lang>/title/<title>[?revision=<id>]

The gate is reachable from 227; this module performs no direct Wikimedia
calls and stores no credentials. Cache payloads are the same shape as the
item-101/r2 extractor caches so already-captured pages are reused.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

from backend.pipelines.wiki.adapters import NoRedirect

from . import GATE_URL

USER_AGENT = "UniRankSchoolProfile134/1.0 (+227 evidence-bound profiles)"


class SourceError(RuntimeError):
    pass


class MissingPage(SourceError):
    pass


def cache_key(language: str, title: str, revision_id: int) -> str:
    return hashlib.sha256(f"{language}\0{title}\0{revision_id}".encode("utf-8")).hexdigest()


@dataclass
class WikiPage:
    language: str
    title: str
    page_id: int
    revision_id: int
    retrieved_at: str
    timestamp: str | None
    wikitext: str
    qid: str
    from_cache: bool = False

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.wikitext.encode("utf-8")).hexdigest()

    @property
    def url(self) -> str:
        return f"https://{self.language}.wikipedia.org/w/index.php?oldid={self.revision_id}"


def _atomic_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _links(data: dict, qid: str, *, cached: bool) -> dict[str, str]:
    if data.get("qid", data.get("id", qid if cached else None)) != qid:
        raise SourceError("sitelink QID mismatch")
    out = {}
    for site, value in (data.get("sitelinks") or {}).items():
        title = value.get("title") if isinstance(value, dict) else value
        if not site.endswith("wiki") and not cached:
            continue
        lang = site.removesuffix("wiki").replace("_", "-")
        if not lang.isalpha() or "-" in lang:
            continue
        if not isinstance(title, str) or not title or out.get(lang, title) != title:
            raise SourceError("invalid sitelink")
        out[lang] = title
    return out


class GateClient:
    """Live 220 gate; conservative single in-flight request and 429 backoff."""

    version = "school-profile-gate-v1"

    def __init__(self, gate: str = GATE_URL, timeout: int = 60, min_interval: float = 1.0):
        self.gate = gate.rstrip("/")
        self.timeout = timeout
        self.min_interval = min_interval
        self._last = 0.0
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.requests: list[list] = []

    def _wait(self) -> None:
        dt = time.monotonic() - self._last
        if dt < self.min_interval:
            time.sleep(self.min_interval - dt)
        self._last = time.monotonic()

    def _get(self, path: str) -> dict:
        self._wait()
        req = Request(self.gate + path, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                if resp.headers.get("X-Cache") == "STALE":
                    raise SourceError("stale response")
                self.requests.append([path, resp.status])
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            self.requests.append([path, exc.code])
            if exc.code == 404:
                raise MissingPage(path) from None
            if exc.code == 429:
                retry = exc.headers.get("Retry-After", "5")
                try:
                    delay = max(1.0, min(float(retry), 30.0))
                except ValueError:
                    delay = 5.0
                time.sleep(delay)
                with self.opener.open(req, timeout=self.timeout) as resp:
                    if resp.headers.get("X-Cache") == "STALE":
                        raise SourceError("stale response")
                    self.requests.append([path, resp.status])
                    return json.loads(resp.read().decode("utf-8"))
            raise SourceError(f"gate HTTP {exc.code}") from None

    def sitelinks(self, qid: str) -> dict[str, str]:
        data = self._get("/wikidata/sitelinks?qid=" + quote(qid))
        return _links(data, qid, cached=False)

    def page(self, language: str, title: str, revision: int | None = None) -> WikiPage:
        path = f"/wiki/{language}/title/" + quote(title, safe="")
        if revision:
            path += f"?revision={revision}"
        data = self._get(path)
        if data.get("lang") != language or data.get("content_format") != "wikitext":
            raise SourceError("gate page format mismatch")
        if data["title"].replace("_", " ") != title.replace("_", " "):
            raise SourceError("gate title mismatch")
        if int(data.get("pageid") or 0) <= 0 or int(data.get("revid") or 0) <= 0:
            raise SourceError("gate page identity missing")
        return WikiPage(
            language=language,
            title=data["title"],
            page_id=int(data["pageid"]),
            revision_id=int(data["revid"]),
            retrieved_at=data.get("fetched_at", ""),
            timestamp=data.get("timestamp"),
            wikitext=data["content"],
            qid="",
        )


class CachedSources:
    """Revision-keyed cache plus optional offline replay.

    ``replay=True`` never touches the network; missing pages raise so the
    pipeline can record a source gap instead of fetching during verification.
    """

    def __init__(self, cache_dir: str | Path, client: GateClient | None = None, replay: bool = False):
        self.dir = Path(cache_dir)
        self.client = client
        self.replay = replay
        self.hits = 0
        self.misses = 0

    def _path(self, lang: str, title: str, rev: int) -> Path:
        return self.dir / "wikipedia" / lang / f"{cache_key(lang, title, rev)}.json"

    def _index(self) -> dict:
        p = self.dir / "wikipedia" / "_index.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    def sitelinks(self, qid: str) -> dict[str, str]:
        p = self.dir / "wikidata" / f"{qid}.json"
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            return _links(data, qid, cached=True)
        if self.replay or self.client is None:
            raise MissingPage(f"no cached sitelinks for {qid}")
        links = self.client.sitelinks(qid)
        _atomic_json(p, {"qid": qid, "sitelinks": links})
        return links

    def get(self, qid: str, lang: str, title: str | None = None, revision: int | None = None) -> WikiPage:
        if title is None:
            title = self.sitelinks(qid).get(lang)
            if not title:
                raise MissingPage(f"{qid} has no {lang} sitelink")

        # Pinned revision file (operator/scan supplied).
        pin_path = self.dir / "pins" / f"{qid}.json"
        if revision is None and pin_path.is_file():
            pins = json.loads(pin_path.read_text(encoding="utf-8"))
            if pins.get("qid", qid) != qid:
                raise SourceError("pin subject mismatch")
            revision = pins["revisions"].get(lang)
        if revision is not None and (type(revision) is not int or revision < 1):
            raise SourceError("invalid pinned revision")

        if revision:
            path = self._path(lang, title, revision)
            if path.is_file():
                payload = json.loads(path.read_text(encoding="utf-8"))
                self.hits += 1
                if (payload["revision_id"], payload["title"], payload["language"]) != (
                    revision,
                    title,
                    lang,
                ):
                    raise SourceError("pinned source mismatch")
                return self._from_payload(payload, qid, cached=True)
            if self.replay or self.client is None:
                raise MissingPage("pinned revision is absent")

        if self.replay or self.client is None:
            # Fall back to newest cached file for this title.
            newest = self._newest_for_title(lang, title)
            if newest:
                self.hits += 1
                return self._from_payload(newest, qid, cached=True)
            raise MissingPage(f"replay cache miss {lang}:{title}")

        self.misses += 1
        page = self.client.page(lang, title, revision)
        page.qid = qid
        if revision and page.revision_id != revision:
            raise SourceError("revision changed during fetch; not cached")
        payload = {
            "language": page.language,
            "title": page.title,
            "page_id": page.page_id,
            "revision_id": page.revision_id,
            "retrieved_at": page.retrieved_at,
            "revision_timestamp": page.timestamp,
            "wikitext": page.wikitext,
            "body_sha256": page.sha256,
            "qid": qid,
            "source": GateClient.version,
        }
        _atomic_json(self._path(lang, page.title, page.revision_id), payload)
        index = self._index()
        index[f"{lang}\0{page.title}"] = page.revision_id
        _atomic_json(self.dir / "wikipedia" / "_index.json", index)
        return page

    def _newest_for_title(self, lang: str, title: str) -> dict | None:
        d = self.dir / "wikipedia" / lang
        if not d.is_dir():
            return None
        best = None
        for f in d.glob("*.json"):
            try:
                p = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if p.get("title") != title:
                continue
            if p.get("language") != lang or f != self._path(lang, title, p["revision_id"]):
                raise SourceError("source index mismatch")
            if best is None or p["revision_id"] > best["revision_id"]:
                best = p
        return best

    @staticmethod
    def _from_payload(payload: dict, qid: str, cached: bool) -> WikiPage:
        if payload.get("qid", qid) != qid:
            raise SourceError("cached subject mismatch")

        body = payload["wikitext"]
        if (
            payload.get("body_sha256")
            and payload["body_sha256"] != hashlib.sha256(body.encode()).hexdigest()
        ):
            raise SourceError("cached body checksum mismatch")
        return WikiPage(
            language=payload["language"],
            title=payload["title"],
            page_id=int(payload["page_id"]),
            revision_id=int(payload["revision_id"]),
            retrieved_at=payload.get("retrieved_at", ""),
            timestamp=payload.get("revision_timestamp"),
            wikitext=body,
            qid=payload.get("qid") or qid,
            from_cache=cached,
        )
