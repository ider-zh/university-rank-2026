"""Bounded campus capture with domain pacing, evidence and durable cooldowns."""

import hashlib
import json
import os
import shlex
import threading
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.robotparser import RobotFileParser

import requests

from . import config

COMMONS = "commons.wikimedia.org"
UPLOAD = "upload.wikimedia.org"
MEDIA = {UPLOAD, "thumb.wikimedia.org"}
LIVE = "www.unirank.net"
API = f"https://{COMMONS}/w/api.php"
WIKI = "https://en.wikipedia.org/w/api.php"


def commons_proxy():
    """Read just the authorized value. Never source the file or export it."""
    path = Path.home() / ".config/unirank/wiki-proxy.env"
    try:
        for line in path.read_text(encoding="utf8").splitlines():
            key, _, text = line.partition("=")
            if key.strip() != "WIKI_HTTPS_PROXY":
                continue
            (value,) = shlex.split(text, comments=True)
            url = urlsplit(value)
            if (
                url.scheme in ("http", "https")
                and url.hostname == os.environ["CAMPUS_PROXY_HOST"]
                and url.port
                and url.path in ("", "/")
                and not url.query
                and not url.fragment
            ):
                return value
    except (OSError, KeyError, ValueError):
        pass
    raise ValueError("Commons proxy unavailable or invalid")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def save(path, obj):
    atomic(path, json.dumps(obj, ensure_ascii=False, indent=2).encode())


def delay(header, now):
    if not header:
        return 0
    try:
        return max(0, int(header))
    except ValueError:
        try:
            return max(0, parsedate_to_datetime(header).timestamp() - now)
        except (ValueError, TypeError, OverflowError):
            return 0


class Paused(RuntimeError):
    pass


class CacheMiss(FileNotFoundError):
    """An input was not captured. Never fall through to the network."""


