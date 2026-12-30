"""Apply a separately pinned, evidence-bound Agent review to the v1 result."""
import re
from datetime import timedelta
from urllib.parse import urlsplit

from backend.ranking.rosters.build import pack
from backend.ranking.rosters.roster_client import digest, require

from .review import VIDEO, identity, stamp
from .verify import direct

POLICY = "institution-255-v1"
ACTOR = "social-accounts-agent"
DIRECTORIES = {
    "kurve.gg": {"youtube"},
    "handledex.com": {"x"},
    "www.unirank.org": {"instagram", "x", "youtube"},
}


def video_evidence(record, at):
    check = record["current"]
    keys = ("qid", "platform", "account_id", "review_digest")
    refreshed = record.get("school_check")
    if refreshed:
        require(record["source"].startswith("https://www.unirank.org/")
                and refreshed["url"] == check["website"] and refreshed["profile"] == record["url"]
                and stamp(check["checked_at"]) < stamp(refreshed["captured_at"]) <= at
                and stamp(record["expires_at"]) <= stamp(refreshed["captured_at"]) + timedelta(days=7),
                "invalid video school recheck")
    require(all(check[k] == record[k] for k in keys)
            and check["url"] == record["url"] and check["name"] == record["name"]
            and check["reviewer"] == "video-254-website-v1"
            and check["website_check"] == "current_direct_link"
            and re.fullmatch("[a-f0-9]{64}", check["current_sha256"])
            and check["platform_check"] == "unavailable"
            and ("agent_advice" not in check or check["agent_advice"] == "institution")
            and (refreshed or (at - timedelta(days=7) <= stamp(check["checked_at"]) <= at
                               and stamp(record["expires_at"]) <= stamp(check["expires_at"]))),
            "invalid current video evidence")
    if "designation" not in record:
        require(record["source"].startswith("https://www.unirank.org/"), "missing designation")
        return
    designation = record["designation"]
    require(all(designation[k] == record[k] for k in keys)
            and designation["reviewer"] == "video-254-directory-v1"
            and designation["verification"] == "university_designation"
            and designation["scope"] == "institution" and designation["active"] is None
            and designation["corroborating_url"] == check["school_directory"]
            and re.fullmatch("[a-f0-9]{64}", designation["sha256"])
            and re.fullmatch("[a-f0-9]{64}", designation["corroborating_sha256"])
            and at - timedelta(days=7) <= stamp(designation["observed_at"]) <= at
            and stamp(record["expires_at"]) <= stamp(designation["expires_at"]),
            "invalid current video evidence")


def validate(record):
    p = record["platform"]
    source = urlsplit(record["source"])
    require(record["actor"] == ACTOR and record["policy"] == POLICY
            and record["action"] == "approve" and record["scope"] == "institution"
            and record["is_primary"] is True and record["reason"].strip()
            and record["name"].strip() and record["title"].strip()
            and source.scheme == "https" and p in DIRECTORIES.get(source.netloc, ())
            and source.path.strip("/") and not source.query and not source.fragment
            and identity(p, record["url"]) == (record["account_id"], record["url"])
            and not record["account_id"].startswith("@")
            and re.fullmatch("[a-f0-9]{64}", record["review_digest"]),
            "invalid agent review or source")
    at = stamp(record["at"])
    require(at - timedelta(days=60) <= stamp(record["observed_at"]) <= at
            and at < stamp(record["expires_at"]) <= at + timedelta(days=7),
            "invalid agent lifetime")
    if source.netloc == "kurve.gg":
        require(source.path == "/youtube/" + record["account_id"], "channel mismatch")
        video_evidence(record, at)
    elif source.netloc == "handledex.com":
        require(re.fullmatch(r"/ja/person/[a-z0-9-]+/", source.path)
                and record["observed_handle"] == "@" + record["account_id"],
                "directory handle mismatch")
    else:
        entry = record["directory"]
        require(re.fullmatch(rf"/[a-z]{{2}}/uni/[a-z0-9-]+/{p}/", source.path)
                and entry["url"] == record["source"] and entry["title"] == record["title"]
                and entry["checked_at"] == record["observed_at"]
                and re.fullmatch("[a-f0-9]{64}", entry["sha256"]),
                "directory profile mismatch")
        if p == "youtube":
            require(entry["channel_ids"] == [record["account_id"]]
                    and entry["title"] == entry["owner"] + " YouTube Channel Review & Stats | uniRank.org"
                    and entry["official"] is True, "directory channel mismatch")
            video_evidence(record, at)
        else:
            require(any(direct(link, p, record["url"]) for link in entry["hrefs"]),
                    "directory profile mismatch")
    return record["qid"], p, record["url"]


