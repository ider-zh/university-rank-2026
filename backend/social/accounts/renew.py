"""Prepare private renewal evidence. Publication still requires a separately pinned ledger."""
import json
import re
import unicodedata
from collections import Counter
from datetime import timedelta

from lxml import etree, html

from backend.ranking.rosters.roster_client import decode, require

from .agent import ACTOR, POLICY, validate
from .observations import Cache
from .review import AFFILIATE, stamp
from .sources import table
from .verify import direct, same_as

FIELDS = ("qid", "name", "platform", "account_id", "url", "review_digest")


def slug(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return re.sub("[^a-z0-9]+", "-", "".join(c for c in text if not unicodedata.combining(c))).strip("-")


def indexed(path):
    result = {}
    if path:
        for line in path.read_bytes().splitlines():
            item = decode(line)
            key = item["review_digest"]
            require(key not in result, "duplicate renewal input")
            result[key] = item
    return result


def directory(tree, meta, row, owner):
    title = " ".join(tree.findtext(".//title", "").split())
    platform = row["platform"]
    suffix = {"youtube": "YouTube Channel", "instagram": "Instagram Page", "x": "X (Twitter) Page"}[platform]
    ending = " " + suffix + " Review & Stats | uniRank.org"
    name = title.removesuffix(ending)
    if not title.endswith(ending) or slug(name) != slug(owner) or not slug(owner):
        return None
    entry = dict(url=meta["url"], sha256=meta["sha256"], title=title, owner=name,
                 checked_at=meta["captured_at"])
    if platform == "youtube":
        ids = tree.xpath('//td//div[contains(concat(" ",normalize-space(@class)," "),'
                         ' " g-ytsubscribe ")]/@data-channelid')
        text = tree.xpath('//meta[@name="description"]/@content')
        if ids != [row["account_id"]] or not any("official YouTube channel" in s for s in text):
            return None
        entry.update(channel_ids=ids, official=True)
    else:
        links = sorted({a for a in tree.xpath("//td//a/@href") if direct(a, platform, row["url"])})
        if not links:
            return None
        entry.update(hrefs=links)
    return entry


def school(tree, meta, row):
    for node in tree.xpath("//a[@href]"):
        if not direct(node.get("href"), row["platform"], row["url"]):
            continue
        label = " ".join([node.text_content(), node.get("aria-label", ""), node.get("title", "")])
        if AFFILIATE.search(label):
            return None
        for parent in node.iterancestors():
            region = " ".join([str(parent.tag), parent.get("class", ""), parent.get("id", ""),
                               parent.get("role", "")])
            if re.search("header|footer|contentinfo|masthead", region, re.I):
                return dict(meta, profile=row["url"], location="navigation")
    for script in tree.xpath('//script[@type="application/ld+json"]'):
        try:
            if any(direct(h, row["platform"], row["url"]) for h in same_as(json.loads(script.text or ""))):
                return dict(meta, profile=row["url"], location="sameAs")
        except ValueError:
            continue
    return None


def inspect_page(cache, url, now, parse, *args):
    status, meta, raw = cache.read(url, now)
    if status != "200":
        return status, None
    try:
        result = parse(html.fromstring(raw, parser=html.HTMLParser(encoding="utf-8")), meta, *args)
    except (etree.ParserError, ValueError):
        return "unreadable", None
    return ("matched", result) if result else ("mismatch", None)


def check_claim(cache, now, row, claim):
    url = "https://www.wikidata.org/wiki/Special:EntityData/" + row["qid"] + ".json"
    status, meta, raw = cache.read(url, now)
    if status != "200":
        return status, None
    try:
        entity = decode(raw)["entities"][row["qid"]]
        claims = entity["claims"]
        live = [s for s in claims[claim["pid"]] if s["rank"] != "deprecated"]
        if (entity["id"] != row["qid"] or claims.get("P576") or claims.get("P1366")
                or len(live) != 1 or live[0]["id"] != claim["guid"]
                or live[0]["rank"] not in ("preferred", "normal")
                or live[0]["mainsnak"]["datavalue"]["value"] != claim["literal"]
                or int(entity["lastrevid"]) < int(claim["revision"])):
            return "changed", None
        qualifiers = live[0].get("qualifiers", {})
        if "P582" in qualifiers or any(s["datavalue"]["value"]["time"][1:11] > now.date().isoformat()
                                       for s in qualifiers.get("P580", [])):
            return "date_review", None
        return "matched", dict(meta, guid=claim["guid"], literal=claim["literal"],
                               pid=claim["pid"], revision=entity["lastrevid"])
    except (KeyError, TypeError, ValueError):
        return "unreadable", None


def lookup(row, country, mapping, old):
    owner = mapping.get("owner", row["name"])
    route = mapping.get("route", country.lower() + "/uni/" + slug(owner))
    if old and old["source"].startswith("https://www.unirank.org/"):
        return old["source"], re.split(r" X \(Twitter\) Page| Instagram Page| YouTube Channel", old["title"])[0]
    if not re.fullmatch("[a-z]{2}/uni/[a-z0-9-]+", route):
        return None, owner
    return f"https://www.unirank.org/{route}/{row['platform']}/", owner


def assess(cache, now, row, account, old, country, mapping, video, result, within):
    p = row["platform"]
    if p not in ("instagram", "x", "youtube"):
        return "no_approved_directory"
    if mapping.get("hold"):
        return "scope_review"
    if old and stamp(old["expires_at"]) > now + timedelta(days=within):
        return "not_due"
    if p != "youtube":
        video = None
    if video and video["website_check"] != "current_direct_link":
        return "website_" + video["website_check"]
    if p == "youtube" and (not video or any(row[k] != video[k] for k in FIELDS)):
        return "video_check_needed"
    url, owner = lookup(row, country, mapping, old)
    if not url:
        return "directory_route_needed"
    result["source"] = url
    status, entry = inspect_page(cache, url, now, directory, row, owner)
    if not entry:
        return "directory_" + status
    result["directory"] = entry
    observed = stamp(entry["checked_at"])
    if old and observed <= stamp(old["at"]):
        return "no_new_observation"
    if p == "youtube" and (video["platform_check"] != "unavailable"
                           or video.get("agent_advice", "institution") != "institution"
                           or video["reviewer"] != "video-254-website-v1"):
        return "video_review"
    evidence = account.evidence
    pages = [k for k, e in evidence.items() if e["kind"] == "official" and e["prominent"] == "1"]
    claims = [k for k, e in evidence.items() if e["kind"] == "wikidata"]
    if video:
        pages = [k for k in pages if evidence[k]["page"] == video["website"]
                 and evidence[k]["locator"] == video["locator"] and evidence[k]["sha256"] == video["website_digest"]]
        claims = [k for k in claims if evidence[k]["permalink"] == video["wikidata"]]
    if not pages or not claims:
        return "evidence_changed"

    def choose(k):
        return evidence[k]["captured_at"], k

    website, claim = max(pages, key=choose), max(claims, key=choose)
    if old and old["official_ref"] in pages:
        website = old["official_ref"]
    page = evidence[website]
    school_at = stamp(page["captured_at"])
    claim_at = stamp(evidence[claim]["captured_at"])
    record = {k: row[k] for k in FIELDS}
    at = observed
    if video:
        record["current"] = video
        at = max(at, stamp(video["checked_at"]))
        school_at = max(school_at, stamp(video["checked_at"]))
    refresh = (stamp(video["expires_at"]) <= now + timedelta(days=3) if video
               else old or school_at + timedelta(days=8) <= now)
    if refresh:
        result["school"] = page["page"]
        status, proof = inspect_page(cache, page["page"], now, school, row)
        if not proof:
            return "school_" + status
        record["school_check"] = proof
        school_at = stamp(proof["captured_at"])
        at = max(at, school_at)
        if (old and school_at <= stamp(old["at"])) or (video and school_at <= stamp(video["checked_at"])):
            return "no_new_school_check"
    if claim_at + timedelta(days=8) <= now:
        status, proof = check_claim(cache, now, row, evidence[claim])
        if not proof:
            return "claim_" + status
        record["claim_check"] = proof
        claim_at = stamp(proof["captured_at"])
        at = max(at, claim_at)
    expires = min(at + timedelta(days=7), min(school_at, claim_at) + timedelta(days=14, seconds=-1))
    if video:
        expires = min(expires, school_at + timedelta(days=7) if refresh else stamp(video["expires_at"]))
    if expires <= max(at, now) or at < stamp(row["evidence_at"]):
        return "refresh_archive_or_video"
    if old and expires <= stamp(old["expires_at"]):
        return "no_validity_gain"
    record.update(action="approve", actor=ACTOR, policy=POLICY, scope="institution", is_primary=True,
                  official_ref=website, claim_ref=claim, title=entry["title"], source=url, directory=entry,
                  at=at.strftime("%Y-%m-%dT%H:%M:%SZ"), observed_at=entry["checked_at"],
                  expires_at=expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  reason=f"{entry['owner']} · {p} · {row['account_id']} · institutional directory, "
                         "official school link and active claim agree")
    validate(record)
    result["proposal"] = record
    return "renewal_proposed" if old else "addition_proposed"


def prepare(args, accounts, rows, history, prior, now, write):
    cache = Cache(args.renew_cache, args.read_limit)
    mapping = indexed(args.directory_map)
    video = indexed(args.video_checks)
    previous = {r["review_digest"]: r for r in prior}
    human = {(r["qid"], r["platform"], r["url"]) for r in history}
    country = {s["qid"]: s["country"] for s in table(args.archive, "schools")}
    work = [r for r in rows if r["required_reviews"] == 1 and not r["reasons"]
            and {"official", "wikidata"} <= set(r["sources"])]

    def priority(row):
        old = previous.get(row["review_digest"])
        if old:
            return 0, old["expires_at"]
        url, _ = lookup(row, country[row["qid"]], mapping.get(row["review_digest"], {}), old)
        return (1 if row["platform"] == "youtube" else 2, cache.last(url) if url else "")

    report = []
    try:
        for row in sorted(work, key=priority):
            ref = row["review_digest"]
            key = row["qid"], row["platform"], row["url"]
            old = previous.get(ref)
            item = dict({k: row[k] for k in FIELDS}, current_status=row["status"],
                        expires_at=row.get("expires_at"), previous_expiry=old and old["expires_at"])
            if key in human or row["status"] not in ("candidate", "verified"):
                reason = "protected"
            else:
                reason = assess(cache, now, row, accounts[key], old, country[row["qid"]],
                                mapping.get(ref, {}), video.get(ref), item, args.renew_within_days)
            report.append(dict(item, result=reason))
    finally:
        cache.close()
    report.sort(key=lambda item: item["review_digest"])
    proposals = [r["proposal"] for r in report if "proposal" in r]
    return dict(total=len(report), requests=cache.calls, proposed=len(proposals),
                reasons=dict(Counter(r["result"] for r in report)),
                audit_sha256=write(args.private / "renewals.jsonl", report),
                proposed_sha256=write(args.private / "proposed.jsonl", proposals))
