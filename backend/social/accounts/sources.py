"""Join a pinned site release with the offline evidence exported by website_collection."""
import csv
import re
from collections import defaultdict
from itertools import chain
from pathlib import Path
from urllib.parse import urlsplit

from backend.pipelines.website_collection.collect import PROPS
from backend.ranking.rosters.build import pack, ranked_union
from backend.ranking.rosters.roster_client import decode, digest, membership, require

from .review import Account, RESERVED, identity
from .verify import verify_snapshots

LEGACY = {"social_media", "social_medias", "main", "ranking_dev", "v20250601",
          "youtube_official", "bilibili_official", "weibo_official"}


def roster(root: Path, batch: str):
    raw = (root / "batch.json").read_bytes()
    require(digest(raw) == batch, "wrong site batch")
    doc = decode(raw)
    require(doc["domain"] == "site" and doc["contract"] == "unirank-site-v1", "wrong site input")
    files = {f["name"]: f["sha256"] for f in doc["files"]}
    manifests = [p for p in files if re.fullmatch(r"public/data/catalog-\d{8}T\d{6}Z/manifest.json", p)]
    require(len(manifests) == 1 and len(files) == len(doc["files"]), "ambiguous catalog")
    release = manifests[0].split("/")[2]

    def read(name):
        content = (root / release / name).read_bytes()
        require(digest(content) == files[f"public/data/{release}/{name}"], "board digest mismatch")
        board = decode(content)
        require(board["release"] == release, "mixed releases")
        return board

    manifest = read("manifest.json")
    overall = read("ranking.json")["universities"]
    require(len(overall) == manifest["universityCount"] > 0 and manifest["subjects"], "empty board")
    subjects = []
    for item in manifest["subjects"]:
        key = item["id"]
        require(re.fullmatch(r"subject-[1-9]\d*", key), "subject id")
        rows = read(f"subjects/{key}.json")["rows"]
        require(len(rows) == item["count"], "subject length")
        subjects.append((key, rows))
    schools = ranked_union(overall, subjects)
    ids = {r["qid"] for r in schools}
    names = {r["id"]: r["names"]["en"] for r in overall}
    subject_ids = {r["id"] for _, rows in subjects for r in rows}
    summary = dict(batch=batch, release=release, version=doc["version"], created=doc["created"],
                   qid_digest=membership(ids), schools_total=len(ids), overall=len(overall),
                   subjects=len(subjects), subject_rows=sum(len(rows) for _, rows in subjects),
                   subject_schools=len(subject_ids), only_subject=len(ids - names.keys()))
    return schools, names, summary


def table(root, name):
    with (root / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def host(url):
    parsed = urlsplit(url)
    if parsed.scheme == "https" and parsed.netloc.lower() == parsed.hostname:
        return parsed.hostname.removeprefix("www.")
    return None


def alias_clues(root, pages, wanted):
    aliases = defaultdict(dict)
    by_page = {(p["qid"], p["page"]): p for p in pages.values() if p["domain_ok"] == "1"}
    for item in table(root, "clues"):
        q = item["qid"]
        page = by_page.get((q, item["page"]))
        if q not in wanted or not page or item["reason"] != "unsupported":
            continue
        match = re.fullmatch(r"https://(?:www\.)?(youtube|weibo)\.com/(?:(user|c|p)/)?"
                             r"([A-Za-z0-9_][A-Za-z0-9_.-]{1,79})/?", item["href"])
        if not match:
            continue
        platform, kind, value = match.groups()
        if (value.lower() in RESERVED or value.endswith((".php", ".html")) or ".." in value
                or (platform == "youtube" and kind not in ("user", "c"))
                or (platform == "weibo" and kind not in (None, "p"))):
            continue
        evidence = dict(item, captured_at=page["captured_at"], sha256=page["sha256"], kind="alias")
        aliases[q, platform, kind or "vanity", value][digest(pack(evidence))] = evidence
    return aliases


def import_evidence(root, schools, names, now, extra_official=()):
    wanted = {r["qid"] for r in schools}
    names_by_school = defaultdict(set)
    for item in table(root, "schools"):
        q = item["qid"]
        names_by_school[item["school"].casefold()].add(q)
        if q in wanted:
            names.setdefault(q, item["school"])
    accounts, outside = {}, set()

    def account(q, p, url):
        require(identity(p, url)[1] == url, "noncanonical export")
        key = q, p, url
        if key not in accounts:
            accounts[key] = Account(q, p, url, names[q])
        return accounts[key]

    for item in table(root, "accounts"):
        q, url = item["qid"], item["canonical_url"]
        if q not in wanted:
            outside.add(url)
            continue
        a = account(q, item["platform"], url)
        a.flags.update(set(item["reasons"].split("|")) - {""})
        if len(names_by_school[a.name.casefold()]) > 1:
            a.flags.add("homonym")

    with (root / "social_accounts.jsonl").open("rb") as stream:
        for line in stream:
            school = decode(line)
            q = school["qid"]
            if q not in wanted:
                continue
            for row in school["social_accounts"]:
                a = account(q, row["platform"], row["canonical_url"])
                for e in row["evidence"]:
                    if e["source_kind"] == "other":
                        require(e["observed_value"] == a.url and e["locator"].split()[0] in LEGACY,
                                "legacy identity mismatch")
                        a.add("legacy", dict(locator=e["locator"], source=e["url"],
                                             captured_at=e["captured_at"]))

    for item in table(root, "claims"):
        q, url = item["qid"], item["canonical_url"]
        if q not in wanted or not url:
            continue
        p = PROPS[item["pid"]]
        a = account(q, p, url)
        state = item["state"]
        if state == "active" and item["end_precision"]:
            # A coarser end date stops eligibility at the start of its interval.
            for bound in item["end_precision"].split("|"):
                value, precision = bound.lstrip("'+").split("/")
                length = {"9": 4, "10": 7, "11": 10}.get(precision)
                if not length or value[:length] <= now.date().isoformat()[:length]:
                    state = "expired" if length == 10 else "uncertain"
        if item["rank"] == "deprecated" or state in ("expired", "deprecated"):
            kind = "inactive"
        elif state == "active" and item["rank"] in ("normal", "preferred"):
            kind = "wikidata"
        else:
            kind = "uncertain"
            a.flags.add("uncertain_claim")
        a.add(kind, item)

    pages = {(r["qid"], r["page"], r["sha256"], r["captured_at"]): r
             for r in table(root, "pages") if r["status"] == "ok"}
    for item in chain(table(root, "official"), extra_official):
        q, url = item["qid"], item["canonical_url"]
        if q not in wanted:
            continue
        p = item["platform"]
        a = account(q, p, url)
        page = pages[q, item["page"], item["sha256"], item["captured_at"]]
        require(re.fullmatch(r"[a-f0-9]{64}", item["sha256"]), "bad page hash")
        try:
            exact = identity(p, item["href"])[1] == url
        except ValueError:
            exact = False
        if not exact:
            a.flags.add("link_review")
            a.add("unresolved", item)
            continue
        if (item["domain_ok"] != "1" or page["domain_ok"] != "1" or not host(item["page"])
                or host(item["page"]) != host(page["requested"])):
            a.flags.add("domain_review")
        if item["scope_risk"] != "0":
            a.flags.add("scope_review")
        a.add("official", item)

    for a in accounts.values():
        if a.url in outside:
            a.flags.add("outside_owner")
    return accounts, verify_snapshots(root.parent, pages, accounts), alias_clues(root, pages, wanted)
