"""Each language has an independent ledger scope under the frozen source binding."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path


class SessionError(RuntimeError):
    pass


class ModelLease:
    """Advisory global model-call lock (POSIX flock; in-process fallback)."""

    def __init__(self, path: str | Path | None = None, timeout: float = 600.0):
        self.path = Path(path or Path(os.environ["UNIRANK_DATA_ROOT"]) / "locks/profile-model.lock")
        self.timeout = timeout
        self._fh = None
        self._fcntl = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+")
        if sys.platform != "win32":
            import fcntl  # local import: absent on Windows test hosts

            self._fcntl = fcntl
            deadline = time.monotonic() + self.timeout
            while True:
                try:
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        self._fh.close()
                        raise SessionError("timed out waiting for shared model lease") from None
                    time.sleep(2)
        self._fh.seek(0)
        self._fh.truncate()
        self._fh.write(json.dumps({"owner": f"school-profile:{os.getpid()}", "at": time.time()}))
        self._fh.flush()
        return self

    def __exit__(self, *exc):
        try:
            if self._fcntl is not None:
                self._fcntl.flock(self._fh.fileno(), self._fcntl.LOCK_UN)
        finally:
            self._fh.close()


@dataclass
class TurnResult:
    session_id: str
    answer: dict
    text: str
    events: list[str]
    meta: dict = field(default_factory=dict)


def parse_json_object(text: str) -> dict:
    from backend.pipelines.wiki.reply import InvalidReply, strict_object

    try:
        return strict_object(text)
    except InvalidReply as exc:
        raise SessionError("invalid model JSON") from exc


class SettlementPending(SessionError):
    def __init__(self, key):
        self.key = key
        super().__init__("awaiting settlement")


def ledger():
    return Path(os.environ["UNIRANK_DATA_ROOT"]).absolute() / "harness/profiles"


def confirmed(key, receipt=None):
    from backend.harness.jobs import lookup

    if receipt is None:
        receipt = lookup(ledger(), key)
    if not receipt or receipt["key"] != key:
        raise SessionError("missing or mismatched receipt")
    if receipt["state"] != "completed":
        raise SessionError(receipt.get("reason", receipt["state"]))
    if receipt["settled"] is not True:
        raise SettlementPending(key)
    if receipt["simulated"] and os.getenv("UNIRANK_PROFILES_LIVE") == "1":
        raise SessionError("simulated evidence")
    return receipt


def check_evidence(evidence):
    turns = evidence.get("turns", {})
    if not any(is_harness(meta) for meta in turns.values()):
        return
    source = evidence["source"]
    session = ProfileSession()
    session.bind(
        evidence["qid"],
        source["primary_language"],
        source["revisions"],
        hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest(),
    )
    for name, meta in turns.items():
        if is_harness(meta):
            session.check_meta(name, meta)
            if meta["session_id"] != evidence["session_id"]:
                raise SessionError("evidence session mismatch")


def is_harness(meta):
    return meta.get("retrieval") == "harness" or "settled" in meta


class ProfileSession:
    strict_cache = True
    repair = False
    legacy = None

    def __init__(self, lease: ModelLease | None = None):
        self.lease = lease

    def bind(self, qid, locale, revisions, source_digest):
        self.qid = qid
        self.primary = locale
        self.revision = json.dumps(revisions, sort_keys=True, separators=(",", ":"))
        self.source_digest = source_digest

    def task(self, kind, locale, evidence):
        from backend.harness.jobs import Task

        return Task(
            domain="profiles",
            subject=self.qid,
            kind=kind,
            locale=locale,
            revision=self.revision,
            evidence=evidence,
        )

    def check_draft(self, sid):
        if sid not in (
            self.task(name, self.primary, self.source_digest).key for name in ("draft", "draft-repair")
        ):
            raise SessionError("draft source mismatch")
        confirmed(sid)

    def check_meta(self, name, meta, prompt=None):
        kind = meta["kind"]
        locale = self.primary if name == "draft" else name.removeprefix("translate-")
        if (
            kind not in (name, name + "-repair")
            or meta["revision"] != self.revision
            or meta["locale"] != locale
        ):
            raise SessionError("turn binding mismatch")
        if name == "draft":
            evidence = self.source_digest
            if meta["session_id"] != meta["call_id"]:
                raise SessionError("draft identity mismatch")
        else:
            self.check_draft(meta["session_id"])
            evidence = self.lock_binding(prompt)[1] if prompt else meta["evidence"]
        key = self.task(kind, locale, evidence).key
        if key != meta["call_id"] or evidence != meta["evidence"]:
            raise SessionError("turn source mismatch")
        receipt = confirmed(key)
        answer = parse_json_object(receipt["result"])
        if (
            receipt["requestIds"] != [meta["request_id"]]
            or meta["simulated"] != receipt["simulated"]
            or meta["answer_hash"]
            != hashlib.sha256(json.dumps(answer, sort_keys=True).encode()).hexdigest()
        ):
            raise SessionError("turn receipt mismatch")
        meta["settled"] = True

    def lock_binding(self, prompt):
        lock = json.loads(prompt.split("<locked_facts>\n", 1)[1].split("\n</locked_facts>", 1)[0])
        return lock["target_locale"], hashlib.sha256(
            (self.source_digest + json.dumps(lock, sort_keys=True)).encode()
        ).hexdigest()

    def turn(self, prompt: str, sid=None, title=None, *, expected_key=None) -> TurnResult:
        from backend.harness.jobs import Task, block_legacy, lookup, run_model

        root = ledger()
        if title:
            name, locale = "draft", self.primary
            evidence = self.source_digest
        else:
            self.check_draft(sid)
            locale, evidence = self.lock_binding(prompt)
            name = "translate-" + locale
        identity = self.task(name + ("-repair" if self.repair else ""), locale, evidence)
        task = identity.model_dump()
        request = dict(task=task, prompt=prompt, stream=False)
        key = identity.key
        if expected_key is not None and expected_key != key:
            raise SessionError("repair reservation mismatch")
        with self.lease or nullcontext():
            if self.legacy and not self.repair:
                block_legacy(root, task, self.legacy)
                raise SessionError("legacy execution unknown")
            if self.repair:
                original = dict(task, kind=name)
                parent = lookup(root, Task.model_validate(original).key)
                if parent:
                    if parent["state"] != "completed" or not parent["settled"]:
                        raise SessionError("repair requires a confirmed turn")
                    request["previous"] = parent["key"]
                elif self.old.get("status") in ("failed", "running"):
                    block_legacy(
                        root,
                        original,
                        hashlib.sha256(json.dumps(self.old, sort_keys=True).encode()).hexdigest(),
                    )
                    raise SessionError("legacy execution unknown")
            receipt = run_model(
                root,
                request,
                loopback=os.getenv("UNIRANK_PROFILES_LOOPBACK"),
                live=os.getenv("UNIRANK_PROFILES_LIVE") == "1",
            )
        confirmed(key, receipt)
        (record,) = receipt["requests"]
        if receipt["requestIds"] != [record["id_sha256"]] or not record["id_sha256"]:
            raise SessionError("invalid request receipt")
        sid = sid or key
        text = receipt["result"]
        meta = dict(
            call_id=key,
            request_id=record["id_sha256"],
            session_id=sid,
            simulated=receipt["simulated"],
            previous=receipt["previous"],
            settled=receipt["settled"],
            tokens=record["tokens"],
            retrieval="harness",
            prompt_hash=hashlib.sha256(prompt.encode()).hexdigest(),
            evidence=evidence,
            revision=self.revision,
            locale=locale,
            kind=task["kind"],
        )
        try:
            answer = parse_json_object(text)
        except SessionError as exc:
            exc.usage_meta = meta
            raise
        meta["answer_hash"] = hashlib.sha256(json.dumps(answer, sort_keys=True).encode()).hexdigest()
        return TurnResult(sid, answer, text, [], meta)

    def start(self, prompt: str, title: str) -> TurnResult:
        return self.turn(prompt, title=title)

    def continue_turn(self, sid: str, prompt: str) -> TurnResult:
        return self.turn(prompt, sid=sid)
