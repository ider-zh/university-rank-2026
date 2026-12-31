"""Offline runner with separate human and Agent review ledgers."""
import argparse
import os
import time
from collections import Counter
from itertools import chain
from pathlib import Path
from threading import Event, Thread

from backend.pipelines.outbox import enqueue
from backend.ranking.rosters.build import pack
from backend.ranking.rosters.roster_client import decode, digest, require
from backend.status.metrics import event

from .agent import apply_reviews
from .review import (RULES, VIDEO, adjudicate, configure_youtube_aliases,
                     configure_youtube_paths, projection, stamp)
from .sources import import_evidence, roster


def decisions(path, pin):
    if path is None and not pin:
        return []
    require(path and pin, "missing review file or independent digest")
    content = path.read_bytes()
    require(digest(content) == pin, "review digest mismatch")
    return [decode(line) for line in content.splitlines()]


def write(path, rows):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("wb") as out:
        for row in rows:
            out.write(pack(row) + b"\n")
    tmp.replace(path)
    return digest(path.read_bytes())


def sample(rows):
    selected = {}
    for row in sorted(rows, key=lambda r: (r["status"] != "verified", r["required_reviews"],
                                          "official" not in r["sources"], "wikidata" not in r["sources"])):
        if (row["platform"] in VIDEO and row["status"] in ("candidate", "verified")
                and not row["account_id"].startswith("@")
                and (row["status"] == "candidate" or row["is_primary"])):
            selected.setdefault(row["qid"], row)
            if len(selected) == 20:
                break
    return list(selected.values())


def build(args):
    now = stamp(args.as_of)
    require(now.timestamp() <= time.time(), "future review time")
    schools, names, summary = roster(args.site, args.batch)
    extra_official = []
    if getattr(args, "channel_resolution", None):
        pin = os.getenv("UNIRANK_SOCIAL_CHANNEL_RESOLUTION_SHA256")
        resolution = decisions(args.channel_resolution, pin)
        alias_map = {}
        for entry in resolution:
            require(set(entry) == {"vanity", "channel_id", "proof_sha256", "official"},
                    "channel resolution shape")
            alias_map[entry["vanity"]] = entry["channel_id"]
            extra_official.append(entry["official"])
        configure_youtube_aliases(alias_map)
        summary["channel_resolution_sha256"] = pin
        summary["channel_resolutions"] = len(resolution)
    if getattr(args, "path_resolution", None):
        pin = os.getenv("UNIRANK_SOCIAL_PATH_RESOLUTION_SHA256")
        resolution = decisions(args.path_resolution, pin)
        path_map = {}
        for entry in resolution:
            require(set(entry) == {"path", "channel_id", "proof_sha256", "official"},
                    "path resolution shape")
            path_map[entry["path"]] = entry["channel_id"]
            extra_official.append(entry["official"])
        configure_youtube_paths(path_map)
        summary["path_resolution_sha256"] = pin
        summary["path_resolutions"] = len(resolution)
    accounts, audit, aliases = import_evidence(args.archive, schools, names, now,
                                               extra_official=extra_official)
    summary.update(audit)
    history = decisions(args.reviews, os.getenv("UNIRANK_SOCIAL_REVIEW_SHA256"))
    rows = adjudicate(accounts, now, args.batch, history)
    records = []
    if args.agent_reviews:
        pin = os.getenv("UNIRANK_SOCIAL_AGENT_SHA256")
        records = decisions(args.agent_reviews, pin)
        apply_reviews(rows, accounts, history, records, now)
        summary.update(agent_review_sha256=pin, agent_decisions=len(records),
                       agent_verified=sum(r.get("verification_method") == "agent" for r in rows))
    if args.renew_cache:
        from .renew import prepare
        summary["renewal"] = prepare(args, accounts, rows, history, records, now, write)
    public = list(projection(rows))
    pending = [r for r in rows if r["status"] in ("candidate", "conflict")]
    strong = [r for r in pending if r["required_reviews"] == 1 and not r["reasons"]]
    present = {(r["qid"], r["platform"]) for r in rows if r["status"] not in ("inactive", "rejected")}
    missing = [dict(qid=r["qid"], platform=p, name=names.get(r["qid"]))
               for r in schools for p in RULES if (r["qid"], p) not in present]
    summary.update(as_of=args.as_of, accounts=len(rows), accounts_pending=len(pending),
                   corroborated=len(strong), corroborated_schools=len({r["qid"] for r in strong}),
                   conflicts=sum(r["status"] == "conflict" for r in rows), missing=len(missing),
                   schools_with_accounts=len({q for q, _ in present}),
                   schools_verified=len({r["qid"] for r in public}), public=len(public),
                   decisions=len(history), alias_clues=len(aliases), platforms={})
    for p in RULES:
        group = [r for r in rows if r["platform"] == p]
        summary["platforms"][p] = dict(Counter(r["status"] for r in group), total=len(group),
                                       corroborated=sum(r["platform"] == p for r in strong),
                                       public=sum(r["platform"] == p for r in public),
                                       missing=sum(r["platform"] == p for r in missing))
    files = {
        "ranked.jsonl": schools,
        "aliases.jsonl": (dict(qid=q, platform=p, kind=k, alias=v, evidence_refs=sorted(refs))
                          for (q, p, k, v), refs in aliases.items()),
        "accounts.jsonl": rows,
        "public.jsonl": public,
        "pending.jsonl": pending,
        "corroborated.jsonl": strong,
        "extra-review.jsonl": (r for r in pending if r["required_reviews"] == 2),
        "video-sample.jsonl": sample(rows),
        "missing.jsonl": missing,
    }
    sources = chain((a.evidence for a in accounts.values()), aliases.values())
    summary["evidence_sha256"] = write(args.private / "evidence.jsonl",
        (dict(item, ref=ref) for items in sources for ref, item in items.items()))
    summary["files"] = {name: write(args.output / name, items) for name, items in files.items()}
    write(args.output / "summary.json", [summary])
    return summary


def run(args):
    stopped = Event()
    run_id = f"{args.batch}/{args.as_of}"
    module = "social-accounts"

    def heartbeat(active, pending):
        at = int(time.time())
        enqueue(event(module, "heartbeat", at, at=at, active=active, backlog=pending))

    def pulse():
        while not stopped.wait(30):
            heartbeat(1, 0)

    heartbeat(1, 0)
    thread = Thread(target=pulse, daemon=True)
    thread.start()
    summary = None
    try:
        summary = build(args)
        enqueue(event(module, "output", summary["files"]["accounts.jsonl"], action="updated"))
        return summary
    finally:
        stopped.set()
        thread.join()
        enqueue(event(module, "task", run_id, ok=summary is not None))
        heartbeat(0, summary["accounts_pending"] if summary else 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for flag in ("site", "archive", "private", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--channel-resolution", type=Path)
    parser.add_argument("--path-resolution", type=Path)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--agent-reviews", type=Path)
    parser.add_argument("--renew-cache", type=Path)
    parser.add_argument("--read-limit", type=int, default=0)
    parser.add_argument("--renew-within-days", type=int, choices=range(1, 8), default=3)
    parser.add_argument("--directory-map", type=Path)
    parser.add_argument("--video-checks", type=Path)
    print(pack(run(parser.parse_args())).decode())
