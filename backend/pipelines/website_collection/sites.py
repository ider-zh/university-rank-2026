"""Only HTTPS school landing pages. Respect robots, DNS boundaries, limits and cache."""

import argparse
import gzip
import hashlib
import ipaddress
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
from collect import catalog, FIRST, UA, Path, encode, json, put, roster, utc


def host(url):
    try:
        u = urlsplit(url)
        if (
            u.scheme in ("https", "http")
            and u.hostname
            and u.netloc.lower() == u.hostname
            and re.fullmatch(r"[a-z0-9.-]+\.[a-z]+", u.hostname)
        ):
            return u.hostname.removeprefix("www.")
    except ValueError:
        pass
    return ""


def clean(url):
    return url.split("#")[0].split("?")[0].rstrip("/")


def school_sites(q):
    obj = json.loads((catalog() / "universities" / f"{q}.json").read_bytes())
    return list(
        dict.fromkeys(
            clean(v["website"]).replace("http://", "https://", 1)
            for v in obj["profiles"].values()
            if host(v.get("website") or "")
        )
    )


def request(session, url, domain, limit):
    if host(url) != domain or not url.startswith("https://") or "\\" in url:
        raise ValueError("domain")
    for ip in socket.getaddrinfo(urlsplit(url).hostname, 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(ip[4][0]).is_global:
            raise ValueError("private")
    with session.get(
        url,
        headers={"User-Agent": UA},
        stream=True,
        timeout=(5, 9),
        allow_redirects=False,
    ) as r:
        chunks = []
        length = 0
        if r.status_code == 200:
            for chunk in r.iter_content(65536):
                length += len(chunk)
                if length > limit:
                    raise ValueError("size")
                chunks.append(chunk)
        return r.status_code, r.headers.get("Location"), b"".join(chunks)


def fetch(cache, url):
    domain = host(url)
    key = hashlib.sha256(url.encode()).hexdigest()
    meta = cache / "pages" / f"{key}.json"
    if meta.exists():
        return json.loads(meta.read_bytes())["status"]
    current = url
    rec = dict(url=url, chain=[], status="redirect")
    try:
        with requests.Session() as session:
            session.trust_env = False
            robots = {}
            for _ in range(5):
                if host(current) != domain or not current.startswith("https://"):
                    break
                origin = urlsplit(current).netloc
                if origin not in robots:
                    code, loc, body = request(
                        session, "https://" + origin + "/robots.txt", domain, 524288
                    )
                    if code in (301, 302, 307, 308) and loc:
                        time.sleep(1)
                        code, _, body = request(
                            session,
                            urljoin("https://" + origin + "/", loc),
                            domain,
                            524288,
                        )
                    if code not in (200, 404, 410):
                        rec["status"] = f"robots_{code}"
                        break
                    rules = RobotFileParser()
                    rules.parse(body.decode("utf8", "replace").splitlines())
                    robots[origin] = rules
                rules = robots[origin]
                if not rules.can_fetch(UA, current):
                    rec["status"] = "disallowed"
                    break
                delay = max(2, rules.crawl_delay(UA) or 0)
                if delay > 60:
                    rec["status"] = "deferred_crawl_delay"
                    break
                time.sleep(delay)
                code, loc, body = request(session, current, domain, 3000000)
                rec["chain"].append(current)
                if code in (301, 302, 303, 307, 308) and loc:
                    current = clean(urljoin(current, loc))
                    if current in rec["chain"] and not current.endswith("/"):
                        current += "/"
                    continue
                if code == 200 and body:
                    rec.update(
                        status="ok",
                        final_url=clean(current),
                        sha256=hashlib.sha256(body).hexdigest(),
                    )
                    put(meta.with_suffix(".gz"), gzip.compress(body))
                else:
                    rec["status"] = str(code)
                break
    except (ValueError, OSError, requests.RequestException) as e:
        rec["status"] = type(e).__name__
    rec["captured_at"] = utc()
    put(meta, encode(rec))
    return rec["status"]


def collect(cache, pilot):
    todo = {}
    for q in dict.fromkeys(FIRST + list(roster())):
        for url in school_sites(q):
            todo.setdefault(host(url), url)
    if pilot:
        for path in sorted(pilot.glob("*.meta.json")):
            obj = json.loads(path.read_bytes())
            page = path.with_name(path.name.replace(".meta.json", ".html"))
            if not page.is_file() or not obj.get("robots_allowed"):
                continue
            url = clean(obj["final_url"])
            body = page.read_bytes()
            sha = hashlib.sha256(body).hexdigest()
            if (
                sha != obj["content_hash"]
                or obj["fetch_status"] != "ok"
                or host(url) not in todo
            ):
                continue
            meta = (
                cache / "pages" / (hashlib.sha256(url.encode()).hexdigest() + ".json")
            )
            put(meta.with_suffix(".gz"), gzip.compress(body))
            put(
                meta,
                encode(
                    dict(
                        url=url,
                        final_url=url,
                        status="ok",
                        sha256=sha,
                        captured_at=obj["fetched_at"],
                        pilot=True,
                    )
                ),
            )
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(fetch, cache, url) for url in todo.values()]
        for i, task in enumerate(as_completed(futures)):
            print(i + 1, task.result(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cache", type=Path)
    parser.add_argument("--pilot", type=Path)
    args = parser.parse_args()
    collect(args.cache, args.pilot)
