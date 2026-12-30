"""One private, durable ledger per YouTube project on the collector host."""
import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict, NonNegativeInt

from .targets import RouteError, youtube_proxy

PT = ZoneInfo("America/Los_Angeles")
ENDPOINT = "https://youtube.googleapis.com/youtube/v3/"
STATUSES = {"INVALID_ARGUMENT", "UNAUTHENTICATED", "PERMISSION_DENIED", "RESOURCE_EXHAUSTED",
            "FAILED_PRECONDITION", "NOT_FOUND", "UNAVAILABLE", "INTERNAL"}
REASONS = {"keyInvalid", "badRequest", "invalidFilters", "incompatibleParameters", "invalidPageToken",
           "invalidCriteria", "invalidParameter", "required", "unexpectedParameter", "unknownPart",
           "quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded",
           "accessNotConfigured", "forbidden", "channelNotFound", "playlistNotFound", "videoNotFound",
           "API_KEY_INVALID", "API_KEY_EXPIRED", "API_KEY_SERVICE_BLOCKED", "API_KEY_IP_ADDRESS_BLOCKED",
           "API_KEY_HTTP_REFERRER_BLOCKED", "SERVICE_DISABLED", "CONSUMER_INVALID", "RATE_LIMIT_EXCEEDED"}


def diagnostic(status, body):
    error = {}
    try:
        if len(body) <= 16384:
            obj = json.loads(body)
            if isinstance(obj, dict) and isinstance(obj.get("error"), dict):
                error = obj["error"]
    except (ValueError, RecursionError):
        pass
    category = error.get("status")
    reasons = set()
    for field in ("errors", "details"):
        items = error.get(field)
        if isinstance(items, list):
            for item in items[:8]:
                reason = item.get("reason") if isinstance(item, dict) else None
                reasons.add(reason if isinstance(reason, str) and reason in REASONS else "unknown")
    return dict(http_status=status, status=category if isinstance(category, str) and category in STATUSES
                else "unknown", reasons=sorted(reasons or {"unknown"}))


def fetch(method, params, proxy, key):
    with httpx.Client(trust_env=False, proxy=proxy, follow_redirects=False, timeout=12) as client:
        with client.stream("GET", ENDPOINT + method, params=params, headers={"X-Goog-Api-Key": key}) as r:
            limit = 8 * 1024**2 if r.status_code == 200 else 16384
            body = bytearray()
            for piece in r.iter_bytes(chunk_size=16384):
                body.extend(piece)
                if len(body) > limit:
                    if r.status_code == 200:
                        raise ValueError("response size")
                    return httpx.Response(r.status_code)
            return httpx.Response(r.status_code, content=bytes(body))


class Deferred(Exception):
    pass


