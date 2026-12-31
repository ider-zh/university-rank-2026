"""Account identity, evidence adjudication and allowlisted public projection."""
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from backend.ranking.rosters.build import pack
from backend.ranking.rosters.roster_client import digest, require
from backend.pipelines.website_collection.collect import SPEC

RULES = {
    "facebook": r"[a-z0-9][a-z0-9.]{0,99}",
    "instagram": r"[a-z0-9_][a-z0-9_.]{0,29}",
    "x": r"[a-z0-9_]{1,15}",
    "bilibili": r"[1-9][0-9]{0,19}",
    "weibo": r"[1-9][0-9]{0,19}",
    "youtube": r"UC[A-Za-z0-9_-]{22}|@[a-z0-9_][a-z0-9_.-]{2,29}",
}
RESERVED = set(("share sharer intent login signup signin logout register account accounts oauth "
                "home search i explore help about privacy terms settings hashtag hashtags status "
                "follow dialog reel reels groups posts post events videos video watch live pages "
                "people stories story p tv direct channel user playlist shorts redirect link "
                "photos plugins policies policy music marketplace business notifications messages "
                "ads reports bookmarks campaigns instagram facebook twitter youtube x meta threads "
                "web connect authorize consent sharearticle developer developers profile").split())
AFFILIATE = re.compile(
    "alumni|alumnae|hospital|athletic|admissions?|student|department|"
    "faculty|library|sports|football|basketball|medicalcenter|businessschool|pressroom|"
    "campuslife|career|fundraising|podcast|president|chancellor|professor", re.I
)
VIDEO = {"youtube", "bilibili"}
FALLBACK_POLICY = "wikidata-fallback-v1"
FALLBACK_ACTOR = "wikidata-fallback-policy"
FALLBACK_BLOCK = {"outside_owner", "shared", "entity_review", "scope_review",
                  "link_review", "domain_review", "inactive_claim", "uncertain_claim"}

_YOUTUBE_ALIASES = {}
_YOUTUBE_PATH_ALIASES = {}


def configure_youtube_paths(mapping):
    """Register pinned user/c/@handle path-to-channel mappings verified via the YouTube Data API."""
    cleaned = {}
    for raw, channel_id in dict(mapping).items():
        require(isinstance(raw, str) and raw.isascii(), "invalid youtube path alias")
        key = "/" + raw.strip("/")
        low = key[1:].lower()
        if low.startswith("user/") or low.startswith("c/"):
            value = low.split("/", 1)[1]
            require(re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,59}", value) and value not in RESERVED,
                    "invalid youtube path alias")
        elif key.startswith("/@"):
            handle = key[1:]
            require(re.fullmatch(RULES["youtube"].split("|")[1], handle.lower())
                    and handle[1:].lower() not in RESERVED, "invalid youtube handle alias")
        else:
            vanity = key[1:]
            configure_youtube_aliases({vanity: channel_id})
        require(isinstance(channel_id, str) and re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel_id),
                "invalid channel id")
        cleaned[low] = channel_id
    for key, value in cleaned.items():
        if key in _YOUTUBE_PATH_ALIASES:
            require(_YOUTUBE_PATH_ALIASES[key] == value, "conflicting youtube path alias")
    _YOUTUBE_PATH_ALIASES.update(cleaned)


def configure_youtube_aliases(mapping):
    """Register pinned vanity-to-channel mappings verified via the YouTube Data API."""
    cleaned = {}
    for vanity, channel_id in dict(mapping).items():
        require(isinstance(vanity, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{2,79}", vanity)
                and vanity.lower() not in RESERVED and not vanity.startswith(("@", "UC"))
                and not vanity.endswith((".", "-", ".php", ".html")) and ".." not in vanity,
                "invalid vanity alias")
        require(isinstance(channel_id, str) and re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel_id),
                "invalid channel id")
        cleaned[vanity] = channel_id
    for key, value in cleaned.items():
        if key in _YOUTUBE_ALIASES:
            require(_YOUTUBE_ALIASES[key] == value, "conflicting vanity alias")
    _YOUTUBE_ALIASES.update(cleaned)


def stamp(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value),
            "expected UTC timestamp")
    return datetime.fromisoformat(value[:-1]).replace(tzinfo=timezone.utc)


