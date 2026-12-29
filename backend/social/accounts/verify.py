"""Recheck page locators and entity claims against read-only website_collection snapshots."""
import gzip
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from lxml import html

from backend.ranking.rosters.roster_client import digest, require
from .review import identity


def same_as(data):
    if isinstance(data, list):
        for item in data:
            yield from same_as(item)
    elif isinstance(data, dict):
        yield from same_as(data.get("@graph"))
        if data.get("@type") in ("Organization", "CollegeOrUniversity", "EducationalOrganization"):
            value = data.get("sameAs", [])
            yield from value if isinstance(value, list) else [value]


def direct(link, platform, canonical):
    if not isinstance(link, str):
        return False
    try:
        parsed = urlsplit(link.strip())
        if re.search(r"(?:^|&)(?:url|u|dest|target|redirect|next|continue|v|list|share|return_to)=",
                     parsed.query, re.I):
            return False
        return identity(platform, parsed._replace(query="", fragment="").geturl())[1] == canonical
    except ValueError:
        return False


def verify_page(task):
    path, expected, links = task
    raw = gzip.decompress(path.read_bytes())
    require(digest(raw) == expected, "changed page snapshot")
    tree = html.fromstring(raw)
    anchors = tree.xpath("//a[@href]")
    scripts = tree.xpath('//script[@type="application/ld+json"]')
    for item in links:
        loc = item["locator"]
        i = int(re.search(r"\[([1-9]\d*)\]$", loc.removesuffix(".sameAs"))[1]) - 1
        if loc == f"JSON-LD[{i+1}].sameAs":
            hrefs = same_as(json.loads(scripts[i].text))
        else:
            require(loc == f"(//a[@href])[{i+1}]", "invalid locator")
            hrefs = [anchors[i].get("href")]
        require(any(direct(h, item["platform"], item["canonical_url"]) for h in hrefs),
                "page link mismatch " + item["qid"] + " " + loc)
    return len(links)


def verify_snapshots(root, pages, accounts):
    by_page = defaultdict(list)
    wd = json.loads(gzip.decompress((root / "wd.json.gz").read_bytes()))
    claims = 0
    for a in accounts.values():
        for e in a.evidence.values():
            if e["kind"] == "official":
                page = pages[a.qid, e["page"], e["sha256"], e["captured_at"]]
                path = root / "pages" / (digest(page["requested"].encode()) + ".gz")
                by_page[path, e["sha256"]].append(e)
            elif e["kind"] in ("wikidata", "inactive", "uncertain"):
                obj = wd[a.qid]
                entity = obj["entity"]
                require(entity["id"] == a.qid and obj["captured_at"] == e["captured_at"]
                        and str(entity["lastrevid"]) == e["revision"]
                        and entity["entity_sha256"] == e["entity_sha256"], "wrong entity")
                claim, = [s for s in entity["claims"][e["pid"]] if s["id"] == e["guid"]]
                value = claim["mainsnak"]["datavalue"]["value"]
                account_id = identity(a.platform, a.url)[0]
                if a.platform != "youtube":
                    value = value.lower().removeprefix("@")
                if a.platform == "weibo":
                    value = value.removeprefix("u/")
                require(claim["rank"] == e["rank"] and value == account_id, "claim mismatch")
                claims += 1
    with ThreadPoolExecutor(max_workers=4) as pool:
        count = sum(pool.map(verify_page, ((p, h, items) for (p, h), items in by_page.items())))
    return dict(page_snapshots=len(by_page), links_checked=count, claims_checked=claims)
