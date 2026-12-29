"""One durable, explicitly requested turn per business key."""
import asyncio
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
from referencing import Registry

from . import gateway
from .accounting import Claim, index_path
from .receipts import checked_usage, decode, digest, encode, now, require

Name = Annotated[str, StringConstraints(min_length=1, max_length=512, strip_whitespace=True)]
Hash = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    domain: Name
    subject: Name
    kind: Name
    locale: Name
    revision: Name
    evidence: Hash

    @property
    def key(self):
        return digest(self.model_dump())

    @property
    def scope(self):
        return digest(self.model_dump(exclude={"kind"}))


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    task: Task
    prompt: str = Field(min_length=1, max_length=500_000)
    instructions: str = Field(default="", max_length=100_000)
    stream: bool = False
    output_schema: dict | None = Field(default=None, alias="schema")
    previous: Hash | None = None


@contextmanager
def ledger(root):
    path = Path(root).absolute()
    require(path == path.resolve(), "indirect workspace")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = path / "turns.sqlite"
    require(not file.is_symlink(), "indirect ledger")
    with closing(sqlite3.connect(file)) as db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS turns(
            key TEXT PRIMARY KEY, scope TEXT NOT NULL, spec TEXT, receipt TEXT NOT NULL,
            previous TEXT UNIQUE, request_id TEXT UNIQUE, bill TEXT, started TEXT NOT NULL)""")
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db


def block_legacy(root, task, reference):
    identity = Task.model_validate(task)
    require(re.fullmatch("[a-f0-9]{64}", reference), "legacy reference")
    receipt = encode(dict(state="execution_unknown", reason="legacy.pending", reference=reference,
                          key=identity.key, requests=[], requestIds=[], simulated=False))
    with ledger(root) as db:
        prior = db.execute("SELECT receipt FROM turns WHERE key=?", (identity.key,)).fetchone()
        if prior:
            require(prior["receipt"] == receipt, "legacy binding changed")
        Claim.for_task(root, identity.key, identity.domain).reserve("history", reference=reference)
        if not prior:
            db.execute("INSERT INTO turns(key,scope,receipt,started) VALUES(?,?,?,?)",
                       (identity.key, identity.scope, receipt, now()))
    return identity.key


def _receipt(root, row, reused=True):
    receipt = decode(row["receipt"])
    usage = None
    configured = os.getenv("UNIRANK_MODEL_INDEX") and os.getenv("UNIRANK_MODEL_INDEX_ID")
    if row["bill"] and (receipt["simulated"] or configured):
        task = Task.model_validate(decode(row["spec"])["task"])
        table = decode(row["bill"])
        claim = Claim.for_task(root, task.key, task.domain, live=not receipt["simulated"])
        if (task.key == row["key"] == receipt["key"] and receipt["requestIds"] == [row["request_id"]]
                and claim.confirmed(receipt, table)):
            usage = table[row["request_id"]]
    if usage is None or receipt["state"] != "completed":
        receipt.pop("result", None)
    return dict(receipt, previous=row["previous"], reused=reused, usage=usage, settled=usage is not None)


def lookup(root, key):
    require(re.fullmatch("[a-f0-9]{64}", key), "task key")
    file = Path(root).absolute() / "turns.sqlite"
    require(file.resolve() == file, "indirect ledger")
    if not file.exists():
        return None
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM turns WHERE key=?", (key,)).fetchone()
        return _receipt(root, row) if row else None


def index_history(root):
    """Fence existing turns before enabling another workflow. Never emit historical usage."""
    path = Path(root).absolute() / "turns.sqlite"
    require(path == path.resolve(), "indirect ledger")
    index_path(root, live=True)
    count = pending = 0
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        for row in db.execute("SELECT * FROM turns"):
            receipt = decode(row["receipt"])
            key = row["key"]
            require(key == receipt["key"], "unmatched history")
            if row["spec"]:
                identity = Task.model_validate(decode(row["spec"])["task"])
                require(identity.key == key, "legacy task binding")
                domain = identity.domain
            else:
                require(receipt["reason"] == "legacy.pending", "missing legacy binding")
                domain = "legacy"
            ids = receipt.get("requestIds", [])
            require(not row["request_id"] or ids == [row["request_id"]], "legacy request mismatch")
            claim = Claim.for_task(root, key, domain, live=True)
            claim.reserve("history", reference=receipt.get("reference"), ids=ids)
            if row["bill"]:
                table = checked_usage(receipt, decode(row["bill"]))
                claim.bind_history(receipt, table)
            count += 1
            pending += int(not row["bill"])
    return dict(indexed=count, pending=pending)


def history(root, db, turn, simulated):
    messages = []
    key = turn.previous
    while key:
        row = db.execute("SELECT * FROM turns WHERE key=?", (key,)).fetchone()
        require(row and row["scope"] == turn.task.scope and row["bill"], "unconfirmed parent")
        receipt = _receipt(root, row)
        require(receipt["state"] == "completed" and receipt["settled"]
                and receipt["simulated"] == simulated, "invalid parent")
        spec = decode(row["spec"])
        require(spec["instructions"] == turn.instructions, "instructions changed")
        answer = receipt["result"]
        text = encode(answer) if spec["output_schema"] is not None else answer
        messages.extend([ModelResponse(parts=[TextPart(text)]), ModelRequest(parts=[UserPromptPart(spec["prompt"])])])
        key = row["previous"]
    return messages[::-1]


def run_model(root, request, *, mock=None, loopback=None, live=False):
    turn = Turn.model_validate(request)
    key = turn.task.key
    simulated = mock is not None or loopback is not None
    require(sum([mock is not None, loopback is not None, live]) <= 1, "mixed transports")
    require(turn.prompt.strip(), "empty prompt")
    spec = encode(turn.model_dump())
    require(len(spec.encode()) < 900_000, "request size")
    instructions = turn.instructions
    if turn.output_schema is not None:
        Draft202012Validator.check_schema(turn.output_schema)
        validator = Draft202012Validator(turn.output_schema, registry=Registry())
        instructions += "\nReturn JSON matching this schema:\n" + encode(turn.output_schema)

    def parse(raw):
        if turn.output_schema is None:
            return raw
        value = decode(raw)
        validator.validate(value)
        return value

    with ledger(root) as db:
        prior = db.execute("SELECT * FROM turns WHERE key=?", (key,)).fetchone()
        if prior:
            receipt = decode(prior["receipt"])
            if prior["spec"] is not None:
                require(prior["spec"] == spec, "task input drift")
                if simulated or live:
                    require(receipt["simulated"] == simulated, "mixed execution modes")
            return _receipt(root, prior)
        require(simulated or live, "dispatch disabled")
        if live:
            gateway.endpoint("HARNESS")
        if loopback is not None:
            require(re.fullmatch(r"http://127\.0\.0\.1:[1-9]\d{0,4}/v1", loopback), "simulation endpoint")
        messages = history(root, db, turn, simulated)
        marker = dict(state="execution_unknown", reason="dispatch.interrupted", key=key,
                      requests=[], requestIds=[], simulated=simulated)
        db.execute("INSERT INTO turns(key,scope,spec,receipt,previous,started) VALUES(?,?,?,?,?,?)",
                   (key, turn.task.scope, spec, encode(marker), turn.previous, now()))
        folder = Path(root) / key
        claim = Claim.for_task(root, key, turn.task.domain, live=live)
        claim.reserve("simulation" if simulated else "live")
        folder.mkdir(mode=0o700)

    result = asyncio.run(gateway.generate(
        folder, turn.prompt, instructions, parse, stream=turn.stream, history=messages,
        mock=mock, loopback=loopback, claim=claim,
    ))
    result.update(key=key, ended=now())
    with ledger(root) as db:
        identifier = next(iter(result["requestIds"]), None)
        if identifier and db.execute("SELECT 1 FROM turns WHERE request_id=?", (identifier,)).fetchone():
            result = dict(marker, reason="gateway.duplicate-id", requestIds=[identifier])
            identifier = None
        db.execute("UPDATE turns SET receipt=?,request_id=? WHERE key=?", (encode(result), identifier, key))
        return _receipt(root, db.execute("SELECT * FROM turns WHERE key=?", (key,)).fetchone(), reused=False)


def settle(root, key, records):
    return _project(root, key, records)


def recover(root, key):
    return _project(root, key, None)


def _project(root, key, records):
    with ledger(root) as db:
        row = db.execute("SELECT * FROM turns WHERE key=?", (key,)).fetchone()
        require(row and row["request_id"], "missing request id")
        receipt = decode(row["receipt"])
        task = Task.model_validate(decode(row["spec"])["task"])
        require(task.key == key == receipt["key"] and receipt["requestIds"] == [row["request_id"]],
                "turn binding")
        claim = Claim.for_task(root, key, task.domain, live=not receipt["simulated"])
        if records is None:
            records = claim.proof()
            require(records, "missing committed proof")
        if receipt["state"] == "execution_unknown":
            require(len(records) == 1 and not receipt["requests"], "unknown execution")
            parts = records[0].split("|")
            require(len(parts) == 7 and parts[0] == row["request_id"] and parts[-1] == "error",
                    "missing explicit failure")
            req = dict(id_sha256=parts[0], tokens={"total": int(parts[2]) + int(parts[3])},
                       accounting="gateway-only")
            receipt.update(state="error", reason="gateway.stream-error", requests=[req],
                           reconciliation="closed_without_result", prior=digest(receipt))
        table = claim.settle(receipt, records, receipt["ended"],
                             prior=decode(row["bill"]) if row["bill"] else None)
        bill = encode(table)
        db.execute("UPDATE turns SET bill=?,receipt=? WHERE key=?", (bill, encode(receipt), key))
        return dict(key=key, previous=row["previous"], settled=True, state=receipt["state"],
                    reused=row["bill"] is not None, simulated=receipt["simulated"],
                    usage=table[row["request_id"]])
