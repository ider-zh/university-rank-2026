"""Reconcile only the catalog currently served on the production origin."""
import argparse
import os
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.request import Request, urlopen

if __package__:
    from .publish_roster import assemble, encode, install, read, screen, validate
else:
    from publish_roster import assemble, encode, install, read, screen, validate

ORIGIN = "https://www.unirank.net"
CACHE = Path.home() / ".local/state/unirank-news-roster"


def fetch(path):
    url = ORIGIN + path
    req = Request(url, headers={"User-Agent":"Mozilla/5.0 (UniversityRankNews/1.0)", "Cache-Control":"no-cache"})
    with urlopen(req, timeout=30) as response:
        if response.status != 200 or response.url != url:
            raise ValueError("Unexpected production response")
        body = response.read(16 * 1024 * 1024)
        if response.read(1):
            raise ValueError("Oversized production response")
        return body


def live_release():
    releases = set(re.findall(rb"/data/(catalog-[0-9]{8}T[0-9]{6}Z)/ranking\.json", fetch("/zh/")))
    if len(releases) != 1:
        raise ValueError("Expected one live ranking pointer")
    return releases.pop().decode("ascii")


def published(release):
    folder = "/data/" + release
    manifest = json.loads(fetch(folder + "/manifest.json"))
    path = folder + "/ranking.json"
    entry, = [row for row in manifest["files"] if row["path"] == path]
    raw = fetch(path)
    if len(raw) != entry["bytes"] or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise ValueError("Ranking does not match live inventory")
    ranking = json.loads(raw)
    if ranking["release"] != release or manifest["release"] != release:
        raise ValueError("Mixed live releases")
    return manifest, ranking


def receiver(payload=None):
    mode = "--current" if payload is None else "--receive"
    result = subprocess.run(["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oUpdateHostKeys=no",
        "-oConnectTimeout=10", os.environ["NEWS_RECEIVER_HOST"],
        "python3 -B -m backend.pipelines.news.discovery.publish_roster " + mode],
        input=b"" if payload is None else encode(payload), stdout=subprocess.PIPE, check=True, timeout=60)
    return json.loads(result.stdout)


def reconcile(apply=False, cache=CACHE):
    release = live_release()
    current = receiver() if apply else None
    if current and current["release"] == release:
        return "current", current
    if current and current["release"] > release:
        raise ValueError("Live version older than installed roster")
    manifest, ranking = published(release)
    pending = cache / "roster.json"
    roster = None
    if apply and pending.exists():
        try:
            candidate = read(pending)
            validate(candidate)
            roster = candidate
        except (ValueError, KeyError, TypeError, AttributeError):
            pass  # Rebuild a damaged local cache from the verified live version.
    if roster and roster["release"] == release:
        # A failed transfer retries the exact screened bytes, even if 229 is down.
        top = [r["id"] for r in ranking["universities"]]
        if (roster["sourceSnapshot"] != manifest["sourceSnapshot"]
                or roster["qualityPassedCount"] != manifest["selection"]["qualityPassedCount"]
                or roster["ruleVersion"] != manifest["selection"]["ruleVersion"]
                or roster["topCount"] != len(top) or manifest["universityCount"] != len(top)
                or [r["id"] for r in roster["universities"][:len(top)]] != top):
            raise ValueError("Pending transfer no longer matches live catalog")
    else:
        result = screen(manifest["sourceSnapshot"])
        audit = {**result["audit"], "release":release}
        roster = assemble(release, manifest, ranking, audit, result["news"])
        if apply:
            install(cache, roster)
    expected = {k:roster[k] for k in ("release","qualityPassedCount","qidDigest","sha256")}
    if live_release() != release:
        raise ValueError("Production catalog changed during screening")
    if apply and receiver(roster) != expected:
        raise ValueError("Receiver receipt mismatch")
    return ("confirmed" if apply else "checked"), expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Deliver the confirmed live roster to 227")
    args = parser.parse_args()
    print(*reconcile(apply=args.apply))
