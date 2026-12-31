"""YouTube path alias resolution (@handle, user/, c/) and human review projection."""
import unittest

from backend.social.accounts import review
from backend.social.accounts.review import (
    Account, adjudicate, configure_youtube_aliases, configure_youtube_paths, identity,
)
from backend.social.accounts.verify import direct
from backend.social_media.project import reviewed

CHANNEL = "UCLv7Gzc3VTO6ggFlXY0sOyw"
OTHER = "UCaaaaaaaaaaaaaaaaaaaaaa"
CANONICAL = "https://www.youtube.com/channel/" + CHANNEL


class YoutubePathAliases(unittest.TestCase):
    def setUp(self):
        review._YOUTUBE_ALIASES.clear()
        review._YOUTUBE_PATH_ALIASES.clear()
        self.addCleanup(review._YOUTUBE_ALIASES.clear)
        self.addCleanup(review._YOUTUBE_PATH_ALIASES.clear)

    def test_handle_and_user_and_c_paths_canonicalize(self):
        configure_youtube_paths({
            "@Harvard": CHANNEL,
            "user/harvarduniv": CHANNEL,
            "c/harvard": CHANNEL,
        })
        for url in ("https://www.youtube.com/@harvard", "https://www.youtube.com/@Harvard/",
                    "https://www.youtube.com/user/harvarduniv",
                    "https://www.youtube.com/c/harvard"):
            self.assertEqual(identity("youtube", url), (CHANNEL, CANONICAL), url)
            self.assertTrue(direct(url, "youtube", CANONICAL), url)

    def test_unregistered_handle_and_vanity_keeps_existing_semantics(self):
        configure_youtube_paths({"@registered": CHANNEL})
        configure_youtube_aliases({"harvard": CHANNEL})
        self.assertEqual(identity("youtube", "https://www.youtube.com/@unregistered"),
                         ("@unregistered", "https://www.youtube.com/@unregistered"))
        self.assertEqual(identity("youtube", "https://www.youtube.com/harvard"), (CHANNEL, CANONICAL))
        with self.assertRaises(ValueError):
            identity("youtube", "https://www.youtube.com/c/unregistered")

    def test_validation_and_conflict(self):
        for bad in ({"/@ab": CHANNEL}, {"user/ab": CHANNEL}, {"user/share": CHANNEL},
                    {"user/x": "short"}, {"": CHANNEL}):
            with self.assertRaises(ValueError, msg=bad):
                configure_youtube_paths(bad)
        configure_youtube_paths({"user/exampleuniv": CHANNEL})
        configure_youtube_paths({"user/exampleuniv": CHANNEL})
        with self.assertRaises(ValueError):
            configure_youtube_paths({"user/exampleuniv": OTHER})

    def test_approved_account_passes_reviewed_gate(self):
        configure_youtube_paths({"user/exampleuniv": CHANNEL})
        url = "https://www.youtube.com/user/exampleuniv"
        self.assertEqual(identity("youtube", url), (CHANNEL, CANONICAL))
        account = Account("Q13371", "youtube", CANONICAL, "Example University")
        account.add("official", dict(captured_at="2026-12-31T02:00:00Z", prominent="1",
                                     page="https://example.edu/about", sha256="a" * 64,
                                     locator="(//a[@href])[12]", href=url, domain_ok="1",
                                     scope_risk="0", canonical_url=CANONICAL, platform="youtube", qid="Q13371"))
        account.add("wikidata", dict(captured_at="2026-12-31T01:00:00Z",
                                     permalink="https://www.wikidata.org/wiki/Q13371"))
        now = review.stamp("2026-12-31T04:00:00Z")
        row = adjudicate({account.key: account}, now, "b" * 64, [])[0]
        self.assertEqual((row["status"], row["required_reviews"], row["account_id"]),
                         ("candidate", 1, CHANNEL))
        self.assertEqual(row["reasons"], [])
        decision = dict(qid="Q13371", platform="youtube", url=CANONICAL, action="approve",
                        reviewer="owner-delegated-jack", at="2026-12-31T03:00:00Z",
                        checked_at="2026-12-31T03:00:00Z", platform_url=CANONICAL, resolved=[],
                        reason="Official page user link resolved via YouTube Data API forUsername",
                        scope="institution", is_primary=True, review_digest=row["review_digest"],
                        expires_at="2027-01-07T03:00:00Z")
        rows = adjudicate({account.key: account}, now, "b" * 64, [decision])
        self.assertEqual(rows[0]["status"], "verified")
        self.assertTrue(rows[0]["is_primary"])
        self.assertTrue(reviewed(rows[0], now))


if __name__ == "__main__":
    unittest.main()
