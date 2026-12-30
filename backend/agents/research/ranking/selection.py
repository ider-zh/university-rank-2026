"""Read the signed-off seed order. No sorting, popularity filters or replacement schools."""

import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from backend.ranking.rosters.roster_client import decode, read_seed_bundle, require, seed_records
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


def remaining_pool_chunks(bundle=None, completed_qids=(), size=FIRST, *, rosters=None) -> list[tuple[int, int]]:
    """Return contiguous slices of the original file, splitting at every completed QID."""
    require(type(size) is int and size > 0, "chunk size")
    require(bundle is None or rosters is None, "multiple seed sources")
    if bundle is None:
        bundle = read_seed_bundle(rosters)
    completed = set(completed_qids)
    chunks = []
    records = seed_records(bundle)
    start = 0
    for i, q in enumerate(records):
        if q in completed:
            if i > start:
                chunks.append((start, i - start))
            start = i + 1
        elif i + 1 - start == size:
            chunks.append((start, size))
            start = i + 1
    if start < len(records):
        chunks.append((start, len(records) - start))
    return chunks


def pool_chunks(bundle=None, size=FIRST, *, rosters=None) -> list[tuple[int, int]]:
    return remaining_pool_chunks(bundle, (), size, rosters=rosters)


def _chunk_length(total, offset, size):
    require(type(total) is int and type(offset) is int and 0 <= offset < total, "chunk offset")
    require(type(size) is int and size > 0, "chunk size")
    length = min(size, total - offset)
    if (offset, size) == (0, FIRST):
        require(length == FIRST, "wrong prefix")
    return length


def make_plan(rosters=None, queue=None, *, offset=0, size=FIRST):
    bundle = read_seed_bundle(rosters)
    queue = queue or os.environ["RESEARCH_QUEUE"]
    release, manifest, period = bundle
    catalog = seed_records(bundle)
    length = _chunk_length(period["count"], offset, size)
    ids = list(catalog)[offset:offset + length]
    db = sqlite3.connect(Path(queue).resolve(strict=True).as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("PRAGMA query_only=1")
        db.execute("BEGIN")
        require(db.execute("PRAGMA query_only").fetchone() == (1,), "read only")
        actual = [
            db.execute(
                """SELECT body FROM inputs WHERE qid=? AND EXISTS
                   (SELECT 1 FROM university_seeds s WHERE s.qid=inputs.qid)""",
                (qid,),
            ).fetchone()
            for qid in ids
        ]
        require(all(actual), "missing public identifiers")
    finally:
        db.close()
    schools = [
        dict(named(catalog[q], decode(value[0])), position=i)
        for i, (q, value) in enumerate(zip(ids, actual, strict=True), 1)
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
    if (offset, size) != (0, FIRST):
        plan.update(offset=offset, size=size)
    return dict(plan, selectionSha256=digest(plan))


def validate(plan):
    require(plan.get("schema") == VERSION and plan.get("source") == "university_seeds", "source")
    base = {key: v for key, v in plan.items() if key != "selectionSha256"}
    require(plan.get("selectionSha256") == digest(base), "selection digest")
    require(("offset" in plan) == ("size" in plan), "chunk fields")
    length = _chunk_length(plan["count"], plan.get("offset", 0), plan.get("size", FIRST))
    rows = plan["schools"]
    require(len(rows) == length and all(type(r["position"]) is int and r["position"] == i
                                        for i, r in enumerate(rows, 1)), "order")
    ids = [r["qid"] for r in rows]
    require(
        all(isinstance(q, str) and re.fullmatch(r"Q[1-9][0-9]*", q) for q in ids)
        and len(set(ids)) == length
        and digest(ids) == plan["orderSha256"],
        "selected identifiers",
    )
    return plan


def pin(root, *, verify=False, rosters=None, queue=None, offset=None, size=None):
    file = Path(root) / "selection.json"
    if not file.exists():
        require(verify, "input not pinned")
        plan = validate(make_plan(rosters, queue, offset=0 if offset is None else offset,
                                  size=FIRST if size is None else size))
        file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with file.open("xb") as target:
            target.write((encode(plan) + "\n").encode())
        return plan
    plan = validate(decode(file.read_bytes()))
    start, limit = plan.get("offset", 0), plan.get("size", FIRST)
    require((offset is None or offset == start) and (size is None or size == limit),
            "chunk changed, preserve previous batch")
    if verify:
        require(plan == make_plan(rosters, queue, offset=start, size=limit), "seed changed, preserve previous batch")
    return plan
