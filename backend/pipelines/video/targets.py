"""Deployment pins for the video worker. Never load them from batch inputs."""
import os
import stat
import tomllib
from ipaddress import IPv4Address
from pathlib import Path
from urllib.parse import urlsplit

import httpx


class RouteError(Exception):
    pass


def read_policy():
    if os.name != "posix":
        raise RouteError
    path = Path("/etc/unirank/video-targets.toml")
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise RouteError
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise RouteError
        return handle.read(4097)


def policy():
    try:
        raw = read_policy()
        if len(raw) <= 4096:
            data = tomllib.loads(raw.decode("utf8"))
            host = data.get("host")
            if isinstance(host, str) and not data.keys() - {"host", "gateway_url", "proxy_port", "youtube_route"}:
                a, b, *_ = IPv4Address(host).packed
                if a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168):
                    return data
    except (OSError, ValueError, RecursionError):
        pass
    raise RouteError


def require_gateway():
    data = policy()
    url = os.getenv("HARNESS_GATEWAY_URL")
    if url and url == data.get("gateway_url") and os.getenv("HARNESS_GATEWAY_HOST") == data["host"]:
        try:
            target = urlsplit(url)
            if (target.scheme in ("http", "https") and target.hostname == data["host"]
                    and target.username is None and not target.query and not target.fragment
                    and target.port != 0 and target.path == "/v1"):
                return
        except ValueError:
            pass
    raise RouteError


def youtube_proxy(destination):
    data = policy()
    switch = os.getenv("VIDEO_220_PROXY")
    if data.get("youtube_route") == "direct" and switch == "0":
        return None
    host, port = data["host"], data.get("proxy_port")
    if (data.get("youtube_route") != "fallback" or switch != "1" or host != os.getenv("RESEARCH_PROXY_HOST")
            or type(port) is not int or not 1 <= port <= 65535):
        raise RouteError
    from backend.agents.research.remote_web import proxy_environment
    proxy = proxy_environment(destination).get("https_proxy")
    if proxy:
        try:
            parsed = urlsplit(proxy)
            actual = httpx.URL(proxy)
            if (parsed.scheme == actual.scheme == "http" and parsed.hostname == actual.host == host
                    and parsed.port == port == (actual.port or 80) and parsed.username and parsed.password
                    and not (parsed.path or parsed.query or parsed.fragment)):
                return proxy
        except (ValueError, httpx.InvalidURL):
            pass
    raise RouteError
