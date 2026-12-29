"""Receive reviewed publication batches without importing the model client or its ledger."""
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from infra.exchange.bundle import digest, path, regular, require, sha
from infra.exchange.receiver import Receiver, Review, Stream


def catalog(root):
    require(os.getenv("UNIRANK_DATA_ROOT") and root.is_absolute(), "absolute data root required")
    release = json.loads((root / "src/data/catalog.json").read_bytes())["release"]
    require(re.fullmatch(r"catalog-\d{8}T\d{6}Z", release), "invalid release")
    ranking = json.loads((root / "public/data" / release / "ranking.json").read_bytes())
    ids = [row["id"] for row in ranking["universities"]]
    require(ids and len(ids) == len(set(ids)) and all(re.fullmatch("Q[1-9][0-9]*", q) for q in ids),
            "invalid roster")
    return release, ids


def read_records(directory, batch, release, partition, model, origin):
    records = {}
    keys = set()
    for item in batch.files:
        require(re.fullmatch(r"Q[1-9][0-9]*\.json", item.name), "unexpected projection file")
        raw = regular(path(directory, item.name)).read_bytes()
        require(digest(raw) == item.sha256, "changed projection")
        row = json.loads(raw)
        qid = Path(item.name).stem
        record = row["record"]
        require(set(row) == {"release", "record", "turns"} and isinstance(row["turns"], list)
                and row["release"] == release and record["id"] == qid and record["model"] == model,
                "projection identity mismatch")
        if partition == "content":
            require(record.keys() <= {"schemaVersion", "release", "id", "model", "promptVersion",
                                      "sourceSnapshot", "sourceHash", "profileHash", "generatedAt",
                                      "status", "introductions", "sourceUrls", "usage",
                                      "displayNormalization", "generationProfileHash"},
                    "unknown introduction field")
        if origin == "archive":
            require(model == "qwen3.8-27b" and not row["turns"], "unexpected historical projection")
        else:
            turns = row["turns"]
            require(len(turns) in ((1,) if partition == "content" else (2, 4, 6, 8)), "missing confirmation")
            for turn in turns:
                key, request = sha(turn["key"]), sha(turn["request"])
                require(turn["simulated"] is False and turn["model"] == model
                        and key not in keys and request not in keys and key != request, "invalid provenance")
                keys.update((key, request))
        records[qid] = record
    require(len(records) == batch.rows, "row mismatch")
    return records


def approved(root, release, partition):
    # The pinned decision comes from the release operator, independently of the producer.
    expected = sha(os.getenv(f"UNIRANK_PUBLICATION_{partition.upper()}_APPROVAL")
                   or os.getenv("UNIRANK_PUBLICATION_APPROVAL"))
    raw = regular(path(root, f"private/publication/approvals/{partition}.json")).read_bytes()
    require(digest(raw) == expected, "untrusted publication decision")
    decision = json.loads(raw)
    require(decision["review"] == "approved" and decision["release"] == release
            and decision["partition"] == partition and decision["origin"] in {"archive", "settled"},
            "unapproved publication")
    batch_id = sha(decision["batch"])
    stream = Stream("publication", partition, "publication", "publication-v1")
    install = path(root, f"private/publication/received/{partition}")
    records = {}

    def verify(directory, batch):
        require(batch.id == batch_id and batch.withdrawal == decision["withdrawal"], "changed publication")
        return read_records(directory, batch, release, partition, decision["model"], decision["origin"])

    def check(folder, batch):
        records.update(verify(folder, batch))
        return Review(len(records))

    def reconcile(folder, batch):
        if not records:
            check(folder, batch)

    receiver = Receiver(root, install, stream, check)
    ack = receiver.receive(batch_id, decision["epoch"], reconcile=reconcile)
    state = receiver.state()
    require(state.sequence == json.loads(ack)["through"] and state.withdrawal == decision["withdrawal"]
            and state.epoch == decision["epoch"] and state.writer, "stale publication receipt")
    return records
