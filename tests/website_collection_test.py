"""Offline regressions. All generated records are isolated fixtures."""

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "backend/pipelines/website_collection")
)
from accounts import identity, legacy_values, parse, validity
from build import match_school, merge, project
from extract import links


class Cases(unittest.TestCase):
    def setUp(self):
        self.q = "Q999999"
        self.u = "https://x.com/fixture"
        self.a = dict(
            platform="x",
            handle="fixture",
            canonical_url=self.u,
            verification_status="candidate",
            scope="institution",
            evidence=[
                dict(
                    source_kind="official-html",
                    url="https://example.org",
                    observed_value=self.u,
                    locator="footer",
                    captured_at="2025-01-01T00:00:00Z",
                )
            ],
        )

    def test_identity(self):
        self.assertEqual(parse("https://twitter.com/FIXTURE/?lang=en"), self.u)
        self.assertEqual(
            parse("https://www.youtube.com/@Test_Name"),
            "https://www.youtube.com/@test_name",
        )
        self.assertIsNone(identity("weibo", "Example"))
        self.assertIsNone(identity("weibo", 123))
        self.assertEqual(
            identity("bilibili", "12345678901234567"),
            "https://space.bilibili.com/12345678901234567",
        )

    def test_traps(self):
        for u in (
            "http://x.com/fixture",
            "https://twitter.com/intent/tweet",
            "https://x.com/foo/status/12",
            "https://x.com@evil.test/foo",
            "https://x.com/intent",
            "https://x.com/foo,bar",
            "https://www.instagram.com/reels",
            "https://instagram.com/p/123",
            "https://facebook.com/login.php",
            "https://www.facebook.com/share",
            "https://www.youtube.com/watch?v=123",
            "https://youtube.com/@foo?list=abc",
            "https://space.bilibili.com/123/video",
            "https://weibo.com/p/123/home",
            "https://x.com.evil.test/foo",
            "https://x.com/abc%2Fdef",
            "https://x.com/abc?url=test",
        ):
            self.assertIsNone(parse(u), u)

    def test_dates(self):
        today = date(2026, 12, 26)
        a = dict(rank="preferred", mainsnak=dict(snaktype="value"))
        self.assertEqual(validity(a, today), "active")
        self.assertEqual(validity(dict(a, rank="deprecated"), today), "deprecated")
        for prop, year, state in [
            ("P580", 2027, "future"),
            ("P582", 2025, "expired"),
            ("P580", 2026, "uncertain"),
            ("P582", 2026, "uncertain"),
        ]:
            snak = dict(
                datavalue=dict(
                    value=dict(
                        time=f"+{year}-00-00T00:00:00Z",
                        precision=9,
                        calendarmodel="http://www.wikidata.org/entity/Q1985727",
                    )
                )
            )
            self.assertEqual(validity(dict(a, qualifiers={prop: [snak]}), today), state)
        self.assertEqual(
            validity(dict(a, qualifiers={"P582": [{}]}), today), "uncertain"
        )

    def test_legacy(self):
        row = dict(
            social_media={"x": ["Fixture", "separate"]},
            social_medias={"x": ["fixture"]},
            youtube_official="UC" + "z" * 22,
            course_youtube=["UC" + "x" * 22],
        )
        result = list(legacy_values(row))
        self.assertEqual(len(result), 4)
        self.assertEqual(result[0][2], result[2][2])
        self.assertEqual(
            result[-1][-1], "https://www.youtube.com/channel/UC" + "z" * 22
        )
        self.assertEqual(list(legacy_values(dict(course_youtube=[self.u]))), [])

    def test_missing_replay_withdrawal(self):
        v = dict(
            self.a, verification_status="verified", verified_at="2025-01-02T00:00:00Z"
        )
        self.assertEqual(merge([], [v], []), [v])
        self.assertEqual(merge([self.a, self.a], [v], []), [v])
        self.assertEqual(len(project(self.q, [v])), 1)
        revoked = merge([], [v], [self.u])
        self.assertEqual(merge([self.a], revoked, []), revoked)
        self.assertFalse(project(self.q, revoked))
        self.assertFalse(project(self.q, revoked, True))
        self.assertNotIn("verified_at", revoked[0])

    def test_empty_and_approval(self):
        self.assertEqual(project(self.q, []), [])
        self.assertEqual(project(self.q, [self.a]), [])
        self.assertEqual(
            project(self.q, [self.a], True),
            [{"platform": "x", "canonical_url": self.u}],
        )
        for field, value in [
            ("scope", "department"),
            ("scope", "campus"),
            ("scope", "affiliate"),
            ("verification_status", "conflict"),
            ("evidence", []),
        ]:
            self.assertFalse(project(self.q, [dict(self.a, **{field: value})], True))
        fake = dict(
            self.a, verification_status="verified", verified_at="2024-12-31T00:00:00Z"
        )
        self.assertFalse(project(self.q, [fake]))
        self.assertFalse(
            project(
                self.q,
                [dict(fake, verified_at="2025-02-01T00:00:00Z", scope="affiliate")],
            )
        )

    def test_duplicate_ownership(self):
        for shared, multi in [(True, False), (False, True)]:
            status, scope = match_school(
                self.q, self.u, {"site", "wd"}, True, False, True, shared, multi, False
            )
            self.assertNotEqual(scope, "institution")
            if shared:
                self.assertEqual(status, "conflict")

    def test_extract(self):
        source = b"""<footer><a href="https://x.com/fixture?ref=123">Example</a>
        <a href="https://instagram.com/example">Hospital</a></footer>
        <script type="application/ld+json">{"@type":"CollegeOrUniversity","sameAs":["https://twitter.com/fixture"]}</script>"""
        results, _ = links(source, "https://example.org")
        self.assertEqual(results[0]["url"], results[2]["url"])
        self.assertTrue(results[1]["other"])
        self.assertNotIn("ref=", results[0]["raw"])
