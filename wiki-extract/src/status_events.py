"""Wiki v1 status events for the existing status page.

This mirrors the authorized Jack status contract (``backend.status.metrics``):
stable identity is a SHA-256 digest of a stable id; only the fixed v1 fields
per event kind are allowed; duplicate events are ignored by primary key.

Allowed wiki events:

* ``heartbeat`` — ``{active, backlog}``
* ``task`` — ``{ok}``
* ``usage`` — ``{tokens}``
* ``output`` — ``{action, count?}``

No QID, title, quote, URL, prompt or body text is placed in an event. Monitoring
failures never stop extraction: transports default to ``disabled`` and every
send outcome is counted locally instead of raising.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

MODULE = "wiki"
VERSION = 1
HEARTBEAT_SECONDS = 30
# A heartbeat only describes the moment it was emitted. One that is older than
# two heartbeat periods says nothing true about the service any more, so a
# restart (or a long stall) drops it instead of reporting a stale liveness.
MAX_HEARTBEAT_AGE = 2 * HEARTBEAT_SECONDS
# The outbox drain tries exactly one delivery per second; together with the
# per-second write budget this is what actually empties a burst backlog.
DRAIN_SECONDS = 1.0
# Fixed, reviewed local receiver on 227. Reads one event per line on stdin;
# ``--verify`` re-confirms the stored receipt. We never open its database.
RECEIVER = "python3 ~/project/unirank-status/metrics.py"

FIELDS: dict[str, set[str]] = {
    "heartbeat": {"active", "backlog"},
    "task": {"ok"},
    "usage": {"tokens"},
    "output": {"action"},
}
_OUTPUT_EXTRA = {"count"}
_ALLOWED_ACTIONS = {"added", "updated"}
_REJECTED_KEYS = {"qid", "title", "session_id", "user", "url", "host", "api_key",
                  "authorization", "prompt", "response", "body", "quote", "error", "path"}


def _digest(stable_id: str) -> str:
    return hashlib.sha256(str(stable_id).encode("utf-8")).hexdigest()


def build_event(kind: str, stable_id: str, *, at: int | None = None, **values: Any) -> dict[str, Any]:
    if kind not in FIELDS:
        raise ValueError(f"unknown event kind {kind!r}")
    now = int(time.time()) if at is None else int(at)
    event: dict[str, Any] = {
        "v": VERSION,
        "module": MODULE,
        "kind": kind,
        "id": _digest(stable_id),
        "at": now,
    }
    allowed = FIELDS[kind] | (_OUTPUT_EXTRA if kind == "output" else set())
    for key, value in values.items():
        if key in _REJECTED_KEYS:
            raise ValueError(f"event must not carry {key!r}")
        if key not in allowed:
            raise ValueError(f"unexpected field {key!r} for {kind}")
        event[key] = value
    validate_event(event, now)
    return event


def validate_event(event: dict[str, Any], now: int | None = None) -> None:
    now = int(time.time()) if now is None else int(now)
    kind = event.get("kind")
    if kind not in FIELDS:
        raise ValueError("invalid kind")
    allowed = FIELDS[kind] | (_OUTPUT_EXTRA if kind == "output" else set())
    base = {"v", "module", "kind", "id", "at"}
    if set(event) != base | allowed:
        raise ValueError("event field set mismatch")
    if event["v"] != 1 or event["module"] != MODULE:
        raise ValueError("invalid module/version")
    if not isinstance(event["at"], int) or not 1 <= event["at"] <= now:
        raise ValueError("invalid timestamp")
    if not isinstance(event["id"], str) or len(event["id"]) != 64 or not set(event["id"]) <= set("0123456789abcdef"):
        raise ValueError("invalid id digest")
    for key in FIELDS[kind]:
        value = event.get(key)
        if key == "ok":
            if not isinstance(value, bool):
                raise ValueError("ok must be bool")
        elif key == "action":
            if value not in _ALLOWED_ACTIONS:
                raise ValueError("action must be added/updated")
        elif not isinstance(value, int) or not 0 <= value <= 10**9:
            raise ValueError(f"{key} must be a non-negative integer")
    if kind == "output" and "count" in event:
        count = event["count"]
        if not isinstance(count, int) or not 1 <= count <= 1_000_000:
            raise ValueError("count out of range")


def serialize(event: dict[str, Any]) -> bytes:
    raw = json.dumps(event, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")
    if len(raw) > 1024:
        raise ValueError("event exceeds 1024 bytes")
    return raw


class _LocalReceiver:
    """SQLite-backed local receiver with primary-key dedup (offline tests)."""

    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._lock = threading.Lock()
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS events(
                module TEXT, kind TEXT, id TEXT, at INTEGER, data TEXT,
                PRIMARY KEY(module, kind, id))"""
        )
        self._conn.commit()

    def record(self, event: dict[str, Any]) -> str:
        validate_event(event)
        with self._lock:
            inserted = self._conn.execute(
                "INSERT OR IGNORE INTO events VALUES(?,?,?,?,?)",
                (event["module"], event["kind"], event["id"], event["at"],
                 json.dumps(event, separators=(",", ":"))),
            ).rowcount
            self._conn.commit()
        return "accepted" if inserted else "duplicate"

    def close(self) -> None:
        self._conn.close()


