"""Reduce static school HTML to reproducible, parameter-free evidence."""

import gzip
import hashlib
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

from accounts import parse
from collect import Path, encode, json, put
from lxml import html
from sites import clean, fetch, host

TARGET = re.compile(
    r"(?:twitter|facebook|youtube|instagram|bilibili|weibo|x)\.(?:com|cn)/|youtu\.be/",
    re.IGNORECASE,
)
DIRECTORY = re.compile(
    r"(?:social[-_]?media(?:[-_]?(?:directory|accounts))?|sns)(?:\.html?)?/?$",
    re.IGNORECASE,
)
OTHER = re.compile(
    r"hospital|medicalcenter|healthsystem|studentunion|studentlife|alumni|"
    r"athletic|sports|admissions?|library|pressroom|career|faculty|"
    r"football|basketball|businessschool|department|campuslife|fundraising|"
    r"podcast|(?:^|\W)(?:college of|school of|professor|prof\.|dr\.|"
    r"president|chancellor|rector|students|news|sports)(?:\W|$)|附属|学院|校友|病院",
    re.IGNORECASE,
)


def same_as(item):
    if isinstance(item, list):
        for obj in item:
            yield from same_as(obj)
    elif isinstance(item, dict):
        if "@graph" in item:
            yield from same_as(item["@graph"])
        if item.get("@type") in (
            "CollegeOrUniversity",
            "EducationalOrganization",
            "Organization",
        ):
            v = item.get("sameAs", [])
            for url in v if isinstance(v, list) else [v]:
                if isinstance(url, str):
                    yield url


def links(body, url):
    tree = html.fromstring(body)
    entries, dirs = [], set()

    def add(target, locator, context, prominent):
        if not TARGET.search(target):
            return
        profile = parse(target)
        raw = clean(target)
        if not re.fullmatch(r"https?://[a-zA-Z0-9.-]+/[a-zA-Z0-9@._/-]{1,110}", raw):
            raw = ""
        if raw and not re.fullmatch(
            r"(?:www\.)?(?:(?:twitter|facebook|youtube|instagram|weibo|x)\.com|space\.bilibili\.com)",
            urlsplit(raw).hostname or "",
        ):
            raw = ""
        entries.append(
            dict(
                url=profile,
                raw=raw,
                locator=locator,
                prominent=prominent,
                other=bool(OTHER.search(context + " " + (profile or ""))),
            )
        )

    for i, a in enumerate(tree.xpath("//a[@href]"), 1):
        target = a.get("href").strip()
        if DIRECTORY.search(target) and not TARGET.search(target):
            dest = clean(urljoin(url, target))
            if (
                host(dest) == host(url)
                and dest != url
                and re.fullmatch(r"https://[a-zA-Z0-9.-]+/[a-zA-Z0-9_./-]{1,80}", dest)
            ):
                dirs.add(dest)
        if not TARGET.search(target):
            continue
        ctx = " ".join(
            [
                a.get("aria-label", ""),
                a.get("title", ""),
                a.text_content()[:150],
                *a.xpath(".//img/@alt"),
            ]
        )
        parents = " ".join(
            str(e.tag) + " " + e.get("class", "") + " " + e.get("id", "")
            for e in a.iterancestors()
        )
        prominent = bool(
            re.search(
                r"footer|social|sns|follow|masthead|header", parents, re.IGNORECASE
            )
        )
        add(target, f"(//a[@href])[{i}]", ctx, prominent)
    for i, s in enumerate(tree.xpath('//script[@type="application/ld+json"]'), 1):
        try:
            for target in same_as(json.loads(s.text or "")):
                add(target, f"JSON-LD[{i}].sameAs", "", True)
        except (ValueError, RecursionError):
            pass
    return entries, sorted(dirs)


def pages(cache):
    for path in sorted((cache / "pages").glob("*.json")):
        obj = json.loads(path.read_bytes())
        if obj["status"] != "ok":
            yield obj
            continue
        data = cache / "links" / path.name
        if not data.exists():
            body = gzip.decompress(path.with_suffix(".gz").read_bytes())
            if hashlib.sha256(body).hexdigest() != obj["sha256"]:
                raise ValueError("Page hash mismatch")
            try:
                obj["links"], obj["directories"] = links(body, obj["final_url"])
            except (ValueError, html.etree.ParserError):
                obj["status"] = "parse_error"
            put(data, encode(obj))
        parsed = json.loads(data.read_bytes())
        if parsed["sha256"] != obj["sha256"]:
            raise ValueError("Refresh extracted links")
        yield parsed


def supplement(cache):
    # One extra same-site destination per domain, only after an initial attempt.
    by_domain = defaultdict(list)
    for obj in pages(cache):
        by_domain[host(obj["url"])].append(obj)
    todo = []
    for domain, batch in by_domain.items():
        if any(o.get("supplement") for o in batch):
            continue
        candidates = [d for o in batch for d in o.get("directories", [])]
        if (
            not candidates
            and len(batch) == 1
            and batch[0]["status"]
            in ("SSLError", "ConnectionError", "ReadTimeout", "ConnectTimeout")
        ):
            candidates = (
                ["https://www." + domain]
                if not batch[0]["url"].startswith("https://www.")
                else []
            )
        if candidates:
            url = sorted(candidates, key=len)[0]
            if all(clean(o["url"]) != url for o in batch):
                todo.append(url)
    with ThreadPoolExecutor(max_workers=8) as pool:
        print(len(todo), flush=True)
        for result in pool.map(lambda url: fetch(cache, url), todo):
            print(result, flush=True)


if __name__ == "__main__":
    supplement(Path(sys.argv[1]))
