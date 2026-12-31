"""YouTube vanity alias resolution: pinned, API-verified, and snapshot-checked."""
import unittest

from backend.social.accounts import review
from backend.social.accounts.review import Account, adjudicate, configure_youtube_aliases, identity
from backend.social.accounts.verify import direct
from backend.social_media.project import reviewed

VANITY = "https://www.youtube.com/harvard"
CANONICAL = "https://www.youtube.com/channel/UCLv7Gzc3VTO6ggFlXY0sOyw"
CHANNEL = "UCLv7Gzc3VTO6ggFlXY0sOyw"


class YoutubeVanityAliases(unittest.TestCase):
    def setUp(self):
        review._YOUTUBE_ALIASES.clear()
        self.addCleanup(review._YOUTUBE_ALIASES.clear)
        configure_youtube_aliases({"harvard": CHANNEL})

    def test_registered_vanity_canonicalizes(self):
        self.assertEqual(identity("youtube", VANITY), (CHANNEL, CANONICAL))
        self.assertEqual(identity("youtube", VANITY + "/"), (CHANNEL, CANONICAL))
        self.assertTrue(direct(VANITY, "youtube", CANONICAL))
        self.assertFalse(direct("https://www.youtube.com/harvard?redirect=x", "youtube", CANONICAL))

    def test_unregistered_or_reserved_or_wrong_host_rejected(self):
        for url in ("https://www.youtube.com/unregisteredvanity",
                    "https://youtube.com.evil.invalid/harvard", "https://www.youtube.com/feed/harvard"):
            with self.assertRaises(ValueError, msg=url):
                identity("youtube", url)
        with self.assertRaises(ValueError):
            identity("x", VANITY)
        # Handle URLs keep handle semantics and are never silently mapped by vanity aliases.
        self.assertEqual(identity("youtube", "https://www.youtube.com/@harvard"),
                         ("@harvard", "https://www.youtube.com/@harvard"))

    def test_configure_validation_and_conflict(self):
        for bad in ({"channel": CHANNEL}, {"harvard2": "short"}, {"watch": CHANNEL}, {"@handle": CHANNEL}):
            with self.assertRaises(ValueError, msg=bad):
                configure_youtube_aliases(bad)
        with self.assertRaises(ValueError):
            configure_youtube_aliases({"harvard": "UCaaaaaaaaaaaaaaaaaaaaaa"})
        # Re-registering the identical mapping is idempotent.
        configure_youtube_aliases({"harvard": CHANNEL})

    def test_human_review_approves_and_projects(self):
        account = Account("Q13371", "youtube", CANONICAL, "Harvard University")
        account.add("official", dict(captured_at="2026-12-21T15:08:26Z", prominent="1", page="https://www.harvard.edu/about",
                                     sha256="a" * 64, locator="(//a[@href])[182]"))
        account.add("wikidata", dict(captured_at="2026-12-26T15:42:17Z", permalink="https://www.wikidata.org/wiki/Q13371"))
        version = "b" * 64
        row = adjudicate({account.key: account}, review.stamp("2026-12-31T02:00:00Z"), version, [])[0]
        self.assertEqual(row["status"], "candidate")
        self.assertEqual(row["reasons"], [])
        self.assertEqual(row["required_reviews"], 1)
        self.assertIn("official", row["sources"])
        decision = dict(qid="Q13371", platform="youtube", url=CANONICAL, action="approve",
                        reviewer="owner-delegated-jack", at="2026-12-31T01:00:00Z",
                        checked_at="2026-12-31T00:30:00Z", platform_url=CANONICAL, resolved=[],
                        reason="Official school page vanity link resolved via YouTube Data API forUsername",
                        scope="institution", is_primary=True, review_digest=row["review_digest"],
                        expires_at="2027-01-06T01:00:00Z")
        approved = adjudicate({account.key: account}, review.stamp("2026-12-31T02:00:00Z"), version, [decision])[0]
        self.assertEqual(approved["status"], "verified")
        self.assertTrue(approved["is_primary"])
        self.assertEqual(approved["scope"], "institution")
        self.assertTrue(reviewed(approved, review.stamp("2026-12-31T02:00:00Z")))


if __name__ == "__main__":
    unittest.main()
