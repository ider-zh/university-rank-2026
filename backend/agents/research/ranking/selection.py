"""Read the signed-off seed order. No sorting, popularity filters or replacement schools."""

import gzip
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from backend.ranking.rosters.roster_client import decode, read_bundle, require, seed_catalog, verified
from ..store import digest, encode
from ..tools import Fault
from ..web import safe

FIRST = 20
VERSION = "unirank-research-input/2"
LANGUAGE = {
    "LR": "en",
    "CN": "zh",
    "TW": "zh",
    "US": "en",
    "GA": "fr",
    "ID": "id",
    "KR": "ko",
    "FR": "fr",
    "DZ": "fr",
    "JO": "ar",
    "GB": "en",
}
UNIT = re.compile(r"(?i)\bfaculty of\b|university,\s*school of|\bdepartment of\b|院系|附属医院")


def named(row, item):
    """Read only identifiers, public names and website claims. Never read alumni."""
    q = row["qid"]
    require(item["qid"] == q, "wrong school")
    names = list(dict.fromkeys([row["title"], *row["aliases"]]))
    country = row["country"]
    preferred = LANGUAGE.get(country, "en")
    links = item.get("links", {})
    for key in (preferred, "en", "zh", "fr", "id", "ro", "ko", "ar"):
        text = links.get(key)
        if isinstance(text, str) and text.strip() and len(text) <= 150 and text not in names:
            names.append(text)
    sites = []
    for _, claim in item["claims"]:
        if claim.get("property_id") != "P856" or claim.get("rank") not in ("preferred", "normal"):
            continue
        try:
            url = claim["value"]["value"].strip()
            # An HTTP statement may identify the hostname. Read only its HTTPS endpoint.
            if url.startswith("http://"):
                url = "https://" + url[7:]
            url = safe(url.split("#")[0])
            if not urlsplit(url).query and url not in sites:
                sites.append(url)
        except (Fault, ValueError, TypeError, AttributeError, KeyError):
            continue
    return {
        "qid": q,
        "title": row["title"],
        "aliases": names,
        "country": country,
        "language": preferred,
        "websites": sites,
        "hasWikipedia": row["hasWikipedia"],
        "pool": row["pool"],
        "subjectCheck": "unit" if UNIT.search(row["title"]) else "school",
    }


def make_plan(rosters=None, queue=None):
    bundle = read_bundle(Path(rosters or os.environ["UNIRANK_ROSTER_ROOT"]))
    queue = queue or os.environ["RESEARCH_QUEUE"]
    release, manifest, period = bundle
    # seed_catalog validates the whole file, every distinct QID and the membership digest.
    catalog = seed_catalog(bundle)
    raw = verified(bundle, period["file"])
    rows = [decode(line) for line in gzip.decompress(raw).splitlines()[:FIRST]]
    ids = [row["qid"] for row in rows]
    require(len(ids) == FIRST and ids == list(catalog)[:FIRST], "wrong prefix")
    db = sqlite3.connect(Path(queue).resolve(strict=True).as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("PRAGMA query_only=1")
        db.execute("BEGIN")
        require(db.execute("PRAGMA query_only").fetchone() == (1,), "read only")
        actual = [
            db.execute(
                """SELECT body FROM inputs WHERE qid=? AND qid IN
                                (SELECT qid FROM university_seeds)""",
                (qid,),
            ).fetchone()
            for qid in ids
        ]
        require(all(actual), "missing public identifiers")
    finally:
        db.close()
    schools = [
        dict(named(r, decode(value[0])), position=i) for i, (r, value) in enumerate(zip(rows, actual), 1)
    ]
    plan = {
        "schema": VERSION,
        "source": "university_seeds",
        "release": release.name,
        "count": period["count"],
        "membership": period["qidDigest"],
        "file": period["file"],
        "fileSha256": manifest["files"][period["file"]],
        "orderSha256": digest(ids),
        "schools": schools,
    }
    return dict(plan, selectionSha256=digest(plan))


def validate(plan):
    require(plan.get("schema") == VERSION and plan.get("source") == "university_seeds", "source")
    base = {key: v for key, v in plan.items() if key != "selectionSha256"}
    require(plan.get("selectionSha256") == digest(base), "selection digest")
    rows = plan["schools"]
    require([r["position"] for r in rows] == list(range(1, FIRST + 1)), "order")
    ids = [r["qid"] for r in rows]
    require(
        len(set(ids)) == FIRST
        and all(re.fullmatch(r"Q[1-9][0-9]*", q) for q in ids)
        and digest(ids) == plan["orderSha256"],
        "selected identifiers",
    )
    return plan


def pin(root, *, verify=False, rosters=None, queue=None):
    file = Path(root) / "selection.json"
    if not file.exists():
        require(verify, "input not pinned")
        plan = validate(make_plan(rosters, queue))
        file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with file.open("xb") as target:
            target.write((encode(plan) + "\n").encode())
        return plan
    plan = validate(decode(file.read_bytes()))
    if verify:
        require(plan == make_plan(rosters, queue), "seed changed, preserve previous batch")
    return plan