def identity(platform, url):
    require(platform in RULES and isinstance(url, str) and url.isascii()
            and not re.search(r"[\x00-\x20\\%?#\x7f]", url), "invalid profile")
    parsed = urlsplit(url)
    require(parsed.scheme == "https" and parsed.hostname == parsed.netloc.lower(), "invalid authority")
    host = parsed.hostname.removeprefix("www.")
    spec = SPEC[platform]
    prefix = spec.get("account_id", spec.get("handle"))
    path = parsed.path.removesuffix("/")
    if (platform == "youtube" and host == "youtube.com" and path.startswith("/")
            and path[1:].lower() in _YOUTUBE_PATH_ALIASES):
        target = _YOUTUBE_PATH_ALIASES[path[1:].lower()]
        return target, "https://www.youtube.com/channel/" + target
    if (platform == "youtube" and host == "youtube.com" and path.startswith("/")
            and not path.startswith(("/channel/", "/@")) and path[1:] in _YOUTUBE_ALIASES):
        target = _YOUTUBE_ALIASES[path[1:]]
        return target, "https://www.youtube.com/channel/" + target
    if platform == "x" and host == "twitter.com":
        host = "x.com"
    if platform == "youtube" and path.startswith("/@"):
        prefix = spec["handle"].removesuffix("@")
    base = urlsplit(prefix)
    require(host == base.hostname.removeprefix("www.") and path.startswith(base.path)
            and not (platform == "bilibili" and parsed.hostname != base.hostname), "wrong platform")
    value = path[len(base.path):]
    if platform not in VIDEO or value.startswith("@"):
        value = value.lower()
    require(re.fullmatch(RULES[platform], value) and value.lstrip("@") not in RESERVED
            and not value.endswith((".", "-", ".php", ".html")) and ".." not in value,
            "invalid account id")
    return value, prefix + value


@dataclass
class Account:
    qid: str
    platform: str
    url: str
    name: str
    evidence: dict = field(default_factory=dict)
    flags: set[str] = field(default_factory=set)

    def add(self, kind, source):
        item = dict(source, kind=kind, qid=self.qid, url=self.url)
        self.evidence[digest(pack(item))] = item

    @property
    def key(self):
        return self.qid, self.platform, self.url

    def evaluate(self, now, version, decisions):
        value, canonical = identity(self.platform, self.url)
        require(canonical == self.url and self.evidence, "invalid account")
        flags = self.flags.copy()
        kinds = set()
        latest = ""
        for item in self.evidence.values():
            when = item["captured_at"]
            require(stamp(when) <= now, "future evidence")
            latest = max(when, latest)
            kinds.add(item["kind"])
        if (self.platform not in VIDEO or value.startswith("@")) and AFFILIATE.search(value):
            flags.add("scope_review")
        if value.startswith("@"):
            flags.add("resolve_handle")
        if "official" not in kinds:
            flags.add("missing_direct_link")
        if "inactive" in kinds:
            flags.add("inactive_claim")
        risk = flags - {"missing_direct_link", "resolve_handle"}
        reasons = sorted(flags)
        refs = sorted(self.evidence)
        binding = digest(pack([version, self.key, self.name, refs, reasons]))
        prominent = any(e["kind"] == "official" and e.get("prominent") == "1"
                        for e in self.evidence.values())
        required = 2 if risk or "wikidata" not in kinds or not prominent else 1
        row = dict(qid=self.qid, platform=self.platform, account_id=value, name=self.name,
                   url=self.url, status="conflict" if risk else "candidate", is_primary=False,
                   evidence_refs=refs, reasons=reasons, review_digest=binding, required_reviews=required,
                   evidence_at=latest, scope="unknown", sources=sorted(kinds))
        if "inactive" in kinds and not kinds & {"wikidata", "official", "uncertain"}:
            row["status"] = "inactive"
        approvals = {}
        previous = ""
        for decision in decisions:
            when = decision["at"]
            require(previous <= when and stamp(when) <= now, "out-of-order decision")
            previous = when
            actor = decision["reviewer"]
            require(re.fullmatch(r"[a-z][a-z0-9_-]{1,63}", actor), "invalid reviewer")
            action = decision["action"]
            if action in ("reopen", "approve") and decision["review_digest"] != binding:
                continue
            if action in ("withdraw", "reject", "reopen"):
                approvals.clear()
                if action == "reopen":
                    row["status"] = "conflict" if risk else "candidate"
                else:
                    row["status"] = "inactive" if action == "withdraw" else "rejected"
                continue
            require(action == "approve", "unknown decision")
            require(row["status"] in ("candidate", "conflict") and when >= latest
                    and decision["scope"] == "institution" and type(decision["is_primary"]) is bool
                    and latest <= decision["checked_at"] <= when
                    and stamp(decision["checked_at"]) <= now
                    and decision["platform_url"] == canonical
                    and sorted(decision["resolved"]) == reasons and decision["reason"].strip(),
                    "unresolved or expired approval")
            if stamp(decision["expires_at"]) <= now:
                approvals.pop(actor, None)
            else:
                approvals[actor] = decision
        primary = {d["is_primary"] for d in approvals.values()}
        if (len(approvals) >= required and len(primary) == 1
                and "official" in kinds and "resolve_handle" not in flags
                and not flags & {"inactive_claim", "uncertain_claim", "entity_review", "outside_owner"}):
            row.update(status="verified", scope="institution", is_primary=primary.pop(),
                       verified_at=max(d["at"] for d in approvals.values()),
                       expires_at=min(d["expires_at"] for d in approvals.values()),
                       review_refs=sorted(digest(pack(d)) for d in approvals.values()))
        elif len(primary) > 1:
            row.update(status="conflict", reasons=sorted(flags | {"review_disagreement"}))
        return row