class Bucket(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    limit: NonNegativeInt
    other_used: NonNegativeInt
    allocation: NonNegativeInt

    def ceiling(self, policy):
        return max(0, min(policy, self.allocation, self.limit - self.other_used))


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project: str
    day_pt: str
    expires_at: datetime
    credential_restored_at: datetime | None = None
    search: Bucket
    read: Bucket


def utc():
    return datetime.now(UTC)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def credential():
    key = os.getenv("YOUTUBE_KEY")
    if not key:
        path = Path.home() / "workspace/UniDataPipeline/.env"
        if path.is_file():
            with path.open(encoding="utf8") as src:
                keys = [s.partition("=")[2].strip().strip("'\"") for s in src if s.startswith("YOUTUBE_KEY=")]
                if len(keys) == 1:
                    key = keys[0]
    if not key or not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        raise Deferred("credential")
    return key


class Ledger:
    def __init__(self, db, grant=None, *, clock=utc, transport=None, pilot=False):
        self.pilot = pilot
        self.db, self.grant, self.clock, self.transport = db, grant, clock, transport
        self.day = self.clock().astimezone(PT).date().isoformat()
        db.executescript("""
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS project(id INTEGER PRIMARY KEY CHECK(id=1), name TEXT);
            CREATE TABLE IF NOT EXISTS attempts(
              day TEXT, bucket TEXT, method TEXT, request TEXT, fallback INTEGER,
              started TEXT, outcome TEXT, result TEXT, PRIMARY KEY(day,request,fallback));
            CREATE INDEX IF NOT EXISTS totals ON attempts(day,bucket);
            CREATE TABLE IF NOT EXISTS transport_checks(
              day TEXT, request TEXT, verified TEXT, PRIMARY KEY(day,request));
            CREATE TABLE IF NOT EXISTS failures(
              day TEXT, request TEXT, fallback INTEGER, diagnosis TEXT, PRIMARY KEY(day,request,fallback));
        """)
        with db:
            db.execute("UPDATE attempts SET result=NULL WHERE day<>? AND result IS NOT NULL", (self.day,))
            if grant:
                if not grant.project.strip():
                    raise ValueError("project")
                db.execute("INSERT OR IGNORE INTO project VALUES(1,?)", (grant.project,))
                if db.execute("SELECT name FROM project").fetchone()[0] != grant.project:
                    raise ValueError("different project")

    def valid(self):
        now = self.clock()
        return (self.grant and self.day == self.grant.day_pt == now.astimezone(PT).date().isoformat()
                and self.grant.expires_at.tzinfo and now < self.grant.expires_at)

    def metrics(self):
        counts = dict(self.db.execute(
            "SELECT bucket,count(*) FROM attempts WHERE day=? GROUP BY bucket", (self.day,)))
        out = {"proxy_fallbacks": self.db.execute(
            "SELECT count(*) FROM attempts WHERE day=? AND fallback=1", (self.day,)).fetchone()[0]}
        for name, cap in (("search", 60), ("read", 3000)):
            out[name + "_used"] = counts.get(name, 0)
            ceiling = getattr(self.grant, name).ceiling(cap) if self.valid() else None
            if self.pilot and (self.grant is None or self.valid()):
                used = self.db.execute("SELECT count(*) FROM attempts WHERE bucket=?", (name,)).fetchone()[0]
                cap = max(0, (1 if name == "search" else 30) - used + counts.get(name, 0))
                ceiling = min(ceiling, cap) if ceiling is not None else cap
            out[name + "_limit"] = ceiling
        return out

    def reserve(self, request, method, fallback):
        bucket = "search" if method == "search" else "read"
        with self.db as db:
            db.execute("BEGIN IMMEDIATE")
            prev = db.execute("SELECT outcome,result FROM attempts WHERE day=? AND request=? ORDER BY fallback DESC",
                              (self.day, request)).fetchone()
            if prev and prev[1]:
                return json.loads(prev[1])
            if prev and not (fallback and prev[0] == "connect"):
                raise Deferred(prev[0])
            incident = db.execute("""SELECT MAX(started) FROM failures JOIN attempts
                                  USING(day,request,fallback)
                                  WHERE diagnosis LIKE '%"API_KEY_INVALID"%'
                                  OR diagnosis LIKE '%"API_KEY_EXPIRED"%'""").fetchone()[0]
            if incident:
                restored = self.grant and self.grant.credential_restored_at
                if not (restored and restored.tzinfo
                        and datetime.fromisoformat(incident) < restored <= self.clock()):
                    raise Deferred("credential_paused")
            if db.execute("""SELECT 1 FROM attempts a WHERE day=? AND
                          (outcome IN ('denied','rate','timeout','unknown','unavailable','proxy_error','network_error','tls','protocol')
                          OR (outcome IN ('invalid','bad_request') AND NOT EXISTS
                             (SELECT 1 FROM transport_checks c WHERE a.day=c.day AND a.request=c.request)))""",
                          (self.day,)).fetchone():
                raise Deferred("paused")
            budget = self.metrics()
            limit = budget[bucket + "_limit"]
            if self.clock().astimezone(PT).date().isoformat() != self.day or limit is None or budget[bucket + "_used"] >= limit:
                raise Deferred("quota")
            db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,?,NULL)",
                       (self.day, bucket, method, request, fallback, self.clock().isoformat(), "unknown"))

    def get(self, method, **params):
        if method not in {"channels", "playlists", "playlistItems", "videos", "search"}:
            raise ValueError("method")
        if method == "channels":
            filters = {"id", "forHandle", "forUsername", "mine", "managedByMe"} & params.keys()
            if (not params.get("part") or len(filters) != 1 or filters & {"mine", "managedByMe"}
                    or not params[next(iter(filters))]):
                raise ValueError("channel filter")
        if not self.pilot and not self.valid():
            raise Deferred("quota")
        request = fingerprint([method, params])
        if self.transport:
            proxy_url = None
            use_proxy = os.getenv("VIDEO_220_PROXY") == "1"
            key = None
        else:
            try:
                proxy_url = youtube_proxy(urlsplit(ENDPOINT).hostname)
            except RouteError:
                raise Deferred("proxy") from None
            use_proxy = proxy_url is not None
            if use_proxy and self.pilot:
                raise Deferred("proxy")
            key = credential()
        for fallback in range(2 if use_proxy and not self.pilot else 1):
            proxy = proxy_url if fallback else None
            cached = self.reserve(request, method, fallback)
            if cached is not None:
                return cached
            data, outcome, reason = None, "unknown", None
            try:
                if self.transport:
                    response = self.transport(method, params, fallback)
                else:
                    response = fetch(method, params, proxy, key)
                if response.status_code != 200:
                    reason = diagnostic(response.status_code, response.content)
                if response.status_code == 200:
                    payload = response.json()
                    if isinstance(payload.get("items"), list) and "error" not in payload:
                        data, outcome = payload, "ok"
                    else:
                        outcome = "invalid"
                elif response.status_code == 400:
                    outcome = "bad_request"
                elif response.status_code == 429:
                    outcome = "rate"
                elif response.status_code == 404:
                    outcome = "missing"
                else:
                    outcome = "denied" if response.status_code < 500 else "unavailable"
            except httpx.ConnectError as exc:
                outcome = "tls" if "certificate" in str(exc).lower() or "ssl" in str(exc).lower() else "connect"
            except httpx.ProxyError:
                outcome = "proxy_error"
            except httpx.TimeoutException:
                outcome = "timeout"
            except httpx.RemoteProtocolError:
                outcome = "protocol"
            except httpx.HTTPError:
                outcome = "network_error"
            except (ValueError, AttributeError):
                outcome = "invalid"
            with self.db as db:
                if reason:
                    db.execute("INSERT INTO failures VALUES(?,?,?,?)",
                               (self.day, request, fallback, json.dumps(reason)))
                db.execute("UPDATE attempts SET outcome=?,result=? WHERE day=? AND request=? AND fallback=?",
                           (outcome, json.dumps(data) if data is not None else None, self.day, request, fallback))
            if data is not None:
                return data
            if outcome != "connect" or fallback or not use_proxy or self.pilot:
                raise Deferred(outcome)