def apply_reviews(rows, accounts, history, records, now):
    protected = {(e["qid"], e["platform"], e["url"]) for e in history}
    index = {(r["qid"], r["platform"], r["url"]): r for r in rows}
    seen = set()
    for record in records:
        key = validate(record)
        require(key not in seen, "duplicate agent decision")
        seen.add(key)
        row = index.get(key)
        if (not row or key in protected or row["status"] != "candidate" or row["reasons"]
                or row["required_reviews"] != 1 or row["review_digest"] != record["review_digest"]
                or row["name"] != record["name"]
                or not stamp(record["at"]) <= now < stamp(record["expires_at"])):
            continue
        account = accounts[key]
        require({"official", "wikidata"} <= set(row["sources"]) <= {"official", "wikidata", "legacy"},
                "unexpected agent evidence")
        official = account.evidence[record["official_ref"]]
        claim = account.evidence[record["claim_ref"]]
        require(official["kind"] == "official" and official["prominent"] == "1"
                and official["scope_risk"] == "0" and official["domain_ok"] == "1"
                and claim["kind"] == "wikidata" and claim["state"] == "active"
                and claim["rank"] in ("normal", "preferred")
                and row["evidence_at"] <= record["at"], "agent evidence mismatch")
        if key[1] in VIDEO:
            check = record["current"]
            require(check["website_digest"] == official["sha256"]
                    and check["website"] == official["page"] and check["locator"] == official["locator"]
                    and check["wikidata"] == claim["permalink"] and check["property"] == claim["pid"]
                    and ("designation" not in record or any(
                        e["kind"] == "official" and e["page"] == record["designation"]["source"]
                        for e in account.evidence.values())), "unbound video evidence")
        captured = official["captured_at"]
        if key[1] in VIDEO:
            captured = max(captured, record["current"]["checked_at"])
        if "school_check" in record:
            proof = record["school_check"]
            require(proof["url"] == official["page"] and proof["status"] == "200"
                    and re.fullmatch("[a-f0-9]{64}", proof["sha256"])
                    and proof["profile"] == row["url"] and proof["location"] in ("navigation", "sameAs")
                    and stamp(captured) <= stamp(proof["captured_at"]) <= stamp(record["at"]),
                    "invalid school recheck")
            captured = proof["captured_at"]
        claim_at = claim["captured_at"]
        if "claim_check" in record:
            proof = record["claim_check"]
            require(proof["url"] == f"https://www.wikidata.org/wiki/Special:EntityData/{key[0]}.json"
                    and proof["status"] == "200" and re.fullmatch("[a-f0-9]{64}", proof["sha256"])
                    and all(proof[k] == claim[k] for k in ("pid", "guid", "literal"))
                    and int(proof["revision"]) >= int(claim["revision"])
                    and stamp(claim_at) <= stamp(proof["captured_at"]) <= stamp(record["at"]),
                    "invalid claim recheck")
            claim_at = proof["captured_at"]
        if min(stamp(captured), stamp(claim_at)) + timedelta(days=14) <= stamp(record["expires_at"]):
            continue
        row.update(status="verified", scope="institution", is_primary=True,
                   verified_at=record["at"], expires_at=record["expires_at"],
                   review_refs=[digest(pack(record))], verification_method="agent",
                   verification_policy=POLICY, verification_actor=ACTOR)
