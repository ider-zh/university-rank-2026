"""Verify the immutable, already activated bundle without advancing its pointer."""
import os

from backend.pipelines.news.discovery.publish_roster import validate
from backend.ranking.rosters.roster_client import decode, membership, read_bundle, require, verified


def verify(bundle, expected):
    base, manifest, _ = bundle
    require(base.name == expected, "unexpected active roster")
    news = decode(verified(bundle, "inputs/published.json"))
    validate(news)
    union = decode(verified(bundle, "ranked_university_union.json"))
    ids = {row["qid"] for row in union["universities"]}
    scope = manifest["ranked_university_union"]
    require(len(ids) == len(union["universities"]) == scope["count"]
            and membership(ids) == scope["qidDigest"]
            and ids == {row["id"] for row in news["universities"]}, "news membership")


if __name__ == "__main__":
    verify(read_bundle(), os.environ["UNIRANK_ROSTER_SHA256"])
    print("verified")
