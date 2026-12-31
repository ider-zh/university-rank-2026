import gzip
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.ranking.rosters.build import pack
from backend.ranking.rosters.roster_client import digest
from backend.social.accounts.__main__ import decisions, run, sample
from backend.social.accounts.review import Account, adjudicate, identity, projection, stamp
from backend.social.accounts.sources import roster
from backend.social.accounts.verify import direct, verify_page
from backend.social_media.project import reviewed

NOW = stamp("2026-12-29T11:52:00Z")
AT = "2026-12-28T11:52:00Z"


def example(qid="Q1", handle="example", kinds=("official", "wikidata")):
    account = Account(qid, "x", "https://x.com/" + handle, "Example University")
    for kind in kinds:
        account.add(kind, dict(captured_at=AT, prominent="1"))
    return account


def review(accounts, *events, batch="v1"):
    return adjudicate({a.key: a for a in accounts}, NOW, batch, events)


def decision(a, reviewer="alice", action="approve", **options):
    row = review([a])[0]
    data = dict(qid=a.qid, platform=a.platform, url=a.url, at=AT, checked_at=AT,
                action=action, reviewer=reviewer, reason="School and profile match",
                review_digest=row["review_digest"], is_primary=True, platform_url=a.url,
                expires_at="2027-01-01T00:00:00Z", resolved=row["reasons"], scope="institution")
    return {**data, **options}