def adjudicate(accounts, now, version, history):
    groups, owners, events = defaultdict(list), defaultdict(list), defaultdict(list)
    for account in accounts.values():
        groups[account.qid, account.platform].append(account)
        owners[account.url].append(account)
    for event in history:
        key = event["qid"], event["platform"], event["url"]
        require(identity(key[1], key[2])[1] == key[2], "noncanonical decision")
        events[key].append(event)
    for group in groups.values():
        if len(group) > 1:
            for a in group:
                a.flags.add("multiple")
    for group in owners.values():
        if len(group) > 1:
            for a in group:
                a.flags.add("shared")
    rows = {k: a.evaluate(now, version, events[k]) for k, a in accounts.items()}
    for reason, grouped in (("shared", owners), ("primary_collision", groups)):
        for group in grouped.values():
            live = [rows[a.key] for a in group if rows[a.key]["status"] not in ("inactive", "rejected")]
            if reason == "primary_collision":
                live = [r for r in live if r["is_primary"]]
            if len(live) > 1:
                for row in live:
                    row.update(status="conflict", scope="unknown", is_primary=False,
                               reasons=sorted(set(row["reasons"]) | {reason}))
                    for key in ("verified_at", "expires_at", "review_refs"):
                        row.pop(key, None)
    apply_wikidata_fallback(rows, accounts, owners, now)
    return list(rows.values())


def _public_key(row):
    value = row["account_id"]
    if row["platform"] in ("facebook", "instagram", "x"):
        value = value.lower()
    if row["platform"] == "facebook":
        value = value.replace(".", "")
    return row["platform"], value


def apply_wikidata_fallback(rows, accounts, owners, now):
    """Use verified active Wikidata claims as fallback when official direct-link evidence is absent.

    Source disagreement and multiple candidates select one deterministic primary account instead of
    vetoing the whole (school, platform) group. Existing verified primary accounts and explicit
    reject/withdraw decisions are never overridden.
    """
    all_rows = list(rows.values())
    url_qids = defaultdict(set)
    claims = defaultdict(set)
    for row in all_rows:
        url_qids[row["url"]].add(row["qid"])
        if row["status"] not in ("inactive", "rejected"):
            claims[_public_key(row)].add(row["qid"])
    grouped = defaultdict(list)
    for row in all_rows:
        grouped[row["qid"], row["platform"]].append(row)

    verified_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    expires_at = (now + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for group in grouped.values():
        if any(r["status"] == "verified" and r["is_primary"] and r["scope"] == "institution"
               for r in group):
            continue
        ids = Counter(r["account_id"] for r in group)
        eligible = []
        for r in group:
            if (r["status"] in ("inactive", "rejected") or "wikidata" not in r["sources"]
                    or "official" in r["sources"] or r["account_id"].startswith("@")
                    or FALLBACK_BLOCK & set(r["reasons"])
                    or len(url_qids[r["url"]]) != 1 or ids[r["account_id"]] != 1
                    or len(claims[_public_key(r)]) != 1):
                continue
            account = accounts[r["qid"], r["platform"], r["url"]]
            preferred = any(e["kind"] == "wikidata" and e.get("rank") == "preferred"
                            for e in account.evidence.values())
            score = ("legacy" not in r["sources"], not preferred, len(r["reasons"]), r["url"])
            eligible.append((score, r))
        if not eligible:
            continue
        winner = min(eligible, key=lambda item: item[0])[1]
        record = dict(policy=FALLBACK_POLICY, actor=FALLBACK_ACTOR, qid=winner["qid"],
                      platform=winner["platform"], url=winner["url"],
                      account_id=winner["account_id"], scope="institution", is_primary=True,
                      evidence_refs=winner["evidence_refs"], verified_at=verified_at,
                      expires_at=expires_at)
        for row in group:
            if row is winner:
                continue
            if row["status"] not in ("inactive", "rejected"):
                row.update(status="candidate", is_primary=False)
                for key in ("verified_at", "expires_at", "review_refs"):
                    row.pop(key, None)
        winner.update(status="verified", scope="institution", is_primary=True,
                      required_reviews=1, verified_at=verified_at, expires_at=expires_at,
                      review_refs=[digest(pack(record))], verification_method="policy",
                      verification_policy=FALLBACK_POLICY, verification_actor=FALLBACK_ACTOR)


def projection(rows):
    for row in rows:
        if row["status"] == "verified" and row["is_primary"] is True and row["scope"] == "institution":
            require(row["verified_at"] and row["evidence_refs"] and row["review_refs"] and
                    identity(row["platform"], row["url"]) == (row["account_id"], row["url"]),
                    "invalid approved identity")
            yield {key: row[key] for key in ("qid", "platform", "account_id", "name", "url")}
