import gzip
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from lxml import html

from backend.ranking.rosters.build import pack
from backend.ranking.rosters.roster_client import digest
from backend.social.accounts.agent import apply_reviews, validate
from backend.social.accounts.observations import Cache, origin, retry_time
from backend.social.accounts.renew import assess, check_claim, directory, school
from backend.social.accounts.review import Account, adjudicate, projection, stamp

T = "2026-12-30T01:00:00Z"
NOW = stamp(T)
SITE = "https://example.edu"
SOURCE = "https://www.unirank.org/us/uni/example-university/x/"
DIRECTORY = (b"<title>Example University X (Twitter) Page Review &amp; Stats | uniRank.org</title>"
             b'<table><tr><td><a href="https://x.com/Example">Official</a></td></tr></table>')
SCHOOL = b'<footer><a href="https://x.com/Example">Follow us</a></footer>'


class Renewal(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = Cache(self.root, 0)
        self.addCleanup(self.cache.close)
        self.account = Account("Q1", "x", "https://x.com/example", "Example University")
        self.account.add("official", dict(captured_at="2026-12-26T00:00:00Z", page=SITE,
                                          prominent="1", scope_risk="0", domain_ok="1"))
        self.account.add("wikidata", dict(captured_at="2026-12-26T00:00:00Z", state="active",
                                          rank="normal", guid="Q1$test", literal="Example",
                                          pid="P2002", revision="91"))
        self.accounts = {self.account.key: self.account}
        self.row, = adjudicate(self.accounts, NOW, "batch", [])
        self.save(SOURCE, DIRECTORY)

    def save(self, url, body, at=T):
        path = self.root / (digest(url.encode()) + ".json")
        path.write_bytes(pack(dict(url=url, captured_at=at, status="200", sha256=digest(body))))
        path.with_suffix(".gz").write_bytes(gzip.compress(body))
        return path

    def assess(self, old=None, now=NOW, within=7):
        result = {}
        reason = assess(self.cache, now, self.row, self.account, old, "US", {}, None, result, within)
        return reason, result.get("proposal")

    def project(self, proposal, now, events=()):
        rows = adjudicate(self.accounts, now, "batch", events)
        apply_reviews(rows, self.accounts, events, [proposal], now)
        return list(projection(rows))

    def test_private_draft_replay_expiry_and_withdrawal(self):
        first = self.assess()
        self.assertEqual(first, self.assess())
        reason, record = first
        self.assertEqual(reason, "addition_proposed")
        self.assertFalse(list(projection([self.row])))
        end = stamp(record["expires_at"])
        self.assertTrue(self.project(record, end - timedelta(seconds=1)))
        self.assertFalse(self.project(record, end))
        self.assertFalse(self.project(record, end + timedelta(days=1)))
        event = dict(qid="Q1", platform="x", url=self.row["url"], reviewer="alice", at=T)
        for action in ("reject", "withdraw"):
            self.assertFalse(self.project(record, NOW, [dict(event, action=action)]))
        self.assertEqual(self.assess(record, within=3)[0], "not_due")
        self.assertEqual(self.assess(record)[0], "no_new_observation")
        self.assertEqual(self.assess(record, end)[0], "directory_budget")

    def test_renewal_requires_new_school_and_directory(self):
        old = self.assess()[1]
        later = NOW + timedelta(days=1)
        self.save(SOURCE, DIRECTORY, "2026-12-31T00:00:00Z")
        self.assertEqual(self.assess(old, later)[0], "school_budget")
        self.save(SITE, SCHOOL, T)
        self.assertEqual(self.assess(old, later)[0], "school_budget")
        self.save(SITE, SCHOOL, "2026-12-31T00:30:00Z")
        reason, proposal = self.assess(old, later)
        self.assertEqual(reason, "renewal_proposed")
        self.assertGreater(proposal["expires_at"], old["expires_at"])
        self.assertTrue(self.project(proposal, later))
        with self.assertRaises(ValueError):
            self.project(dict(proposal, school_check=dict(proposal["school_check"], url=SOURCE)), later)

    def test_scope_identity_and_cached_bytes(self):
        for body in (DIRECTORY.replace(b"Example University", b"Other University"),
                     DIRECTORY.replace(b"/Example", b"/Other"),
                     DIRECTORY.replace(b"td>", b"aside>")):
            self.save(SOURCE, body)
            self.assertEqual(self.assess()[0], "directory_mismatch")
        self.assertFalse(school(html.fromstring(SCHOOL.replace(b"Follow", b"Alumni")), {}, self.row))
        path = self.save(SOURCE, DIRECTORY)
        path.with_suffix(".gz").write_bytes(gzip.compress(b"changed"))
        with self.assertRaises(ValueError):
            self.assess()

    def test_claim_renewal_must_be_same_active_statement(self):
        claim = next(e for e in self.account.evidence.values() if e["kind"] == "wikidata")
        url = "https://www.wikidata.org/wiki/Special:EntityData/Q1.json"
        live = dict(rank="normal", id=claim["guid"], mainsnak={"datavalue": {"value": "Example"}})
        for claims, expected in [([live], "matched"), ([live, live], "changed"),
                                 ([dict(live, rank="deprecated")], "changed"),
                                 ([dict(live, qualifiers={"P582": []})], "date_review")]:
            self.save(url, pack(dict(entities=dict(Q1=dict(id="Q1", lastrevid=92, claims={"P2002": claims})))))
            self.assertEqual(check_claim(self.cache, NOW, self.row, claim)[0], expected)

    def test_video_binding(self):
        channel = "UC" + "Z" * 22
        row = dict(self.row, platform="youtube", account_id=channel)
        head = '<title>Example University YouTube Channel Review &amp; Stats | uniRank.org</title>'
        info = '<meta name="description" content="Example University official YouTube channel">'
        element = '<td><div class="g-ytsubscribe" data-channelid="' + channel + '"></div></td>'
        meta = dict(url=SOURCE.replace("/x/", "/youtube/"), sha256="b" * 64, captured_at=T)
        for content, matched in [(info + element, True), (element, False), (info + element * 2, False),
                                 (info + element.lower(), False)]:
            entry = directory(html.fromstring(head + content), meta, row, row["name"])
            self.assertEqual(bool(entry), matched)
        with self.assertRaises(ValueError):
            validate(dict(self.assess()[1], platform="youtube", account_id=channel,
                          url="https://www.youtube.com/channel/" + channel))

    def test_new_school_check_after_video_handoff_expires(self):
        channel = "UC" + "Z" * 22
        url = "https://www.youtube.com/channel/" + channel
        record = dict(self.assess()[1], platform="youtube", account_id=channel, url=url,
                      source=SOURCE.replace("/x/", "/youtube/"),
                      title="Example University YouTube Channel Review & Stats | uniRank.org")
        record["current"] = dict(record, checked_at="2026-12-20T00:00:00Z",
                                 expires_at="2026-12-27T00:00:00Z", website=SITE,
                                 reviewer="video-254-website-v1", website_check="current_direct_link",
                                 current_sha256="d" * 64, platform_check="unavailable")
        record["directory"] = dict(title=record["title"], owner="Example University",
                                   checked_at=T, url=record["source"], sha256="d" * 64,
                                   official=True, channel_ids=[channel])
        with self.assertRaises(ValueError):
            validate(record)
        record["school_check"] = dict(url=SITE, profile=url, captured_at=T,
                                      sha256="f" * 64, status="200", location="navigation")
        self.assertEqual(validate(record), ("Q1", "youtube", url))
        record["current"]["platform_check"] = "removed"
        with self.assertRaises(ValueError):
            validate(record)

    def test_robots_backoff_budget_and_blocked_platforms(self):
        for url in ("https://youtube.com/watch", "https://www.youtube.com", "https://space.bilibili.com",
                    "https://x.com", "http://www.unirank.org", "https://user@example.edu"):
            with self.assertRaises(ValueError):
                origin(url)
        cache = Cache(self.root, 4)
        self.addCleanup(cache.close)
        with patch("backend.social.accounts.observations.request",
                   return_value=(200, None, b"User-agent: *\nDisallow: /us/\n")) as get:
            self.assertEqual(cache.fetch(SOURCE)[0], "disallowed")
            get.assert_called_once()
        with patch("backend.social.accounts.observations.request", return_value=(429, "90000", b"")):
            self.assertEqual(cache.fetch(SITE)[0], "robots_429")
            self.assertEqual(cache.fetch(SITE)[0], "backoff")
        self.assertEqual(retry_time("90000", 0), 90000)
        reopened = Cache(self.root, 4)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.fetch("https://another.edu")[0], "budget")
