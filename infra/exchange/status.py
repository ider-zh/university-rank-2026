"""Exchange existing status-v1 outbox files. Only verified event ACKs retire pending work."""

import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from backend.status import metrics

from .bundle import Batch, digest, encode, freeze, path, publish, regular, require, sha, token
from .receiver import Receiver, Review, Stream, acknowledge, receipt


def stream(module):
    return Stream("status", token(module), "pipeline", "status-v1")


def event(file, module):
    raw = regular(file).read_bytes()
    require(len(raw) <= 1024 and raw.endswith(b"\n") and raw.count(b"\n") == 1, "invalid event line")
    item = json.loads(raw)
    metrics.validate(item, int(time.time()))
    require(item["module"] == module and file.name == f"{module}.{item['kind']}.{item['id']}.json",
            "wrong event identity")
    return item


def check_ack(value, checksum):
    require(value in ({"status": status, "sha256": checksum} for status in ("accepted", "duplicate")),
            "invalid event receipt")


def freeze_status(data: Path, outbox: Path, module: str, **metadata):
    pending = path(outbox, "pending")
    names = []
    for file in sorted(pending.glob(f"{token(module)}.*.json")):
        event(file, module)
        ack = path(outbox, "ack/" + file.name)
        if ack.exists():
            check_ack(json.loads(regular(ack).read_bytes()), digest(file.read_bytes()))
        else:
            names.append(file.name)
    if not names:
        return None
    channel = stream(module)
    return freeze(data, pending, names, domain=channel.domain, partition=channel.partition,
                  producer=channel.producer, contract=channel.contract, rows=len(names), **metadata)


def status_receiver(data: Path, root: Path, module: str):
    def review(folder, batch):
        for file in batch.files:
            event(path(folder, file.name), module)
        return Review(len(batch.files))

    return Receiver(data, root, stream(module), review)


def accept_status(data: Path, root: Path, module: str, expected: str, epoch: int, database: Path):
    require(database.is_absolute() and database.resolve() == database, "explicit status database required")
    results = {}

    def reconcile(folder, batch):
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for file in batch.files:
                item = event(path(folder, file.name), module)
                inserted = metrics.record(db, item)
                metrics.verify(db, item)
                results[file.name] = dict(status="accepted" if inserted else "duplicate", sha256=file.sha256)

    receiver = status_receiver(data, root, module)
    raw = receiver.receive(expected, epoch, reconcile=reconcile)
    target = path(data, f"exchange/ack/{expected}.status.json")
    publish(target, encode(dict(receipt=json.loads(raw), events=results)))
    return target


def confirm_status(data: Path, outbox: Path, expected: str):
    packet = path(data, "exchange/outgoing/" + sha(expected))
    batch = Batch.read(packet, expected)
    require(Stream(batch.domain, batch.partition, batch.producer, batch.contract) == stream(batch.partition),
            "not a status batch")
    raw = regular(path(data, f"exchange/incoming/{expected}.status.json")).read_bytes()
    record = json.loads(raw)
    require(encode(record) == raw and set(record) == {"events", "receipt"}
            and encode(record["receipt"]) == receipt(batch)
            and set(record["events"]) == {f.name for f in batch.files}, "wrong status receipt")
    pending = []
    for file in batch.files:
        value = record["events"][file.name]
        check_ack(value, file.sha256)
        ack = path(outbox, "ack/" + file.name)
        if ack.exists():
            check_ack(json.loads(regular(ack).read_bytes()), file.sha256)
        else:
            source = path(outbox, "pending/" + file.name)
            require(digest(regular(source).read_bytes()) == file.sha256, "pending event changed")
            pending.append((ack, value))
    acknowledge(data, expected, receipt(batch))
    for ack, value in pending:
        publish(ack, encode(value) + b"\n")
