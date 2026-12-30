import argparse
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.ranking.rosters.build import pack
from backend.ranking.rosters.roster_client import decode, digest
from backend.social.accounts.__main__ import build
from backend.social.accounts.agent import ACTOR, POLICY, validate
from backend.social.accounts.review import Account, adjudicate, stamp

AT = "2026-12-28T00:00:00Z"
END = "2027-01-02T00:00:00Z"


class AgentReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.args = argparse.Namespace(site=root, archive=root, batch="v1", reviews=None, renew_cache=None,
                                       agent_reviews=None, output=root, private=root / "private", as_of=AT)
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.accounts = {}
        self.record = self.account("Q1", "test")
        self.enterContext(patch("backend.social.accounts.__main__.roster",
                                return_value=([{"qid": "Q1"}], {}, {})))
        self.enterContext(patch("backend.social.accounts.__main__.import_evidence",
                                return_value=(self.accounts, {}, {})))

    def account(self, qid, value):
        a = Account(qid, "x", "https://x.com/" + value, "Test University")
        a.add("official", dict(captured_at=AT, prominent="1", domain_ok="1", scope_risk="0"))
        a.add("wikidata", dict(captured_at=AT, state="active", rank="normal"))
        self.accounts[a.key] = a
        row, = adjudicate({a.key: a}, stamp(AT), "v1", [])
        direct, claim = a.evidence
        return dict(qid=qid, platform="x", account_id=value, name=a.name, url=a.url,
                    actor=ACTOR, policy=POLICY, at=AT, expires_at=END, observed_at=AT,
                    action="approve", is_primary=True, scope="institution", reason="Matched",
                    title=a.name, source="https://www.unirank.org/us/uni/test/x/",
                    review_digest=row["review_digest"], official_ref=direct, claim_ref=claim,
                    directory=dict(url="https://www.unirank.org/us/uni/test/x/", title=a.name,
                                   hrefs=[a.url], checked_at=AT, sha256="a" * 64))

    def pin(self, *records, human=False):
        path = self.args.output / ("human" if human else "machine")
        path.write_bytes(b"".join(pack(r) + b"\n" for r in records))
        if human:
            self.args.reviews = path
            os.environ["UNIRANK_SOCIAL_REVIEW_SHA256"] = digest(path.read_bytes())
        else:
            self.args.agent_reviews = path
            os.environ["UNIRANK_SOCIAL_AGENT_SHA256"] = digest(path.read_bytes())

    def test_default_and_unauthorized_switch(self):
        os.environ["UNIRANK_SOCIAL_AUTO_APPROVE"] = "1"
        os.environ["UNIRANK_SOCIAL_AGENT_SHA256"] = "1" * 64
        self.assertEqual(build(self.args)["public"], 0)
        self.pin(self.record)
        del os.environ["UNIRANK_SOCIAL_AGENT_SHA256"]
        with self.assertRaises(ValueError):
            build(self.args)
        self.pin(self.record)
        self.args.agent_reviews.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            build(self.args)

    def test_reject_untrusted_or_duplicate_evidence(self):
        for changes in (dict(source="https://www.unirank.org.evil/us/uni/test/x/"),
                        dict(source="https://www.unirank.org@evil.invalid/us/uni/test/x/"),
                        dict(source="https://www.unirank.org/us/uni/test/instagram/"),
                        dict(scope="department"), dict(policy="v0"), dict(actor="person"),
                        dict(claim_ref=self.record["official_ref"]), dict(is_primary=1),
                        dict(expires_at="2027-12-29T00:00:00Z"),
                        dict(observed_at="2025-12-11T01:02:03Z"),
                        dict(directory=dict(self.record["directory"], hrefs=["https://x.com/other"]))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.pin(dict(self.record, **changes))
                build(self.args)
        self.pin(self.record, self.record)
        with self.assertRaises(ValueError):
            build(self.args)

    def test_explicit_batch_and_redaction(self):
        second = self.account("Q2", "other")
        self.account("Q3", "third")
        self.pin(self.record, second)
        self.assertEqual(build(self.args)["agent_verified"], 2)
        self.assertEqual(build(self.args)["public"], 2)
        public = (self.args.output / "public.jsonl").read_bytes()
        for line in public.splitlines():
            self.assertEqual(set(decode(line)), {"qid", "platform", "account_id", "name", "url"})
        self.assertNotIn(b"third", public)
        self.assertNotIn(b"agent", public)

    def test_video_needs_independent_channel_and_current_designation(self):
        channel = "UC" + "a" * 22
        url = "https://www.youtube.com/channel/" + channel
        base = dict(qid="Q1", platform="youtube", account_id=channel, review_digest="b" * 64)
        current = dict(base, reviewer="video-254-website-v1", website_check="current_direct_link",
                       current_sha256="c" * 64, checked_at=AT, expires_at=END, url=url,
                       platform_check="unavailable", school_directory="https://example.edu/social",
                       name=self.record["name"])
        designation = dict(base, reviewer="video-254-directory-v1", scope="institution", active=None,
                           verification="university_designation", observed_at=AT, expires_at=END,
                           sha256="d" * 64, corroborating_sha256="e" * 64,
                           corroborating_url=current["school_directory"])
        record = dict(self.record, **base, source="https://kurve.gg/youtube/" + channel,
                      current=current, url=url, designation=designation)
        self.assertEqual(validate(record), ("Q1", "youtube", url))
        for changes in (dict(source=record["source"] + "x"),
                        dict(current=dict(current, website_check="http_302")),
                        dict(current=dict(current, review_digest="c" * 64)),
                        dict(designation=dict(designation, active=False)),
                        dict(designation=dict(designation, scope="faculty"))):
            with self.assertRaises(ValueError):
                validate(dict(record, **changes))

    def test_decision_precedence_and_expiry(self):
        self.pin(self.record)
        for action in ("reject", "withdraw", "reopen", "approve"):
            event = dict(self.record, reviewer="alice", action=action, resolved=[],
                         checked_at=AT, platform_url=self.record["url"], expires_at=AT)
            self.pin(event, human=True)
            self.assertEqual(build(self.args)["public"], 0)
        self.args.reviews = None
        del os.environ["UNIRANK_SOCIAL_REVIEW_SHA256"]
        self.pin(dict(self.record, expires_at="2026-12-29T00:00:00Z"))
        self.args.as_of = "2026-12-29T00:00:00Z"
        self.assertEqual(build(self.args)["public"], 0)

    def test_changed_evidence_batch_or_conflict(self):
        self.pin(self.record)
        self.args.batch = "v2"
        self.assertEqual(build(self.args)["public"], 0)
        self.args.batch = "v1"
        a = next(iter(self.accounts.values()))
        a.add("legacy", dict(captured_at=AT))
        self.assertEqual(build(self.args)["public"], 0)
        self.account("Q2", "test")
        self.assertEqual(build(self.args)["conflicts"], 2)
        self.assertEqual(build(self.args)["public"], 0)