class LocalProdSender:
    """Explicitly-enabled local production transport for 227.

    Sends a framed v1 event to the fixed receiver via ``python3
    ~/project/unirank-status/metrics.py`` on stdin, then re-confirms with
    ``--verify``. Nothing here writes the receiver database directly. Send
    failures are persisted to a JSONL outbox with exponential backoff and
    never raise into the extraction path.

    Delivery is deliberately decoupled from the caller:

    * the outbox is the durable queue — an event is recorded there first, so a
      restart keeps resending whatever was not confirmed yet;
    * one real receiver write at a time (``_write_lock``, taken non-blocking);
    * at most one real write per second (``min_write_interval``), which keeps
      the fixed receiver's write budget intact under bursts;
    * on emit (``__call__``) exactly the event just emitted is attempted
      (``_pick``) — a live emit is never starved behind a backlog;
    * everything else is drained by ``drain_once`` from the independent
      background thread (:class:`OutboxDrain`, one attempt per second, oldest
      due record first), so a burst does not leave a permanent backlog;
    * a heartbeat older than ``max_heartbeat_age`` is dropped instead of sent:
      it would report a liveness that is already out of date.
    """

    def __init__(self, outbox: str | Path, *, receiver: str = RECEIVER,
                 run: Callable[..., Any] = subprocess.run, now: Callable[[], float] = time.time,
                 timeout: float = 3.0, max_attempts: int = 6,
                 min_write_interval: float = 1.0,
                 max_heartbeat_age: float = MAX_HEARTBEAT_AGE):
        self.outbox = Path(outbox)
        self.outbox.parent.mkdir(parents=True, exist_ok=True)
        self.receiver = receiver
        self._run = run
        self._now = now
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.min_write_interval = float(min_write_interval)
        self.max_heartbeat_age = float(max_heartbeat_age)
        # Outbox read/modify/write mutex (cheap, never held during a write).
        self._state_lock = threading.Lock()
        # Single-flight mutex for the actual receiver write.
        self._write_lock = threading.Lock()
        self._last_write = float("-inf")

    def _command(self, verify: bool) -> list[str]:
        # Split the fixed command without a shell; ``~`` expands locally and is
        # never interpreted from an environment variable.
        parts = self.receiver.split()
        if not parts or parts[0] != "python3":
            raise ValueError("receiver must be invoked with python3")
        path = os.path.expanduser(parts[-1])
        if not path.startswith(os.path.expanduser("~")):
            raise ValueError("receiver must live under the operator home directory")
        return ["python3", path] + (["--verify"] if verify else [])

    def _deliver_raw(self, raw: bytes) -> str:
        try:
            result = self._run(self._command(False), input=raw, capture_output=True,
                               timeout=self.timeout)
            if result.returncode or result.stdout.strip() not in (b"accepted", b"duplicate"):
                return "unconfirmed"
            check = self._run(self._command(True), input=raw, capture_output=True,
                              timeout=self.timeout)
            if check.returncode or check.stdout.strip() != b"verified":
                return "unconfirmed"
            return result.stdout.strip().decode() + "_verified"
        except (OSError, subprocess.SubprocessError, ValueError):
            return "unconfirmed"

    def _read_outbox(self) -> list[dict[str, Any]]:
        if not self.outbox.is_file():
            return []
        items = []
        for line in self.outbox.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    items.append(json.loads(line))
                except ValueError:
                    continue
        return items

    def _write_outbox(self, items: list[dict[str, Any]]) -> None:
        tmp = self.outbox.with_name(self.outbox.name + ".tmp")
        tmp.write_text("".join(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n"
                               for i in items), encoding="utf-8")
        os.replace(tmp, self.outbox)

    def _queue(self, event: dict[str, Any]) -> str:
        """Record the event in the durable outbox (idempotent by content)."""
        raw = serialize(event)
        digest = hashlib.sha256(raw).hexdigest()
        with self._state_lock:
            items = self._read_outbox()
            if not any(i.get("id") == digest for i in items):
                items.append({"id": digest, "raw": raw.decode("utf-8"),
                              "attempts": 0, "next_at": 0.0})
                self._write_outbox(items)
        return digest

    def _is_due(self, item: dict[str, Any], now: float) -> bool:
        return (float(item.get("next_at", 0.0)) <= now
                and int(item.get("attempts", 0)) < self.max_attempts)

    def _stale(self, item: dict[str, Any], now: float) -> bool:
        """A heartbeat that no longer describes the current liveness."""
        return self._stale_raw(str(item.get("raw", "")), now)

    def _stale_raw(self, raw: str, now: float) -> bool:
        if self.max_heartbeat_age <= 0:
            return False
        try:
            event = json.loads(raw)
        except ValueError:
            return False
        if event.get("kind") != "heartbeat":
            return False
        at = event.get("at")
        if not isinstance(at, int):
            return False
        return (now - at) > self.max_heartbeat_age

    def _pick(self, items: list[dict[str, Any]], digest: str, now: float) -> dict[str, Any] | None:
        """Emit-time pick: only the event just emitted, and only if it is due.

        Called exclusively from :meth:`__call__`. The backlog is *not* taken
        here — a live emit must not be replaced by an older queued record, and
        an emit must not race the drain for an unrelated event.
        """
        for item in items:
            if item.get("id") == digest:
                return item if self._is_due(item, now) else None
        return None

    def _pick_due(self, items: list[dict[str, Any]], now: float) -> dict[str, Any] | None:
        """Drain-time pick: the earliest due record (never one in backoff)."""
        due = [i for i in items if self._is_due(i, now)]
        if not due:
            return None
        return min(due, key=lambda i: float(i.get("next_at", 0.0)))

    def _settle(self, target: dict[str, Any], result: str) -> None:
        with self._state_lock:
            kept = []
            for item in self._read_outbox():
                if item.get("id") != target.get("id"):
                    kept.append(item)
                    continue
                if result.endswith("_verified"):
                    continue  # delivered and re-confirmed: drop it
                if result in ("disabled", "unconfigured"):
                    kept.append(item)
                    continue
                item["attempts"] = int(item.get("attempts", 0)) + 1
                item["next_at"] = self._now() + min(300.0, 2.0 ** item["attempts"])
                kept.append(item)
            self._write_outbox(kept)

    def _budget_free(self, moment: float) -> bool:
        return (moment - self._last_write) >= self.min_write_interval

    def _deliver_target(self, target: dict[str, Any]) -> str:
        """One real write + ``--verify`` re-confirmation, then settle."""
        result = self._deliver_raw(str(target.get("raw", "")).encode("utf-8"))
        self._settle(target, result)
        return result

    def __call__(self, event: dict[str, Any]) -> str:
        try:
            digest = self._queue(event)
        except Exception:
            return "unconfirmed"
        if not self._write_lock.acquire(blocking=False):
            # A real write is already in flight (emit or drain); never wait.
            return "queued"
        try:
            moment = self._now()
            if not self._budget_free(moment):
                return "queued"
            with self._state_lock:
                # Emit-time pick: strictly the event just emitted. The backlog
                # is the drain's job, so a live event is never displaced by an
                # older queued record and the two never write out of order.
                target = self._pick(self._read_outbox(), digest, moment)
            if target is None:
                return "queued"
            self._last_write = moment
            return self._deliver_target(target)
        except Exception:
            return "unconfirmed"
        finally:
            self._write_lock.release()

    def drain_once(self) -> str:
        """One background outbox attempt: deliver the earliest due record.

        Shares ``_write_lock`` (single flight, non-blocking) and the same
        one-write-per-second budget as :meth:`__call__`, so a burst backlog and
        a live emit can never write the receiver at the same time. Returns
        ``idle`` when nothing is due, ``busy`` when a write is in flight and
        ``throttled`` when the per-second budget is already spent.
        """
        if not self._write_lock.acquire(blocking=False):
            return "busy"
        try:
            moment = self._now()
            if not self._budget_free(moment):
                return "throttled"
            with self._state_lock:
                items = self._read_outbox()
                kept = [i for i in items if not self._stale(i, moment)]
                if len(kept) != len(items):
                    self._write_outbox(kept)  # expired heartbeat: never sent
                target = self._pick_due(kept, moment)
            if target is None:
                return "idle"
            self._last_write = moment
            return self._deliver_target(target)
        except Exception:
            return "unconfirmed"
        finally:
            self._write_lock.release()

    def pending(self) -> int:
        try:
            with self._state_lock:
                return len(self._read_outbox())
        except OSError:
            return 0

    def due(self) -> int:
        """Number of queued records that may be written right now."""
        try:
            moment = self._now()
            with self._state_lock:
                return len([i for i in self._read_outbox()
                            if not self._stale(i, moment) and self._is_due(i, moment)])
        except OSError:
            return 0


