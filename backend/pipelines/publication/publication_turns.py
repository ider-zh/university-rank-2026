"""Model-host entry point for publication candidates. Never grants publication rights."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


class Pending(ValueError):
    def __init__(self, key):
        self.key = key
        super().__init__("pending reconciliation")


def failure(qid, error):
    row = dict(id=qid, error=type(error).__name__)
    if isinstance(error, Pending):
        row["key"] = error.key
    return row


def prepare(args):
    if args.freeze and (os.getenv("UNIRANK_PUBLICATION_LIVE") == "1" or os.getenv("UNIRANK_PUBLICATION_LOOPBACK")):
        raise SystemExit("Freeze requires dispatch disabled")
    return bool(args.prepare or os.getenv("UNIRANK_PUBLICATION_LIVE") == "1"
                or os.getenv("UNIRANK_PUBLICATION_LOOPBACK"))


def request(subject, kind, revision, instructions, payload, parent=None):
    from backend.harness.receipts import digest, encode

    task = dict(domain="publication", subject=subject, kind=kind,
                locale="zh-en" if kind == "introduction" else "zh",
                revision=revision, evidence=digest([instructions, payload, parent]))
    return dict(task=task, prompt=encode(payload), instructions=instructions, schema={"type": "object"})


def confirmed(data, turn, *, legacy=False):
    from backend.harness import jobs
    from backend.harness.receipts import require

    root = data / "harness/publication"
    key = jobs.Task.model_validate(turn["task"]).key
    live = os.getenv("UNIRANK_PUBLICATION_LIVE") == "1"
    loopback = os.getenv("UNIRANK_PUBLICATION_LOOPBACK") or None
    require(os.getenv("UNIRANK_MODEL_INDEX"), "shared model index required")
    require(bool(os.getenv("UNIRANK_MODEL_INDEX_ID")) != bool(loopback), "wrong model index identity")
    require(not loopback or (not live and os.getenv("UNIRANK_ISOLATED_TEST") == "1"),
            "loopback requires isolated mode")
    require(not live or os.getenv("UNIRANK_ISOLATED_TEST") != "1", "isolated live dispatch disabled")
    receipt = jobs.lookup(root, key)
    if receipt is None:
        if legacy:
            raise Pending(key)
        require(live or loopback, "dispatch disabled")
        receipt = jobs.run_model(root, turn, live=live, loopback=loopback)
    if receipt["key"] != key or receipt["state"] != "completed" or receipt["settled"] is not True:
        raise Pending(key)
    require(receipt["simulated"] is bool(loopback), "wrong execution mode")
    require(len(receipt["requestIds"]) == 1 and receipt["usage"], "missing usage")
    return receipt["result"], dict(key=key, request=receipt["requestIds"][0],
                                   model=receipt["model"], ended=receipt["ended"],
                                   simulated=receipt["simulated"])


def candidate(data, release, partition, record, turns):
    from content_generate import atomic_json

    directory = data / "private/publication" / release / partition
    row = dict(release=release, record=record, turns=turns)
    atomic_json(directory / (record["id"] + ".json"), row)
    return row


def freeze_candidates(data, partition, rows, metadata):
    from tempfile import TemporaryDirectory
    from infra.exchange.bundle import encode, freeze, require

    fields = json.loads(metadata.read_bytes())
    require(set(fields) == {"commit", "created", "upstream", "version", "first", "last", "withdrawal"},
            "missing exchange metadata")
    with TemporaryDirectory(dir=data) as folder:
        source = Path(folder)
        for qid, row in rows.items():
            require(all(turn["simulated"] is False for turn in row["turns"]), "simulation cannot be exported")
            (source / f"{qid}.json").write_bytes(encode(row))
        batch = freeze(data, source, [f"{qid}.json" for qid in rows], rows=len(rows),
                       domain="publication", producer="publication", partition=partition,
                       contract="publication-v1", **fields)
    return batch.id
