"""Sent over stdin to python3 -I -B on the reader host. Standard library only, no deployment."""
import base64
import ipaddress
import json
import os
import re
import shlex
import socket
import stat
import subprocess
import tempfile
import time
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

LIMIT = 16 * 1024 * 1024
PROFILE = os.getenv("RESEARCH_PROXY_PROFILE")
PRIVATE = ("localhost", ".local", ".internal", ".lan", ".home.arpa", ".localhost")
BYPASS = "localhost,.localhost,.local,.internal,.lan,.home.arpa,127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,169.254.0.0/16,::1,fc00::/7,fe80::/10"
TRANSPORT = {"connect-timeout", "network-unreachable", "connect-failed"}
WAITS = {"done", "domcontentloaded", "domstable", "networkidle"}
PROXY_MODES = {"auto", "preferred", "off"}
LANGUAGE = re.compile("[a-z]{2}(-[A-Z]{2})?")
SECRET = re.compile(r"(?i)token|password|api.?key|credential|signature|authorization|secret|cookie|session|^key$|^sig$|^auth$")
SENSITIVE = re.compile(
    r"(?i)(?:https?://[^\s/]+@|bearer\s+[a-z0-9+/._=-]+|basic\s+[a-z0-9+/]{16,}={0,2}|"
    r"(?:authorization|cookie|set-cookie|proxy-authorization)\s*:\s*[^\r\n]+|"
    r"(?:password|secret|token|auth(?:orization)?|signature|session(?:_id)?|cookie|api.?key|"
    r"\b(?:sig|key))['\"]?\s*[:=]\s*['\"]?[^\s&]+)")


def sensitive(value):
    for _ in range(3):
        if SENSITIVE.search(value):
            return True
        value = unquote(value)
    return False


def public_host(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.netloc != host or parsed.fragment
            or not re.fullmatch(r"[a-z0-9.-]{1,253}\.[a-z]{2,63}", host)
            or host.endswith(PRIVATE) or ".." in host or len(url) > 2048
            or sensitive(url)
            or re.search(r"[\s\x00-\x1f\\]", url)
            or re.search(r"(?i)://[^/\s]*@|[\x00-\x1f\\]", unquote(url))
            or any(SECRET.search(k) for k, _ in parse_qsl(parsed.query, keep_blank_values=True))):
        raise ValueError()
    return host


def endpoint(host, bypass):
    for name in bypass.split(","):
        suffix = name.strip().lower().lstrip(".")
        if suffix and (suffix == "*" or host == suffix or host.endswith("." + suffix)):
            return False
    return True


def proxy_environment(host):
    if not PROFILE:
        return {}
    try:
        with os.fdopen(os.open(PROFILE, os.O_RDONLY | os.O_NOFOLLOW)) as handle:
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_size > 16384):
                return {}
            data = {}
            for line in handle:
                key, _, value = line.strip().removeprefix("export ").partition("=")
                if key in ("WIKI_HTTPS_PROXY", "NO_PROXY", "no_proxy"):
                    data[key] = shlex.split(value)[0]
        proxy = data["WIKI_HTTPS_PROXY"]
        p = urlsplit(proxy)
        if (p.scheme != "http" or not p.hostname or p.hostname != os.getenv("RESEARCH_PROXY_HOST") or not p.port
                or p.path or p.query or p.fragment or not p.username or not p.password):
            return {}
        bypass = ",".join((BYPASS, data.get("no_proxy", ""), data.get("NO_PROXY", "")))
        if not endpoint(host, bypass):
            return {}
        return {"https_proxy": proxy, "no_proxy": bypass}
    except (OSError, KeyError, ValueError, IndexError):
        return {}


def http_error(status):
    if 200 <= status < 300:
        return "ok"
    return {401: "auth-required", 403: "forbidden", 404: "not-found", 407: "proxy-auth",
            429: "rate-limit", 451: "restricted"}.get(status, "http-error")


def failure(code, stderr, mode):
    # Do not match error terms from a URL or from a subresource.
    msg = stderr.decode(errors="replace").lower()
    msg = re.sub(r"https?://\S+", "", msg)
    if "407" in msg and ("proxy" in msg or "connect tunnel" in msg):
        return "proxy-auth"
    if "certificate" in msg or code in (35, 60):
        return "tls-error"
    if mode != "http" and "reason: curl request failed" not in msg:
        return "readiness-timeout" if "timed out" in msg else "browser-error"
    if "network is unreachable" in msg or "no route to host" in msg:
        return "network-unreachable"
    if ("connection timed out" in msg or "connect timeout" in msg
            or "failed to connect" in msg and "timed out" in msg):
        return "connect-timeout"
    if code == 7 or "[7] could not connect" in msg or "connection refused" in msg:
        return "connect-failed"
    return "transfer-timeout" if code == 28 or "timeout" in msg else "transport-error"