class OutboxDrain:
    """Independent background drain for the local production outbox.

    One delivery attempt per ``interval`` (one second by default), each attempt
    handing the earliest due record to :meth:`LocalProdSender.drain_once`. The
    thread never holds the sender's write lock between attempts, so a
    several-minute model call cannot stall it and it cannot stall a live emit.

    ``stop`` is bounded: it signals, then joins for at most ``stop_timeout``
    (a write already handed to the receiver is allowed to finish) and reports
    whether the thread really ended.
    """

    def __init__(self, sender: LocalProdSender, *, interval: float = DRAIN_SECONDS,
                 stop_timeout: float = 5.0):
        self.sender = sender
        self.interval = max(0.05, float(interval))
        self.stop_timeout = float(stop_timeout)
        self.attempts = 0
        self.delivered = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                outcome = self.sender.drain_once()
            except Exception:
                outcome = "unconfirmed"
            self.attempts += 1
            if str(outcome).endswith("_verified"):
                self.delivered += 1
            if self._stop.wait(self.interval):
                break

    def start(self) -> "OutboxDrain":
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="status-outbox-drain",
                                            daemon=True)
            self._thread.start()
        return self

    def stop(self) -> bool:
        """Bounded shutdown: True when the thread ended within the timeout."""
        self._stop.set()
        thread = self._thread
        if thread is None:
            return True
        thread.join(self.stop_timeout)
        return not thread.is_alive()


