"""Assemble a redacted internal archive after the v1 validator succeeds."""

import csv
import hashlib
import io
import json
import re
import subprocess
import sys
import zipfile
from collections import defaultdict

from build import table
from collect import Path, put

FILES = [
    "social-public.json",
    "social-preview.json",
    "summary.json",
    "accounts.csv",
    "claims.csv",
    "schools.csv",
    "official.csv",
    "excluded.csv",
    "conflicts.csv",
    "clues.csv",
    "pages.csv",
    "social_accounts.jsonl",
    "review.csv",
    "report.md",
]


def handoff(source, dest):
    subprocess.run(
        ["node", str(Path(__file__).with_name("check.mjs")), str(source)], check=True
    )

    def rows(name):
        with (source / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    preview = json.loads((source / "social-preview.json").read_bytes())["by_qid"]
    schools = {r["qid"]: r for r in rows("schools")}
    official = defaultdict(list)
    for r in rows("official"):
        official[r["qid"], r["canonical_url"]].append(r)
    decisions = []
    for r in rows("accounts"):
        q, u = r["qid"], r["canonical_url"]
        pages = official[q, u]
        if not pages:
            continue
        school = schools[q]
        is_preview = any(x["canonical_url"] == u for x in preview.get(q, []))
        decisions.append(
            [
                school["order"],
                q,
                school["school"],
                r["platform"],
                u,
                r["sources"],
                int(is_preview),
                r["scope"],
                r["status"],
                r["reasons"],
                "|".join(dict.fromkeys(p["page"] for p in pages)),
                "|".join(dict.fromkeys(p["href"] for p in pages)),
                "|".join(dict.fromkeys(p["captured_at"] for p in pages)),
                "",
                "",
                "",
            ]
        )
    put(
        source / "review.csv",
        table(
            "order qid school platform canonical_url sources preview scope status reasons school_pages href captured_at reviewer1 reviewer2 decision",
            decisions,
        ),
    )
    files = {n: (source / n).read_bytes() for n in FILES}
    blocked = rb'(?i)(?:[?&](?:token|key|signature|secret|password|auth|session)=|://[^/\s"]+:[^/\s"]+@|-----BEGIN .*PRIVATE KEY|Bearer [a-z0-9]|192\.168\.|[a-z]:[\\/]Users[\\/]|/home/[^/]+/)'
    for name, data in files.items():
        if re.search(blocked, data):
            raise ValueError("Check redaction " + name)
    files["SHA256SUMS.txt"] = "".join(
        f"{hashlib.sha256(v).hexdigest()}  {k}\n" for k, v in files.items()
    ).encode()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in files.items():
            out.writestr(name, data)
    with zipfile.ZipFile(archive) as test:
        assert test.testzip() is None
    for name, data in files.items():
        put(dest / name, data)
    put(dest / "internal-review.zip", archive.getvalue())
    print(len(decisions), "review rows")


if __name__ == "__main__":
    handoff(Path(sys.argv[1]), Path(sys.argv[2]))
