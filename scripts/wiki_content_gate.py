#!/usr/bin/env python3
"""220-side restricted Wikimedia content gateway for 227.

Serves Wikipedia article bodies (wikitext) and Wikidata QID->sitelinks
mapping over LAN HTTP. 220 itself fetches from Wikimedia through the
existing local mihomo proxy, so no client TLS tunnel is decrypted and no
generic/open proxy is exposed. Stdlib only.

No credentials live in this file. The upstream proxy URL is a local,
unauthenticated loopback endpoint; the gateway stores no secrets and logs
no secrets.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import math
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    "listen_host": "192.168.1.220",
    "listen_port": 8899,
    "allowed_clients": ["192.168.1.227"],
    # Local, unauthenticated mihomo mixed port on 220. No credentials.
    "upstream_proxy": "http://127.0.0.1:7890",
    "user_agent": "UnivRankWikiGate/1.0 (university-rank-2026; LAN-only; contact: internal)",
    "cache_dir": "/home/ider/.local/state/wiki-gate-220/cache",
    "content_ttl_seconds": 604800,
    "soft_ttl_seconds": 3600,
    "negative_ttl_seconds": 600,
    "rate_per_second": 4.0,
    "rate_burst": 8,
    "max_upstream_attempts": 3,
    "request_timeout_seconds": 20,
    "log_file": "/home/ider/.local/state/wiki-gate-220/gate.log",
}

LANG_RE = re.compile(r"^[a-z]{2,12}(-[a-z0-9]+)*$")
QID_RE = re.compile(r"^Q[0-9]+$")
PAGEID_RE = re.compile(r"^[0-9]{1,15}$")
REV_RE = re.compile(r"^[0-9]{1,15}$")


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Bucket:
    """Per-domain token bucket."""

    def __init__(self, rate: float, burst: int) -> None:
        self.rate = float(rate)
        self.capacity = float(burst)
        self.tokens = float(burst)
        self.updated = time.monotonic()
        self.lock = threading.Lock()

    def take(self) -> float:
        """Return 0.0 if a token was taken, else seconds until one is available."""
        with self.lock:
            now = time.monotonic()
            self.tokens = min(
                self.capacity, self.tokens + (now - self.updated) * self.rate
            )
            self.updated = now
            if self.tokens >= 1.0:
                self.tokens -= 1.0
                return 0.0
            return (1.0 - self.tokens) / self.rate


@dataclass
class Stats:
    started: float = field(default_factory=time.monotonic)
    requests: int = 0
    hit: int = 0
    miss: int = 0
    revalidated: int = 0
    negative: int = 0
    stale_served: int = 0
    upstream_429: int = 0
    rate_limited: int = 0
    forbidden: int = 0
    upstream_errors: int = 0
    domain_fetches: dict[str, int] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def bump(self, name: str, domain: str | None = None) -> None:
        with self.lock:
            setattr(self, name, getattr(self, name) + 1)
            if domain and name in ("miss", "revalidated"):
                self.domain_fetches[domain] = self.domain_fetches.get(domain, 0) + 1

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            data = {
                key: getattr(self, key)
                for key in (
                    "requests",
                    "hit",
                    "miss",
                    "revalidated",
                    "negative",
                    "stale_served",
                    "upstream_429",
                    "rate_limited",
                    "forbidden",
                    "upstream_errors",
                )
            }
            data["domain_fetches"] = dict(self.domain_fetches)
            data["uptime_seconds"] = round(time.monotonic() - self.started, 1)
            return data


class Gate:
    def __init__(self, config: dict[str, Any]) -> None:
        self.cfg = dict(DEFAULT_CONFIG)
        self.cfg.update(config)
        self.stats = Stats()
        self.buckets: dict[str, Bucket] = {}
        self.buckets_lock = threading.Lock()
        self.inflight: dict[str, threading.Event] = {}
        self.inflight_lock = threading.Lock()
        os.makedirs(self.cfg["cache_dir"], exist_ok=True)
        log_dir = os.path.dirname(self.cfg["log_file"])
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        self.proxy_opener = self._build_opener()

    def _build_opener(self) -> urllib.request.OpenerDirector:
        proxy = self.cfg.get("upstream_proxy")
        if proxy:
            handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        else:
            handler = urllib.request.ProxyHandler({})
        return urllib.request.build_opener(handler)

    # ---- ACL -----------------------------------------------------------
    def client_allowed(self, client_ip: str) -> bool:
        try:
            addr = ipaddress.ip_address(client_ip)
        except ValueError:
            return False
        for entry in self.cfg["allowed_clients"]:
            try:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            except ValueError:
                continue
        return False

    # ---- cache ---------------------------------------------------------
    def _cache_path(self, key: str) -> str:
        return os.path.join(self.cfg["cache_dir"], key[:2], key + ".json")

    def _read_cache(self, key: str) -> dict[str, Any] | None:
        path = self._cache_path(key)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def _write_cache(self, key: str, record: dict[str, Any]) -> None:
        path = self._cache_path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.tmp.{threading.get_ident()}.{random.random():.6f}"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(record, fh, ensure_ascii=False)
        try:
            # A concurrent Windows reader can briefly prevent atomic replacement.
            for attempt in range(7):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError as exc:
                    if getattr(exc, "winerror", None) not in (5, 32) or attempt == 6:
                        raise
                    time.sleep(0.01 * 2**attempt)
        finally:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass

    @staticmethod
    def cache_key(namespace: str, params: dict[str, Any]) -> str:
        canonical = json.dumps(
            {"ns": namespace, **params}, sort_keys=True, ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    # ---- rate limit ----------------------------------------------------
    def _bucket(self, domain: str) -> Bucket:
        with self.buckets_lock:
            bucket = self.buckets.get(domain)
            if bucket is None:
                bucket = Bucket(self.cfg["rate_per_second"], self.cfg["rate_burst"])
                self.buckets[domain] = bucket
            return bucket

    def rate_wait(self, domain: str) -> float:
        return self._bucket(domain).take()

    # ---- upstream ------------------------------------------------------
    def _http_get(
        self, url: str, domain: str, extra_headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], bytes, str | None]:
        """Fetch one URL. Returns (status, headers, body, cache_status)."""
        headers = {
            "User-Agent": self.cfg["user_agent"],
            "Accept": "application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "en;q=0.8",
        }
        if extra_headers:
            headers.update(extra_headers)

        attempts = max(1, int(self.cfg["max_upstream_attempts"]))
        timeout = float(self.cfg["request_timeout_seconds"])
        last: tuple[int, dict[str, str], bytes, str | None] | None = None

        for attempt in range(attempts):
            wait = self.rate_wait(domain)
            if wait > 0:
                self.stats.bump("rate_limited", domain)
                return 429, {"Retry-After": str(max(1, math.ceil(wait)))}, b"", "RATE"

            req = urllib.request.Request(url, headers=headers, method="GET")
            try:
                with self.proxy_opener.open(req, timeout=timeout) as resp:
                    body = resp.read()
                    hdrs = {k.lower(): v for k, v in resp.headers.items()}
                    return resp.status, hdrs, body, None
            except urllib.error.HTTPError as exc:
                hdrs = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
                code = exc.code
                if code == 304:
                    return 304, hdrs, b"", None
                if code == 404:
                    return 404, hdrs, exc.read(), None
                if code == 429:
                    self.stats.bump("upstream_429", domain)
                    retry = hdrs.get("retry-after")
                    try:
                        delay = float(retry) if retry is not None else 2.0 ** attempt
                    except ValueError:
                        delay = 2.0 ** attempt
                    last = (429, hdrs, exc.read(), None)
                    if attempt + 1 < attempts:
                        time.sleep(min(max(delay, 0.0), 30.0) + random.uniform(0, 0.3))
                    continue
                if 500 <= code < 600:
                    last = (code, hdrs, exc.read(), None)
                    if attempt + 1 < attempts:
                        time.sleep(min(2.0 ** attempt, 20.0) + random.uniform(0, 0.3))
                    continue
                return code, hdrs, exc.read(), None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                self.stats.bump("upstream_errors", domain)
                last = (502, {}, str(exc).encode("utf-8", "replace"), None)
                if attempt + 1 < attempts:
                    time.sleep(min(2.0 ** attempt, 20.0) + random.uniform(0, 0.3))

        if last is not None:
            return last
        return 502, {}, b"upstream error", None

    def _conditional_headers(self, record: dict[str, Any] | None) -> dict[str, str]:
        result: dict[str, str] = {}
        if not record:
            return result
        etag = record.get("etag")
        last_modified = record.get("last_modified")
        if etag:
            result["If-None-Match"] = etag
        if last_modified:
            result["If-Modified-Since"] = last_modified
        return result

    def get_content(self, params: dict[str, Any]) -> tuple[int, dict[str, Any], str]:
        """Fetch/serve a Wikipedia article. Returns (status, payload, x_cache)."""
        lang = params["lang"]
        domain = f"{lang}.wikipedia.org"
        api = f"https://{domain}/w/api.php"
        query: dict[str, Any] = {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "prop": "revisions",
            "rvprop": "content|ids|timestamp",
            "rvslots": "main",
        }
        if params.get("revision"):
            query["revids"] = params["revision"]
        elif params.get("pageid"):
            query["pageids"] = params["pageid"]
        else:
            query["titles"] = params["title"]
        url = api + "?" + urllib.parse.urlencode(query)

        key = self.cache_key("wikipedia", params)
        x_cache = self._resolve(key, url, domain, parser="wikipedia", params=params)
        record = self._read_cache(key)
        if record is None:
            return 502, {"error": "cache_write_failed"}, "MISS"
        status = int(record["status"])
        x_cache = record.get("x_cache", x_cache)
        if status == 429:
            return 429, {
                "error": "rate_limited",
                "retry_after": record.get("retry_after"),
            }, x_cache
        if status == 404:
            return 404, {"error": "not_found", "lang": lang}, x_cache
        if status != 200:
            return status, {"error": "upstream_error"}, x_cache
        payload = {
            "lang": lang,
            "title": record.get("title"),
            "pageid": record.get("pageid"),
            "revid": record.get("revid"),
            "timestamp": record.get("timestamp"),
            "content": record.get("body"),
            "content_format": "wikitext",
            "target": domain,
            "cache": x_cache,
            "fetched_at": record.get("fetched_at"),
        }
        return 200, payload, x_cache

    def get_sitelinks(self, qid: str) -> tuple[int, dict[str, Any], str]:
        domain = "www.wikidata.org"
        url = (
            "https://www.wikidata.org/w/api.php?"
            + urllib.parse.urlencode(
                {
                    "action": "wbgetentities",
                    "props": "sitelinks",
                    "ids": qid,
                    "format": "json",
                }
            )
        )
        params = {"qid": qid}
        key = self.cache_key("wikidata-sitelinks", params)
        self._resolve(key, url, domain, parser="sitelinks", params=params)
        record = self._read_cache(key)
        if record is None:
            return 502, {"error": "cache_write_failed"}, "MISS"
        status = int(record["status"])
        x_cache = record.get("x_cache", "MISS")
        if status == 429:
            return 429, {
                "error": "rate_limited",
                "retry_after": record.get("retry_after"),
            }, x_cache
        if status == 404:
            return 404, {"error": "not_found", "qid": qid}, x_cache
        if status != 200:
            return status, {"error": "upstream_error"}, x_cache
        payload = {
            "qid": qid,
            "sitelinks": record.get("sitelinks", {}),
            "target": domain,
            "cache": x_cache,
            "fetched_at": record.get("fetched_at"),
        }
        return 200, payload, x_cache

    def _resolve(
        self,
        key: str,
        url: str,
        domain: str,
        parser: str,
        params: dict[str, Any],
    ) -> str:
        """Cache lookup + singleflight fetch/revalidation. Returns X-Cache value."""
        cached = self._read_cache(key)
        now = time.time()
        soft = float(self.cfg["soft_ttl_seconds"])
        hard = float(self.cfg["content_ttl_seconds"])

        if cached is not None:
            age = now - float(cached.get("cached_at", 0))
            status = int(cached.get("status", 0))
            neg_ttl = float(self.cfg["negative_ttl_seconds"])
            if status == 404 and age < neg_ttl:
                self.stats.bump("negative", domain)
                cached["x_cache"] = "NEG"
                self._write_cache(key, cached)
                return "NEG"
            if status == 200 and age < soft:
                self.stats.bump("hit", domain)
                cached["x_cache"] = "HIT"
                self._write_cache(key, cached)
                return "HIT"
            if status == 200 and age >= hard:
                cached = None  # fully expired

        # singleflight: coalesce concurrent requests for the same key
        with self.inflight_lock:
            event = self.inflight.get(key)
            if event is not None:
                waiter = event
            else:
                waiter = None
                self.inflight[key] = threading.Event()
        if waiter is not None:
            waiter.wait(timeout=float(self.cfg["request_timeout_seconds"]) + 35)
            fresh = self._read_cache(key)
            if fresh is not None and int(fresh.get("status", 0)) == 200:
                # coalesced requests are served from the just-written cache entry
                self.stats.bump("hit", domain)
                fresh["x_cache"] = "HIT"
                self._write_cache(key, fresh)
                return "HIT"
            if fresh is not None:
                return str(fresh.get("x_cache", "MISS"))
            return "MISS"

        try:
            return self._do_fetch(key, url, domain, parser, params, cached)
        finally:
            with self.inflight_lock:
                event = self.inflight.pop(key, None)
                if event is not None:
                    event.set()

    def _do_fetch(
        self,
        key: str,
        url: str,
        domain: str,
        parser: str,
        params: dict[str, Any],
        cached: dict[str, Any] | None,
    ) -> str:
        revalidating = cached is not None
        headers = self._conditional_headers(cached) if revalidating else {}
        status, resp_headers, body, cache_status = self._http_get(url, domain, headers)

        if cache_status == "RATE":
            # client-facing rate limit; do not overwrite a good cache entry
            if cached is not None:
                self.stats.bump("stale_served", domain)
                cached["x_cache"] = "STALE"
                self._write_cache(key, cached)
                return "STALE"
            record = {
                "status": 429,
                "retry_after": resp_headers.get("Retry-After"),
                "cached_at": time.time(),
                "x_cache": "RATE",
            }
            self._write_cache(key, record)
            return "RATE"

        if status == 304 and cached is not None:
            merged = dict(cached)
            merged["etag"] = resp_headers.get("etag", merged.get("etag"))
            merged["last_modified"] = resp_headers.get(
                "last-modified", merged.get("last_modified")
            )
            merged["cached_at"] = time.time()
            merged["fetched_at"] = utcnow()
            merged["x_cache"] = "REVALIDATED"
            self.stats.bump("revalidated", domain)
            self._write_cache(key, merged)
            return "REVALIDATED"

        if status == 200:
            parsed = self._parse_body(parser, body)
            if parsed is None:
                record = {
                    "status": 404,
                    "cached_at": time.time(),
                    "fetched_at": utcnow(),
                    "x_cache": "NEG",
                }
                self.stats.bump("negative", domain)
                self._write_cache(key, record)
                return "NEG"
            record = {
                "status": 200,
                "cached_at": time.time(),
                "fetched_at": utcnow(),
                "etag": resp_headers.get("etag"),
                "last_modified": resp_headers.get("last-modified"),
                "x_cache": "MISS",
                **parsed,
            }
            self.stats.bump("miss", domain)
            self._write_cache(key, record)
            return "MISS"

        if status == 404:
            record = {
                "status": 404,
                "cached_at": time.time(),
                "fetched_at": utcnow(),
                "x_cache": "NEG",
            }
            self.stats.bump("negative", domain)
            self._write_cache(key, record)
            return "NEG"

        if cached is not None:
            self.stats.bump("stale_served", domain)
            cached["x_cache"] = "STALE"
            self._write_cache(key, cached)
            return "STALE"

        record = {
            "status": status,
            "cached_at": time.time(),
            "fetched_at": utcnow(),
            "x_cache": "UPSTREAM",
        }
        retry = resp_headers.get("retry-after") if resp_headers else None
        if retry is not None:
            record["retry_after"] = retry
        self._write_cache(key, record)
        return "UPSTREAM"

    @staticmethod
    def _parse_body(parser: str, body: bytes) -> dict[str, Any] | None:
        try:
            data = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            return None
        if parser == "sitelinks":
            entities = data.get("entities") or {}
            if not entities:
                return None
            entity = next(iter(entities.values()))
            links = entity.get("sitelinks") or {}
            # Only pass through site->title mapping. No labels/claims/descriptions.
            return {
                "sitelinks": {
                    str(site): str(value.get("title", ""))
                    for site, value in links.items()
                    if isinstance(value, dict) and value.get("title")
                }
            }
        pages = (data.get("query") or {}).get("pages") or []
        if not pages:
            return None
        page = pages[0]
        if page.get("missing") is not None or not page.get("pageid"):
            return None
        revisions = page.get("revisions") or []
        if not revisions:
            return None
        rev = revisions[0]
        slots = rev.get("slots") or {}
        main = slots.get("main") or {}
        content = main.get("content")
        if content is None:
            content = rev.get("content")
        if content is None:
            return None
        return {
            "title": page.get("title"),
            "pageid": page.get("pageid"),
            "revid": rev.get("revid"),
            "timestamp": rev.get("timestamp"),
            "body": content,
        }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "UnivRankWikiGate/1.0"
    gate: Gate

    def log_message(self, fmt: str, *args: Any) -> None:
        # Suppress default stderr logging; structured logging is in _log().
        return

    def _log(
        self,
        status: int,
        x_cache: str,
        domain: str,
        started: float,
    ) -> None:
        line = json.dumps(
            {
                "ts": utcnow(),
                "client": self.client_address[0],
                "method": self.command,
                "path": urllib.parse.urlsplit(self.path).path,
                "status": status,
                "x_cache": x_cache,
                "target": domain,
                "ms": round((time.monotonic() - started) * 1000, 1),
            },
            ensure_ascii=False,
        )
        try:
            with open(self.gate.cfg["log_file"], "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    def _send(
        self,
        status: int,
        payload: dict[str, Any],
        x_cache: str = "-",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Cache", x_cache)
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_result(
        self, status: int, payload: dict[str, Any], x_cache: str
    ) -> None:
        extra: dict[str, str] | None = None
        if status == 429:
            extra = {"Retry-After": str(payload.get("retry_after") or 1)}
        self._send(status, payload, x_cache, extra)

    def _unauthorized(self) -> None:
        self.gate.stats.bump("forbidden")
        self._send(403, {"error": "forbidden", "reason": "client"}, "DENY")

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        started = time.monotonic()
        client = self.client_address[0]
        self.gate.stats.bump("requests")
        if not self.gate.client_allowed(client):
            self._unauthorized()
            self._log(403, "DENY", "-", started)
            return

        parts = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parts.path)
        query = urllib.parse.parse_qs(parts.query)

        if path == "/health":
            self._send(
                200,
                {
                    "ok": True,
                    "service": "wiki-content-gate",
                    "allowed_client_count": len(self.gate.cfg["allowed_clients"]),
                    "time": utcnow(),
                },
            )
            self._log(200, "-", "-", started)
            return

        if path == "/stats":
            self._send(200, self.gate.stats.snapshot())
            self._log(200, "-", "-", started)
            return

        seg = [s for s in path.split("/") if s]

        if len(seg) == 4 and seg[0] == "wiki" and seg[2] in ("title", "pageid"):
            lang, mode, value = seg[1], seg[2], seg[3]
            if not LANG_RE.match(lang):
                self.gate.stats.bump("forbidden")
                self._send(403, {"error": "forbidden", "reason": "target"}, "DENY")
                self._log(403, "DENY", "invalid", started)
                return
            params: dict[str, Any] = {"lang": lang, "mode": mode}
            if mode == "title":
                if not value or len(value) > 300:
                    self._send(400, {"error": "bad_request", "reason": "title"}, "-")
                    self._log(400, "-", lang, started)
                    return
                params["title"] = value
            else:
                if not PAGEID_RE.match(value):
                    self._send(400, {"error": "bad_request", "reason": "pageid"}, "-")
                    self._log(400, "-", lang, started)
                    return
                params["pageid"] = value
            rev = query.get("revision", [None])[0]
            if rev is not None:
                if not REV_RE.match(rev):
                    self._send(400, {"error": "bad_request", "reason": "revision"}, "-")
                    self._log(400, "-", lang, started)
                    return
                params["revision"] = rev
            status, payload, x_cache = self.gate.get_content(params)
            self._send_result(status, payload, x_cache)
            self._log(status, x_cache, f"{lang}.wikipedia.org", started)
            return

        if path == "/wikidata/sitelinks":
            qid = query.get("qid", [None])[0]
            if qid is None or not QID_RE.match(qid):
                self._send(400, {"error": "bad_request", "reason": "qid"}, "-")
                self._log(400, "-", "www.wikidata.org", started)
                return
            status, payload, x_cache = self.gate.get_sitelinks(qid)
            self._send_result(status, payload, x_cache)
            self._log(status, x_cache, "www.wikidata.org", started)
            return

        self._send(404, {"error": "not_found"}, "-")
        self._log(404, "-", "-", started)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=os.environ.get("WIKI_GATE_CONFIG"))
    args = parser.parse_args()

    config: dict[str, Any] = {}
    if args.config:
        with open(args.config, "r", encoding="utf-8") as fh:
            config = json.load(fh)

    gate = Gate(config)
    Handler.gate = gate
    server = ThreadingHTTPServer(
        (gate.cfg["listen_host"], int(gate.cfg["listen_port"])), Handler
    )
    host, port = server.server_address[:2]
    print(f"wiki-content-gate listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
