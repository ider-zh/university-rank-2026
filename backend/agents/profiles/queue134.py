"""Single-writer publication of validated, evidence-bound school profiles."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from backend.ranking.rosters.roster_client import (
    membership,
    read_bundle,
    require,
    verified,
)

from backend.pipelines.wiki.status_events import BatchEvents

from .pipeline import SchoolPipeline, now_iso, write_json
from .recover import replay
from .revision import corrections
from .roster import load_ranking
from .session import ModelLease, ProfileSession, check_evidence, confirmed, SettlementPending


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(candidate, q):
    release = candidate.release
    pub = candidate.public_path(q)
    evidence = read(candidate.evidence_path(q))
    check_evidence(evidence)
    body = read(pub)
    require(
        body["qid"] == evidence["qid"] == q and body["release"] == evidence["release"] == release,
        "profile identity",
    )
    require(evidence["public_sha256"] == sha(pub), "published digest")
    require(not any(turn.get("simulated") for turn in evidence["turns"].values()), "simulated evidence")
    keys = [[i["key"] for i in body["locales"][k]["infobox"]] for k in ("zh", "en", "ja")]
    require(keys[0] and keys[0] == keys[1] == keys[2], "locale field drift")
    subprocess.run(
        ["node", str(Path(__file__).with_name("validate.mjs")), str(pub), release, q],
        timeout=20,
        check=True,
    )


def run(root, ranking, destination, events):
    state = root / "state"
    roster = load_ranking(ranking)
    release = roster.release
    require(re.fullmatch(r"[A-Za-z0-9_-]+", release), "invalid release")
    dest = destination / release
    require(dest.is_dir(), "publication directory")
    order = [q for q in roster.universities if q in roster.eligible]
    if "Q49117" in order:
        order.remove("Q49117")
        order.insert(0, "Q49117")
    plan = dict(release=release, sha256=sha(ranking), qids=order)
    if (root / "queue.json").exists():
        require(read(root / "queue.json") == plan, "queue drift")

    def factory():
        return ProfileSession(lease=ModelLease(root / "model.lock"))

    pipe = SchoolPipeline(
        roster,
        state_dir=state,
        public_root=root / "staging",
        evidence_root=root / "evidence",
        session_factory=factory,
        old_site_dir=root / "old-site",
    )

    def path(q):
        return state / "schools" / q / "status.json"

    def mark(q, s, **kw):
        write_json(path(q), dict(qid=q, status=s, updated_at=now_iso(), **kw))

    def publish(q):
        validate(pipe, q)
        pub = pipe.public_path(q)
        ev = read(pipe.evidence_path(q))
        target = dest / pub.name
        if target.exists():
            require(sha(target) == sha(pub), "publication collision")
        else:
            tmp = target.with_suffix(".publishing")
            tmp.write_bytes(pub.read_bytes())
            tmp.chmod(0o644)
            require(sha(tmp) == ev["public_sha256"], "staging digest")
            os.link(tmp, target)
            tmp.unlink()
        write_json(
            root / "receipts" / pub.name,
            dict(qid=q, release=release, sha256=sha(target), published=now_iso()),
        )
        events.emit("output", f"{release}:{q}:{sha(target)}", action="added", count=1)

    (root / "receipts").mkdir(exist_ok=True)
    for q in order:
        p = path(q)
        if not p.exists():
            require(
                not (dest / (q + ".json")).exists() and not (root / "receipts" / (q + ".json")).exists(),
                "orphan publication",
            )
            p.parent.mkdir(parents=True, exist_ok=True)
            mark(q, "queued")
    write_json(root / "queue.json", plan)
    print("queued", sum(read(path(q))["status"] == "queued" for q in order), flush=True)
    repairs = root / "recovery-b92"
    repairs.mkdir(mode=0o700, exist_ok=True)
    reviewed = list(corrections()["edits"])
    trial = [
        "Q1047060",
        "Q35794",
        "Q49108",
        "Q65379",
        "Q160302",
        "Q168756",
        "Q219563",
        "Q39913",
        "Q262760",
        "Q319239",
        "Q617433",
    ]

    def copy_atomic(src, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".recovering")
        shutil.copyfile(src, tmp)
        if sha(tmp) != sha(src):
            raise IOError("copy mismatch")
        os.replace(tmp, target)

    def recover(q):
        work = repairs / q
        if q == "Q1047060" and (work / "final.json").exists():
            work = work / "editorial"
        old = read(path(q))
        resuming = old["status"] == "awaiting_settlement" and old.get("repair") == "b92"
        if resuming:
            old = read(work / "original.json")
        if (
            old["status"] not in ("blocked", "failed")
            or (work.exists() and not resuming)
            or (dest / (q + ".json")).exists()
            or (root / "receipts" / (q + ".json")).exists()
        ):
            return
        events.beat(1, events.backlog)
        print("repair", q, old.get("stage", "execution"), now_iso(), flush=True)
        if not resuming:
            work.mkdir(mode=0o700)
            write_json(work / "original.json", old)
            for p in (pipe.evidence_path(q), pipe.public_path(q)):
                if p.exists():
                    copy_atomic(p, work / ("previous-" + p.parents[1].name + ".json"))

        def begin():
            mark(q, "running", repair=True, previous=old["status"])

        try:
            retry, result = replay(pipe, q, work, offline=q in reviewed, begin=begin)
            status = read(retry.school_dir(q) / "status.json")
            if status["status"] == "awaiting_settlement":
                write_json(path(q), dict(status, repair="b92", previous=old["status"]))
                return
            # Keep call accounting for each new turn, including blocked output.
            for f in retry.school_dir(q).glob("turn-*.json"):
                original = work / "prior" / f.name
                if original.exists() and sha(original) == sha(f):
                    continue
                if (
                    not f.name.startswith("turn-usage-")
                    and not (work / (f.stem[5:] + ".dispatch.json")).is_file()
                ):
                    raise ValueError("unrecorded turn")
                copy_atomic(f, path(q).parent / ("turn-recovery-" + f.name[5:]))
            if result["status"] == "exported":
                validate(retry, q)
                for a, b in (
                    (retry.public_path(q), pipe.public_path(q)),
                    (retry.evidence_path(q), pipe.evidence_path(q)),
                ):
                    copy_atomic(a, b)
                comparison = retry.evidence_root / release / "comparison" / (q + ".md")
                if comparison.exists():
                    copy_atomic(comparison, pipe.evidence_root / release / "comparison" / comparison.name)
                status.update(public=str(pipe.public_path(q)), evidence=str(pipe.evidence_path(q)))
                write_json(work / "committing.json", status)
                publish(q)
            status.update(previous=old["status"], repair="b92")
            write_json(path(q), status)
            write_json(work / "final.json", status)
            print("repaired", q, status["status"], status.get("stage", ""), now_iso(), flush=True)
        except Exception as exc:
            write_json(work / "hold.json", dict(error=type(exc).__name__, time=now_iso()))
            if not (work / "committing.json").exists():
                write_json(path(q), old)
            else:
                mark(q, "blocked", stage="publication-review", previous=old["status"])
            print("held", q, type(exc).__name__, flush=True)

        report_task(q, "recovery")

    def report_task(q, stage):
        status = read(path(q))
        events.emit("task", f"{release}:{q}:{stage}", ok=status["status"] == "exported")

    def fresh(q):
        if read(path(q))["status"] != "queued":
            return
        events.beat(1, events.backlog)
        print("running", q, now_iso(), flush=True)
        mark(q, "running", executor="harness")
        try:
            result = pipe.run_school(q)
            if result["status"] == "exported":
                publish(q)
        except subprocess.CalledProcessError:
            if read(path(q))["status"] == "exported":
                mark(q, "blocked", stage="public-validation", public_sha256=sha(pipe.public_path(q)))
            else:
                mark(q, "failed", error="validation failed")
        except Exception as exc:
            if read(path(q))["status"] == "exported":
                mark(q, "blocked", stage="publication-review")
            else:
                mark(q, "failed", error=type(exc).__name__)
        status = read(path(q))
        if status["status"] != "awaiting_settlement":
            report_task(q, "initial")
        print(q, status["status"], status.get("stage", ""), now_iso(), flush=True)

    for q in order:
        status = read(path(q))
        require(status["qid"] == q, "status identity")
        if status["status"] == "awaiting_settlement":
            try:
                confirmed(status["pending_key"])
            except SettlementPending:
                continue
            if status.get("repair") == "b92":
                recover(q)
                continue
            mark(q, "queued")
        receipt = root / "receipts" / (q + ".json")
        if receipt.exists():
            proof = read(receipt)
            require(
                proof["qid"] == q
                and proof["release"] == release
                and proof["sha256"] == sha(dest / (q + ".json")),
                "receipt mismatch",
            )
            require(status["status"] in ("exported", "running"), "incompatible status")
        if status["status"] == "running":
            if status.get("repair") and (repairs / q / "original.json").exists():
                if (repairs / q / "committing.json").exists() and (
                    root / "receipts" / (q + ".json")
                ).exists():
                    validate(pipe, q)
                    require(
                        sha(pipe.public_path(q))
                        == sha(dest / (q + ".json"))
                        == read(root / "receipts" / (q + ".json"))["sha256"],
                        "receipt drift",
                    )
                    write_json(path(q), read(repairs / q / "committing.json"))
                else:
                    write_json(path(q), read(repairs / q / "original.json"))
            else:
                mark(q, "blocked", stage="interrupted-review")
        if status["status"] == "exported" and not (root / "receipts" / (q + ".json")).exists():
            try:
                publish(q)
            except Exception:
                mark(q, "blocked", stage="publication-review")

    def eligible(q):
        s = read(path(q))
        return (
            s["status"] in ("failed", "blocked")
            and not (repairs / q).exists()
            and s.get("stage")
            not in ("interrupted-review", "publication-review", "no-source", "evidence-recheck")
        )

    events.beat(0, sum(read(path(q))["status"] == "queued" for q in order))
    for q in reviewed:
        if q == "Q1047060" and q in order:
            if (repairs / q / "final.json").exists():
                recover(q)
        elif q in order and eligible(q):
            recover(q)
    # One canary per distinct cause before normal interleaving.
    for q in trial[:2]:
        if q in order and eligible(q):
            recover(q)
    pending = [q for q in dict.fromkeys(trial[2:] + order) if q in order and eligible(q)]
    new = [q for q in order if read(path(q))["status"] == "queued"]
    errors = 0
    for index, q in enumerate(new):
        events.beat(1, len(new) - index - 1 + len(pending))
        fresh(q)
        current = read(path(q))["status"]
        errors = errors + 1 if current == "failed" else 0
        if errors >= 3:
            print("cooldown", flush=True)
            time.sleep(300)
            errors = 0
        if eligible(q):
            pending.append(q)
        if pending and (repairs / "enabled").is_file():
            candidate = pending.pop(0)
            if eligible(candidate):
                recover(candidate)
    for q in pending:
        if not (repairs / "enabled").is_file():
            break
        if q in order and eligible(q):
            recover(q)
    events.beat(0, 0)
    print("complete", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    parser.add_argument("--manifest", required=True)
    args = parser.parse_args()
    if os.getenv("UNIRANK_PROFILES_LIVE") != "1" or os.getenv("UNIRANK_PROFILES_LOOPBACK"):
        parser.error("publication requires explicit live configuration")
    review = corrections()
    require(
        review["edits"] and set(review["edits"]) == set(review["inputs"]),
        "pinned review manifest required",
    )
    bundle = read_bundle()
    require(bundle[0].name == args.manifest, "roster manifest")
    ranking = bundle[0] / "inputs/approved.json"
    raw = verified(bundle, "inputs/approved.json")
    roster = load_ranking(ranking)
    require(
        membership(roster.universities) == bundle[1]["approvedDigest"]
        and len(roster.universities) == 1000,
        "approved roster",
    )
    root = args.root.resolve(strict=True)
    with (root / "publisher.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(ranking.read_bytes() == raw, "ranking drift")
        with BatchEvents(root, "profiles", "profiles") as events:
            run(root, ranking, args.destination, events)


if __name__ == "__main__":
    main()