def request(spec, env, address):
    url, mode = spec["url"], spec["mode"]
    host = public_host(url)
    via = "https_proxy" in env
    wait = 42000 if mode == "document" else 10000
    if mode == "http":
        cmd = ["curl", "-q", "--globoff", "--silent", "--show-error", "--proto", "=https",
               "--header", "Accept-Language: " + spec["language"], "--max-filesize",
               str(LIMIT), "--connect-timeout", "4", "--max-time", "10", "--write-out",
               "\n%{response_code} %{proxy_used} %{http_connect} %{redirect_url}"]
        if not via:
            cmd.extend(["--resolve", f"{host}:443:{address}"])
        cmd.append(url)
    else:
        cmd = [os.getenv("RESEARCH_MOLI", "moli"), "fetch", "--dump", "json",
               "--block-private-networks", "--block-host-file-access", "--http-connect-timeout", "4000",
               "--timeout-ms", str(wait + 500), "--http-timeout", str(wait),
               "--http-max-response-size", str(LIMIT), "--wait", spec["wait"],
               "--accept-lang", spec["language"]]
        if type(spec.get("delay_ms")) is int and 0 < spec["delay_ms"] <= 3000:
            cmd.extend(["--delay-ms", str(spec["delay_ms"])])
        if spec.get("referrer"):
            if public_host(spec["referrer"]) != host:
                raise ValueError()
            cmd.extend(["-H", "Referer: " + spec["referrer"]])
        cmd.append(url)
    try:
        r = subprocess.run(cmd, env=env, cwd=env["HOME"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           stdin=subprocess.DEVNULL, timeout=wait/1000 + 5)
    except subprocess.TimeoutExpired:
        return {"state": "process-timeout"}
    except OSError:
        return {"state": "dependency-unavailable"}
    if r.returncode:
        return {"state": failure(r.returncode, r.stderr, mode)}
    if mode == "http":
        raw, trailer = r.stdout.rsplit(b"\n", 1)
        status, proxy_used, connect, redirect = trailer.decode().split(" ", 3)
        if via != (proxy_used == "1"):
            return {"state": "route-mismatch"}
        if via and connect != "200":
            return {"state": "proxy-error"}
        status = int(status)
        if 300 <= status < 400:
            return dict(state="redirect", status=status, location=urljoin(url, redirect))
        final, hops = url, 0
    else:
        result = json.loads(r.stdout)
        status, final = result["status"], result["final_url"]
        hops = len(result.get("redirect_chain", []))
        if http_error(status) != "ok":
            return dict(state=http_error(status), status=status)
        raw = (result["html"].encode() if result.get("html") is not None
               else base64.b64decode(result.get("body_base64", ""), validate=True))
    if http_error(status) != "ok":
        return dict(state=http_error(status), status=status)
    if re.search(r"/(?:captcha|recaptcha)(?:/|$)", urlsplit(final).path, re.I):
        final = final.split("?", 1)[0].split("#", 1)[0]
    public_host(final)
    if not raw or len(raw) > LIMIT:
        return dict(state="empty" if not raw else "too-large", status=status)
    return dict(state="ok", status=status, url=final, hops=hops,
                data=base64.b64encode(raw).decode("ascii"))


def execute(spec):
    if (spec["mode"] not in {"http", "browser", "document"}
            or spec["wait"] not in WAITS or not LANGUAGE.fullmatch(spec["language"])):
        raise ValueError()
    proxy_mode = spec.get("proxy", "auto")
    if proxy_mode not in PROXY_MODES:
        raise ValueError()
    trace = []
    with tempfile.TemporaryDirectory(prefix="ur-read-") as cwd:
        base = {"HOME": cwd, "PATH": "/usr/bin:/bin", "TMPDIR": cwd, "LC_ALL": "C.UTF-8"}
        initial_host = urlsplit(spec["url"]).hostname or ""
        via = proxy_mode == "preferred" and bool(proxy_environment(initial_host))
        used_routes = set()
        for _ in range(5):
            try:
                host = public_host(spec["url"])
            except ValueError:
                return dict(state="url-denied", attempts=trace)
            proxy = {}
            if via:
                proxy = proxy_environment(host)
                if not proxy:
                    if proxy_mode != "preferred":
                        return dict(state="proxy-unavailable", attempts=trace)
                    via = False
                    used_routes.add("proxy")
                    continue
                # The HTTP proxy resolves target hostnames remotely; poisoned local DNS must not block it.
                ip = ""
            else:
                try:
                    addresses = [ipaddress.ip_address(a[-1][0]) for a in socket.getaddrinfo(
                        host, 443, type=socket.SOCK_STREAM)]
                except socket.gaierror:
                    return dict(state="dns-error", attempts=trace)
                if not addresses or any(not x.is_global or x.is_multicast for x in addresses):
                    return dict(state="private-denied", attempts=trace)
                ip = next((str(x) for x in addresses if x.version == 4), f"[{addresses[0]}]")
            start = time.monotonic()
            try:
                result = request(spec, base | proxy if via else base, ip)
            except (KeyError, ValueError, TypeError, AttributeError):
                result = {"state": "invalid-response"}
            state = result["state"]
            used_routes.add("proxy" if via else "direct")
            trace.append(dict(route="proxy" if via else "direct", state=state, status=result.get("status"),
                              ms=round((time.monotonic()-start)*1000)))
            if not via and proxy_mode != "off" and "proxy" not in used_routes and state in TRANSPORT:
                via = True
                continue
            if via and proxy_mode == "preferred" and "direct" not in used_routes and state in TRANSPORT:
                via = False
                continue
            if state == "redirect" and not via:
                # Each redirected public origin gets its own DNS check and a direct first attempt.
                spec = dict(spec, url=result["location"])
                continue
            if state == "redirect":
                return dict(state="proxy-redirect", attempts=trace)
            if via and state in TRANSPORT:
                result["state"] = "proxy-unreachable"
            return dict(result, attempts=trace)
    return dict(state="redirect-limit", attempts=trace)


def main(spec):
    try:
        value = execute(spec)
    except Exception:
        value = {"state": "invalid-response", "attempts": []}
    print(json.dumps(value, separators=(",", ":")))
