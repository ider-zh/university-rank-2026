"""Bounded, robots-aware private observations. Never follow a profile or redirect."""
import gzip
import ipaddress
import re
import socket
import sqlite3
import time
from datetime import timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests

from backend.pipelines.website_collection.collect import UA, put, utc
from backend.ranking.rosters.build import pack
from backend.ranking.rosters.roster_client import decode, digest, require

from .review import stamp

DENIED = ("facebook.com", "instagram.com", "youtube.com", "youtu.be", "youtube-nocookie.com",
          "twitter.com", "x.com", "weibo.com", "bilibili.com")


def origin(url):
    u = urlsplit(url)
    require(u.scheme == "https" and u.netloc == u.hostname and not u.query and not u.fragment
            and re.fullmatch(r"[a-z0-9.-]+\.[a-z]+", u.netloc)
            and not any(u.netloc == d or u.netloc.endswith("." + d) for d in DENIED)
            and "\\" not in url, "invalid observation URL")
    return "https://" + u.netloc


def request(session, url, limit):
    for address in socket.getaddrinfo(urlsplit(url).hostname, 443, type=socket.SOCK_STREAM):
        require(ipaddress.ip_address(address[4][0]).is_global, "local address")
    with session.get(url, allow_redirects=False, stream=True, timeout=(6, 12)) as response:
        body = bytearray()
        if response.status_code == 200:
            for chunk in response.iter_content(65536):
                body.extend(chunk)
                require(len(body) <= limit, "response too large")
        return response.status_code, response.headers.get("Retry-After"), bytes(body)


def retry_time(value, now):
    if value:
        try:
            return max(now + 3600, now + int(value) if value.isdecimal()
                       else parsedate_to_datetime(value).timestamp())
        except (ValueError, TypeError, OverflowError):
            pass
    return now + 86400


class Cache:
    def __init__(self, root, limit):
        require(0 <= limit <= 500, "invalid request budget")
        self.root, self.limit = root, limit
        self.calls = 0
        self.rules = {}
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers["User-Agent"] = UA
        self.quota = None
        if limit:
            root.mkdir(exist_ok=True, parents=True)
            self.quota = sqlite3.connect(root / "reads.db")
            self.quota.execute("CREATE TABLE IF NOT EXISTS reads(day TEXT PRIMARY KEY, used INTEGER)")

    def close(self):
        if self.quota:
            self.quota.close()
        self.session.close()

    def reserve(self, count):
        if not self.quota or count > self.limit:
            return False
        day = (stamp(utc()) + timedelta(hours=8)).date().isoformat()
        with self.quota:
            self.quota.execute("INSERT OR IGNORE INTO reads VALUES (?,0)", (day,))
            return self.quota.execute("UPDATE reads SET used=used+? WHERE day=? AND used+?<=?",
                                      (count, day, count, self.limit)).rowcount == 1

    def blocked(self, base, reason, retry=None):
        path = self.root / ("backoff-" + digest(base.encode()) + ".json")
        put(path, pack(dict(until=retry_time(retry, time.time()), reason=reason)))
        return reason, b""

    def fetch(self, url):
        base = origin(url)
        backoff = self.root / ("backoff-" + digest(base.encode()) + ".json")
        if backoff.exists() and decode(backoff.read_bytes())["until"] > time.time():
            return "backoff", b""
        if not self.reserve(2 if base not in self.rules else 1):
            return "budget", b""
        try:
            if base not in self.rules:
                self.calls += 1
                code, retry, raw = request(self.session, base + "/robots.txt", 524288)
                if code not in (200, 404, 410):
                    return self.blocked(base, f"robots_{code}", retry)
                rules = RobotFileParser()
                rules.parse(raw.decode("utf-8-sig").splitlines())
                rate = rules.request_rate(UA)
                delay = max(2, rules.crawl_delay(UA) or 0, rate.seconds / rate.requests if rate else 0)
                self.rules[base] = rules, delay
            rules, delay = self.rules[base]
            if not rules.can_fetch(UA, url):
                return "disallowed", b""
            if delay > 60:
                return "crawl_delay", b""
            time.sleep(delay)
            self.calls += 1
            code, retry, raw = request(self.session, url, 3_000_000)
            if code not in (200, 404, 410) and not 300 <= code < 400:
                return self.blocked(base, f"http_{code}", retry)
            return str(code), raw
        except (OSError, ValueError, requests.RequestException, ZeroDivisionError):
            return self.blocked(base, "network_error")

    def last(self, url):
        path = self.root / (digest(url.encode()) + ".json")
        return decode(path.read_bytes())["captured_at"] if path.exists() else ""

    def read(self, url, now):
        origin(url)
        path = self.root / (digest(url.encode()) + ".json")
        meta = decode(path.read_bytes()) if path.exists() else None
        if meta:
            require(meta["url"] == url, "wrong cached URL")
            captured = stamp(meta["captured_at"])
            require(captured <= now or (self.limit and captured <= stamp(utc())), "future observation")
            age = now - captured
            if age < timedelta(days=1):
                if meta["status"] != "200":
                    return meta["status"], None, None
                body = gzip.decompress(path.with_suffix(".gz").read_bytes())
                require(digest(body) == meta["sha256"], "corrupt observation")
                return "200", meta, body
        status, body = self.fetch(url)
        if status in ("budget", "backoff"):
            return status, None, None
        meta = dict(url=url, captured_at=utc(), status=status, sha256=digest(body))
        if status == "200":
            put(path.with_suffix(".gz"), gzip.compress(body))
        put(path, pack(meta))
        return status, meta, body