class Capture:
    def __init__(self, root: Path, offline=False, concurrency=1, replay=None, commons_only=False):
        self.root = root
        self.commons_only = commons_only
        self.offline = offline or replay is not None
        self.replay = replay
        self.receipts = {}
        if replay is not None:
            for line in (replay / "requests.jsonl").read_text(encoding="utf8").splitlines():
                item = json.loads(line)
                if item.get("status") == 200 or (
                    item.get("status") == 301
                    and item.get("url") == "https://thumb.wikimedia.org/robots.txt"
                    and item.get("location") == "https://commons.wikimedia.org/"
                ):
                    self.receipts[item["key"]] = item
        self.slots = threading.BoundedSemaphore(min(concurrency, 2))
        self.locks = {h: threading.Lock() for h in [COMMONS, *MEDIA, LIVE]}
        self.locks["en.wikipedia.org"] = self.locks[COMMONS]
        self.locks["thumb.wikimedia.org"] = self.locks[UPLOAD]
        self.log_lock = threading.Lock()
        self.sessions = {}
        self.robots = {}
        self.stopped = set()
        self.last = {}

    def pause(self, url, reason):
        host = urlsplit(url).netloc
        self.stopped.add(host)
        event = {"host": host, "reason": reason, "until": time.time() + 900}
        save(self.root / ("pause-" + host + ".json"), event)
        self.log(**event)

    def log(self, **event):
        with self.log_lock, (self.root / "requests.jsonl").open("a", encoding="utf8") as out:
            print(json.dumps(event, ensure_ascii=False), file=out)

    def probe(self, url):
        params = {
            "action": "query",
            "format": "json",
            "meta": "siteinfo",
            "siprop": "general",
            "maxlag": 5,
        }
        body, _ = self.get(url, params)
        if not json.loads(body).get("query", {}).get("general"):
            raise RuntimeError("metadata unavailable")

    def get(self, url, params=None):
        u = urlsplit(url)
        host = u.netloc
        if self.commons_only and host not in {COMMONS, *MEDIA}:
            raise ValueError("outside Commons scope")
        if ".." in unquote(u.path).split("/") or "/archive/" in unquote(u.path):
            raise ValueError("unsupported path")
        is_api = (
            url in (API, WIKI)
            and params
            and params.get("action") == "query"
            and params.get("format") == "json"
        )
        if not (
            is_api
            or (
                u.scheme == "https"
                and (
                    (host in MEDIA and u.path.startswith("/wikipedia/commons/"))
                    or (
                        host == LIVE
                        and (
                            u.path.startswith("/media/")
                            or u.path
                            in {"/zh/", "/zh/image-credits/", f"/data/{config.RELEASE}/ranking.json"}
                        )
                    )
                )
            )
        ):
            raise ValueError("unsupported URL")
        target = requests.Request("GET", url, params=params).prepare().url
        with self.locks[host]:
            if host in MEDIA and host not in self.robots:
                robot = RobotFileParser()
                body, _ = self._read(host, "https://" + host + "/robots.txt")
                robot.parse(body.decode("utf-8-sig").splitlines())
                self.robots[host] = robot
            if host in self.robots and not self.robots[host].can_fetch(config.HTTP_UA, target):
                raise ValueError("robots disallow")
            return self._read(host, target)

    def _read(self, host, url):
        key = sha(url.encode())
        if self.replay is not None:
            record = self.receipts.get(key)
            if not record:
                self.log(mode="replay", hit=False, key=key, url=url)
                raise CacheMiss(key)
            if record["url"] != url:
                raise ValueError("capture URL mismatch")
            if (
                url == "https://thumb.wikimedia.org/robots.txt"
                and record["status"] == 301
                and record.get("location") == "https://commons.wikimedia.org/"
            ):
                data = b""
            else:
                path = self.replay / "http" / key
                if isinstance(record.get("start"), (int, float)):
                    # API responses containing errors are archived separately to
                    # avoid poisoning live HTTP cache entries.
                    error = self.replay / "errors" / f"{key}-{record['start']}.json"
                    if error.is_file():
                        path = error
                data = path.read_bytes()
                if sha(data) != record.get("sha256"):
                    raise ValueError("capture body mismatch")
            self.log(mode="replay", hit=True, key=key, url=url, sha256=sha(data))
            return data, key
        path = self.root / "http" / key
        if path.is_file() and (
            self.offline
            or not (
                "meta=siteinfo" in url
                or (url.endswith("/robots.txt") and time.time() - path.stat().st_mtime > 86400)
                or (
                    host in (COMMONS, "en.wikipedia.org") and time.time() - path.stat().st_mtime > 604800
                )
            )
        ):
            return path.read_bytes(), key
        if self.offline:
            raise FileNotFoundError(key)
        pause = self.root / ("pause-" + host + ".json")
        if host in self.stopped or (
            pause.exists() and json.loads(pause.read_bytes())["until"] > time.time()
        ):
            raise Paused(host)
        if host not in self.sessions:
            s = requests.Session()
            if self.commons_only:
                if host not in {COMMONS, *MEDIA}:
                    raise ValueError("outside Commons scope")
                s.trust_env = False
                s.proxies = {"https": commons_proxy()}
            s.headers.update({"User-Agent": config.HTTP_UA, "Accept-Encoding": "gzip"})
            self.sessions[host] = s
        session = self.sessions[host]
        for attempt in range(2):
            lane = self.locks[host]
            time.sleep(max(0, self.last.get(lane, 0) - time.monotonic()))
            with self.slots:
                start = time.time()
                event = {"url": url, "key": key, "start": start, "attempt": attempt + 1}
                try:
                    session.cookies.clear()
                    with session.get(url, timeout=(6, 20), stream=True, allow_redirects=False) as r:
                        retry = r.headers.get("Retry-After")
                        event.update(
                            status=r.status_code,
                            retryAfter=retry,
                            date=r.headers.get("Date"),
                            contentType=r.headers.get("Content-Type"),
                            location=r.headers.get("Location"),
                        )
                        if (
                            r.status_code == 429
                            or r.status_code >= 500
                            or (retry and r.status_code != 200)
                        ):
                            self.stopped.add(host)
                            event["until"] = time.time() + max(900, delay(retry, time.time()))
                            save(pause, event)
                            raise Paused(host)
                        if (
                            url == "https://thumb.wikimedia.org/robots.txt"
                            and r.status_code == 301
                            and event["location"] == "https://commons.wikimedia.org/"
                        ):
                            # Landing-page redirect. Archive paths remain blocked explicitly.
                            atomic(path, b"")
                            return b"", key
                        if r.status_code != 200:
                            raise RuntimeError(f"{host} HTTP {r.status_code}")
                        body = bytearray()
                        for part in r.iter_content(65536):
                            body.extend(part)
                            if len(body) > config.HTTP_MAX_BYTES or time.time() - start > 75:
                                raise ValueError("response limit")
                            if host in MEDIA:
                                time.sleep(max(0, len(body) / 2500000 - (time.time() - start)))
                        event.update(bytes=len(body), sha256=sha(body))
                        if host in (COMMONS, "en.wikipedia.org") and "error" in json.loads(body):
                            atomic(self.root / "errors" / f"{key}-{start}.json", body)
                        else:
                            atomic(path, body)
                        return bytes(body), key
                except requests.RequestException as exc:
                    event["error"] = type(exc).__name__
                    if attempt:
                        self.stopped.add(host)
                        event["until"] = time.time() + 300
                        save(pause, event)
                        raise Paused(host) from exc
                finally:
                    event["end"] = time.time()
                    gap = 5 if lane == self.locks[COMMONS] and event["end"] - start > 1 else 2
                    self.last[lane] = time.monotonic() + max(
                        gap, 5 * (2**attempt) if "error" in event else 0
                    )
                    self.log(**event)