class Emitter:
    """Status emitter with pluggable transport; failures are isolated."""

    def __init__(self, transport: str = "disabled", *, db_path: str | Path | None = None,
                 event_log_path: str | Path | None = None, outbox_path: str | Path | None = None,
                 now: Callable[[], float] = time.time, sender=None):
        if transport not in {"disabled", "local", "localprod", "ssh"}:
            raise ValueError("invalid transport")
        self.transport = transport
        self._now = now
        self._sender = sender
        self._local: _LocalReceiver | None = None
        self.counts: dict[str, int] = {}
        self.events: list[dict[str, Any]] = []
        self._book_lock = threading.Lock()
        # One event id keeps the timestamp of its first emit, so a repeat (the
        # heartbeat thread and a pass both beating in one bucket) is byte
        # identical instead of a same-id/different-`at` duplicate.
        self._at_lock = threading.Lock()
        self._at_by_id: dict[tuple[str, str], int] = {}
        self._event_log = Path(event_log_path) if event_log_path else None
        if transport == "local":
            self._local = _LocalReceiver(db_path or Path(".") / "status" / "events.db")
        if transport == "localprod" and sender is None:
            self._sender = LocalProdSender(
                outbox_path or Path(".") / "status-outbox.local.jsonl", now=now)

    def _send(self, event: dict[str, Any]) -> str:
        try:
            if self.transport == "disabled":
                return "disabled"
            if self.transport == "local":
                return self._local.record(event)  # type: ignore[union-attr]
            if self.transport == "localprod":
                return self._sender(event) if self._sender is not None else "unconfigured"
            # ssh: delegate to the existing trusted transport when configured.
            if self._sender is not None:
                return self._sender(event)
            return "unconfigured"
        except Exception:
            return "unconfirmed"

    def _emit(self, kind: str, stable_id: str, at: int | None = None, **values: Any) -> str:
        key = (kind, stable_id)
        with self._at_lock:
            if at is None:
                at = self._at_by_id.get(key, int(self._now()))
                self._at_by_id[key] = at
        event = build_event(kind, stable_id, at=int(at), **values)
        outcome = self._send(event)
        with self._book_lock:
            self.counts[outcome] = self.counts.get(outcome, 0) + 1
            self.events.append(dict(event, outcome=outcome))
        if self._event_log is not None:
            self._event_log.parent.mkdir(parents=True, exist_ok=True)
            with self._event_log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")) + "\n")
        return outcome

    def heartbeat(self, active: int, backlog: int, bucket: int | None = None) -> str:
        # One heartbeat per 30s bucket: the id carries the bucket so independent
        # heartbeats are not deduplicated into a single stale row, and the first
        # timestamp seen for a bucket is reused so a repeat is byte identical.
        bucket = int(self._now() // HEARTBEAT_SECONDS) if bucket is None else int(bucket)
        return self._emit("heartbeat", f"heartbeat:{bucket}",
                          active=active, backlog=backlog)

    def task(self, ok: bool, stable_id: str) -> str:
        return self._emit("task", stable_id, ok=ok)

    def usage(self, tokens: int, stable_id: str) -> str:
        return self._emit("usage", stable_id, tokens=tokens)

    def output(self, action: str, count: int, stable_id: str) -> str:
        return self._emit("output", stable_id, action=action, count=count)

    def flush(self) -> dict[str, int]:
        return dict(self.counts)

    def close(self) -> None:
        if self._local is not None:
            self._local.close()
