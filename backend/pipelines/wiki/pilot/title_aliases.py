"""Generate a portable allowlist from verified sitelinks, never from a claim or quote."""
from collections import defaultdict
import json
import subprocess

from backend.pipelines.wiki.live_tags import load_snapshot


def convert(titles, transform):
    output = subprocess.run(["uconv", "-f", "utf-8", "-t", "utf-8", "-x", transform],
                            input="\n".join(titles).encode(), capture_output=True, check=True)
    return output.stdout.decode().splitlines()


def build():
    owners = defaultdict(set)
    for path in ("pilot/snapshot.json", "live/snapshot.json"):
        for qid, entity in load_snapshot(path)["entities"].items():
            title = entity.get("sitelinks", {}).get("zhwiki")
            if title:
                owners[title].add(qid)
    titles = sorted(owners)
    pairs = {}
    for forward, reverse in [("Hans-Hant", "Hant-Hans"), ("Hant-Hans", "Hans-Hant")]:
        variants = convert(titles, forward)
        back = convert(variants, reverse)
        for title, alias, original in zip(titles, variants, back, strict=True):
            owners[alias].update(owners[title])
            if alias != title and original == title:
                pairs[title] = alias
    return {t: a for t, a in pairs.items() if len(owners[t] | owners[a]) == 1}


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, sort_keys=True, indent=2))