class SocialAccounts(unittest.TestCase):
    def test_page_snapshot_and_locator(self):
        url = "https://x.com/example"
        self.assertFalse(direct(url + "?redirect=a", "x", url))
        self.assertFalse(direct("https://x.com/share", "x", url))
        html = (b'<a href="https://twitter.com/Example?lang=en">X</a>'
                b'<script type="application/ld+json">'
                b'{"@graph":[{"@type":"CollegeOrUniversity","sameAs":["https://x.com/example"]}]}'
                b'</script>')
        links = [dict(platform="x", canonical_url=url, qid="Q1", locator=loc)
                 for loc in ["(//a[@href])[1]", "JSON-LD[1].sameAs"]]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "page.gz"
            path.write_bytes(gzip.compress(html))
            self.assertEqual(verify_page((path, digest(html), links)), 2)
            with self.assertRaises(ValueError):
                verify_page((path, digest(b"changed"), links))
            links[0]["canonical_url"] = "https://x.com/other"
            with self.assertRaises(ValueError):
                verify_page((path, digest(html), links))

    def test_monitoring_replay_and_unavailable_outbox(self):
        import argparse
        args = argparse.Namespace(batch="batch", as_of=AT)
        result = dict(files={"accounts.jsonl": "snapshot"}, accounts_pending=3)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, STATUS_ENABLED="1",
                STATUS_OUTBOX=tmp), patch("backend.social.accounts.__main__.build", return_value=result):
            for _ in range(2):
                self.assertEqual(run(args), result)
            events = [json.loads(p.read_bytes()) for p in (Path(tmp) / "pending").glob("*.json")]
            self.assertEqual(sum(e["kind"] == "output" for e in events), 1)
            self.assertEqual(sum(e["kind"] == "task" for e in events), 1)
            self.assertTrue(any(e["kind"] == "heartbeat" for e in events))
            self.assertNotIn("snapshot", json.dumps(events))
            path = Path(tmp) / "blocked"
            path.write_text("unavailable")
            os.environ["STATUS_OUTBOX"] = str(path)
            self.assertEqual(run(args), result)

    def test_profiles(self):
        for platform, url, expected in [
            ("youtube", "https://youtube.com/channel/UC" + "A_" * 11, "UC" + "A_" * 11),
            ("youtube", "https://youtube.com/@School", "@school"),
            ("x", "https://twitter.com/Uni_1/", "uni_1"),
            ("bilibili", "https://space.bilibili.com/123", "123"),
            ("weibo", "https://weibo.com/u/321", "321"),
            ("facebook", "https://www.facebook.com/School", "school"),
            ("instagram", "https://instagram.com/STU.1/", "stu.1"),
        ]:
            value, url = identity(platform, url)
            self.assertEqual(value, expected)
            self.assertEqual(identity(platform, url), (value, url))

    def test_non_profiles(self):
        for p, urls in {
            "x": ["x.com/intent", "x.com/share", "x.com/a?url=x", "x.com/a/status/1",
                  "x.com.evil/a", "x.com:443/a", "x.com/%61", "x.com@evil/a", "x.com/a#b"],
            "bilibili": ["space.bilibili.com/0", "bilibili.com/video/BV1"],
            "weibo": ["weibo.com/p/123", "weibo.com/alias"],
            "youtube": ["youtube.com/watch?v=1", "youtube.com/user/abc", "youtube.com/channel/UC0"],
            "instagram": ["instagram.com/a..b", "instagram.com/reels"],
            "facebook": ["facebook.com/sharer.php", "facebook.com/login", "facebook.com/pages/1"],
        }.items():
            for url in urls:
                with self.subTest(url=url), self.assertRaises(ValueError):
                    identity(p, "https://" + url)

    def test_no_automatic_verification(self):
        for kinds in (("official", "wikidata"), ("legacy",)):
            a = example(kinds=kinds)
            self.assertEqual(list(projection(review([a]))), [])
            if "official" not in kinds:
                d = decision(a)
                self.assertEqual(list(projection(review([a], d, dict(d, reviewer="bob")))), [])
        fallback = example(kinds=("legacy", "wikidata"))
        row, = review([fallback])
        self.assertEqual(list(projection([row])), [
            dict(qid="Q1", platform="x", account_id="example",
                 name="Example University", url=fallback.url)])

    def test_bound_approval_and_projection(self):
        a = example()
        d = decision(a)
        self.assertEqual(list(projection(review([a], d))),
                         [dict(qid="Q1", platform="x", account_id="example",
                               name="Example University", url=a.url)])
        self.assertFalse(list(projection(review([a], d, batch="v2"))))
        self.assertFalse(list(projection(review([a], dict(d, is_primary=False)))))
        self.assertFalse(list(projection(review([a], dict(d, expires_at=AT)))))
        a.add("legacy", dict(captured_at=AT))
        self.assertFalse(list(projection(review([a], d))))

    def test_invalid_approval(self):
        a = example()
        for changes in (dict(scope="department"), dict(checked_at="2025-01-01T00:00:00Z"),
                        dict(platform_url="https://x.com/other"), dict(is_primary=1),
                        dict(at="2027-01-01T00:00:00Z"), dict(reason="")):
            with self.assertRaises(ValueError):
                review([a], decision(a, **changes))

    def test_withdraw_and_restore(self):
        a = example()
        approve, withdraw, reopen = [decision(a, action=x) for x in ("approve", "withdraw", "reopen")]
        self.assertEqual(review([a], approve, withdraw)[0]["status"], "inactive")
        with self.assertRaises(ValueError):
            review([a], approve, withdraw, approve)
        self.assertEqual(review([a], approve, withdraw, reopen)[0]["status"], "candidate")
        self.assertEqual(review([a], approve, withdraw, reopen, approve)[0]["status"], "verified")

    def test_two_distinct_reviews(self):
        a = example(kinds=("official",))
        d = decision(a)
        self.assertEqual(review([a], d, d)[0]["status"], "candidate")
        self.assertEqual(review([a], d, dict(d, reviewer="bob"))[0]["status"], "verified")
        self.assertEqual(review([a], d, dict(d, reviewer="bob", is_primary=False))[0]["status"], "conflict")

    def test_multiple_and_cross_school(self):
        for other in (example("Q2"), example(handle="another")):
            a = example()
            group = [a, other]
            self.assertEqual([r["status"] for r in review(group)], ["conflict", "conflict"])
            approvals = [decision(x, actor) for x in group for actor in ("alice", "bob")]
            self.assertFalse(list(projection(review(group, *approvals))))
            self.assertEqual(len(list(projection(review(group, *approvals, decision(other, action="reject"))))), 1)

    def test_disputed_and_inactive(self):
        for kind in ("inactive", "uncertain"):
            a = example(kinds=("official", kind))
            if kind == "uncertain":
                a.flags.add("uncertain_claim")
            self.assertFalse(list(projection(review([a], decision(a), decision(a, "bob")))))
        self.assertEqual(review([example(kinds=("inactive",))])[0]["status"], "inactive")
        for value in ("alumni_school", "hospital1", "student_a", "faculty_a"):
            self.assertEqual(review([example(handle=value)])[0]["status"], "conflict")

    def test_unresolved_handle(self):
        a = Account("Q1", "youtube", "https://www.youtube.com/@university", "Example")
        a.add("official", dict(captured_at=AT))
        rows = review([a])
        self.assertFalse(sample(rows))
        self.assertFalse(list(projection(rows)))

    def test_wikidata_fallback_selects_main_channel_over_legacy_conflict(self):
        wd_id = "UC-EnprmCZ3OXyAoG7vjVNCA"
        legacy_id = "UCklcXGbIGt_LSXMQaL3PzAg"
        wd = Account("Q41506", "youtube", "https://www.youtube.com/channel/" + wd_id, "Stanford University")
        wd.add("wikidata", dict(captured_at=AT, state="active", rank="normal", pid="P2397"))
        wd.flags.add("source_disagreement")
        legacy = Account("Q41506", "youtube", "https://www.youtube.com/channel/" + legacy_id, "Stanford University")
        legacy.add("legacy", dict(captured_at=AT))
        legacy.flags.add("source_disagreement")
        rows = review([wd, legacy])
        by_id = {r["account_id"]: r for r in rows}
        main, sub = by_id[wd_id], by_id[legacy_id]
        self.assertEqual((main["status"], main["is_primary"], main["verification_method"]),
                         ("verified", True, "policy"))
        self.assertEqual((sub["status"], sub["is_primary"]), ("candidate", False))
        self.assertTrue(reviewed(main, NOW))
        self.assertEqual(list(projection(rows)),
                         [dict(qid="Q41506", platform="youtube", account_id=wd_id,
                               name="Stanford University", url=main["url"])])
        # Multiple wikidata candidates pick one deterministic winner without conflict veto.
        second = Account("Q41506", "youtube", "https://www.youtube.com/channel/UC" + "B" * 22,
                         "Stanford University")
        second.add("wikidata", dict(captured_at=AT, state="active", rank="preferred", pid="P2397"))
        rows2 = review([wd, second])
        verified2 = [r for r in rows2 if r["status"] == "verified"]
        self.assertEqual(len(verified2), 1)
        self.assertTrue(verified2[0]["is_primary"])
        self.assertEqual(verified2[0]["account_id"], second.url.rsplit("/", 1)[-1])

    def test_wikidata_fallback_respects_official_path_and_blocks(self):
        # Official-link rows keep the normal review path (no policy auto-verification).
        official = example(kinds=("official", "wikidata"))
        official_row, = review([official])
        self.assertEqual(official_row["status"], "candidate")
        self.assertTrue(reviewed(
            review([official], decision(official))[0], NOW))
        # Hard identity/scope flags, @handle, inactive and explicit reject are never auto-verified.
        from backend.social.accounts.review import FALLBACK_BLOCK
        for idx, flag in enumerate(sorted(FALLBACK_BLOCK)):
            handle_name = f"cleanacct{idx}"
            a = Account("Q1", "x", "https://x.com/" + handle_name, "Example University")
            a.add("wikidata", dict(captured_at=AT, state="active", rank="normal", pid="P2002"))
            a.flags.add(flag)
            rows = adjudicate({a.key: a}, NOW, "v1", [])
            self.assertFalse(list(projection(rows)), flag)
            self.assertFalse(reviewed(rows[0], NOW), flag)
        handle = Account("Q1", "youtube", "https://www.youtube.com/@stanford", "Example")
        handle.add("wikidata", dict(captured_at=AT, pid="P2397"))
        self.assertFalse(list(projection(review([handle]))))
        ina = example(kinds=("wikidata", "inactive"))
        self.assertFalse(list(projection(review([ina]))))
        rej = example(kinds=("wikidata", "legacy"))
        reject_ev = dict(qid=rej.qid, platform=rej.platform, url=rej.url, reviewer="alice", at=AT,
                         action="reject")
        self.assertEqual(review([rej], reject_ev)[0]["status"], "rejected")

    def test_wikidata_fallback_keeps_existing_verified_primary_and_reviewed_guards(self):
        wd = Account("Q41506", "youtube",
                     "https://www.youtube.com/channel/UC-EnprmCZ3OXyAoG7vjVNCA", "Stanford University")
        wd.add("wikidata", dict(captured_at=AT, state="active", rank="normal", pid="P2397"))
        clean_row, = review([wd])
        self.assertTrue(reviewed(clean_row, NOW))
        self.assertFalse(reviewed(dict(clean_row, verification_policy="wrong"), NOW))
        self.assertFalse(reviewed(dict(clean_row, verification_actor="someone-else"), NOW))
        self.assertFalse(reviewed(dict(clean_row, review_refs=[]), NOW))
        self.assertFalse(reviewed(dict(clean_row, reasons=["outside_owner"]), NOW))

        official = example(kinds=("official", "wikidata"))
        other = example(handle="otherwd", kinds=("wikidata",))
        base_rows = review([official, other])
        official_row = next(r for r in base_rows if r["url"] == official.url)
        decisions = [dict(qid=official.qid, platform=official.platform, url=official.url, action="approve",
                          reviewer=actor, at=AT, checked_at=AT, platform_url=official.url,
                          resolved=official_row["reasons"], reason="School and profile match",
                          review_digest=official_row["review_digest"], is_primary=True,
                          expires_at="2027-01-01T00:00:00Z", scope="institution")
                     for actor in ("alice", "bob")]
        rows = review([official, other], *decisions)
        winner = next(r for r in rows if r["url"] == official.url)
        self.assertEqual(winner["status"], "verified")
        sibling = next(r for r in rows if r["url"] == other.url)
        self.assertNotEqual(sibling.get("verification_method"), "policy")

    def test_ledger_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger"
            path.write_bytes(pack(decision(example())))
            pin = digest(path.read_bytes())
            self.assertEqual(decisions(path, pin), [decision(example())])
            path.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                decisions(path, pin)

    def test_subject_only_and_tamper(self):
        release = "catalog-20261229T000000Z"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = []
            for name, doc in [
                ("manifest.json", dict(universityCount=1, subjects=[dict(id="subject-1", count=2)])),
                ("ranking.json", dict(universities=[dict(id="Q1", siteRank=1, names={"en": "Test"})])),
                ("subjects/subject-1.json", dict(rows=[dict(id="Q1", rank=1), dict(id="Q2", rank=1)]))
            ]:
                path = root / release / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(pack(dict(doc, release=release)))
                files.append(dict(name=f"public/data/{release}/{name}", sha256=digest(path.read_bytes())))
            batch = pack(dict(files=files, domain="site", contract="unirank-site-v1", version="v", created=AT))
            (root / "batch.json").write_bytes(batch)
            schools, _, summary = roster(root, digest(batch))
            self.assertEqual([s["qid"] for s in schools], ["Q1", "Q2"])
            self.assertEqual(summary["only_subject"], 1)
            path.write_text(json.dumps({}))
            with self.assertRaises(ValueError):
                roster(root, digest(batch))
