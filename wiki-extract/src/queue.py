"""Durable 227 extraction queue with leases, retry backoff and isolation.

The queue is SQLite-backed so it survives process restarts. A consumer claims
a message with a lease; if the worker dies before acknowledgement the lease
expires and the message becomes pending again. Repeated failures move a
message to the dead-letter partition instead of retrying forever.

Concurrency: a single conservative in-flight limit is enforced by the consumer
(:mod:`src.consumer`); the queue itself stores one row per QID and dedupes by
QID. No self-scheduled timer lives here — cadence is driven by the Orca
automation layer invoking the CLI.

No credential, token or raw roster payload is logged here; the queue stores
only what the extraction contract needs.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

PENDING = "pending"
LEASED = "leased"
DONE = "done"
FAILED = "failed"
DEAD = "dead"

STATUSES = (PENDING, LEASED, DONE, FAILED, DEAD)


def digest_item(item: dict[str, Any], extraction_version: str) -> str:
    payload = {
        "qid": item["qid"],
        "expected_name": item.get("expected_name"),
        "forced_primary_language": item.get("forced_primary_language"),
        "revisions": item.get("revisions", {}),
        "extraction_version": extraction_version,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def backoff_seconds(attempt: int, base: float = 2.0, cap: float = 300.0) -> float:
    """Deterministic exponential backoff, capped. Attempt is 0-based."""
    return min(base * (2 ** max(0, attempt)), cap)


@dataclass(frozen=True)
class QueueMessage:
    qid: str
    expected_name: str | None
    forced_primary_language: str | None
    reason: str | None
    revisions: dict[str, int]
    status: str
    lease_owner: str | None
    lease_expires_at: float | None
    attempts: int
    max_attempts: int
    last_error: str | None
    digest: str
    first_seen: float
    updated_at: float
    last_extraction_version: str | None
    last_revisions: dict[str, int]
    defer_count: int = 0
    lease_token: str | None = None
    lease_generation: int = 0

    def as_input(self) -> dict[str, Any]:
        item: dict[str, Any] = {"qid": self.qid}
        if self.expected_name:
            item["expected_name"] = self.expected_name
        if self.forced_primary_language:
            item["forced_primary_language"] = self.forced_primary_language
        if self.reason:
            item["reason"] = self.reason
        if self.revisions:
            item["revisions"] = self.revisions
        return item


class DurableQueue:
    def __init__(self, state_dir: str | Path, *, max_attempts: int = 3,
                 lease_seconds: float = 300.0, now: Callable[[], float] = time.time):
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.state_dir / "queue.db"
        self.max_attempts = max_attempts
        self.lease_seconds = lease_seconds
        self._now = now
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS messages(
                qid TEXT PRIMARY KEY,
                expected_name TEXT,
                forced_primary_language TEXT,
                reason TEXT,
                revisions TEXT NOT NULL,
                status TEXT NOT NULL,
                lease_owner TEXT,
                lease_expires_at REAL,
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL,
                last_error TEXT,
                digest TEXT NOT NULL,
                first_seen REAL NOT NULL,
                updated_at REAL NOT NULL,
                last_extraction_version TEXT,
                last_revisions TEXT,
                defer_count INTEGER NOT NULL DEFAULT 0,
                lease_token TEXT,
                lease_generation INTEGER NOT NULL DEFAULT 0
            )"""
        )
        columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(messages)")}
        if "defer_count" not in columns:
            self._conn.execute(
                "ALTER TABLE messages ADD COLUMN defer_count INTEGER NOT NULL DEFAULT 0"
            )
        if "lease_token" not in columns:
            self._conn.execute("ALTER TABLE messages ADD COLUMN lease_token TEXT")
        if "lease_generation" not in columns:
            self._conn.execute(
                "ALTER TABLE messages ADD COLUMN lease_generation INTEGER NOT NULL DEFAULT 0"
            )
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON messages(status)")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_lease_token ON messages(lease_token)")
        # Global throttle (HTTP 429 / Retry-After) shared across every school in
        # this queue. Persisted so a restart cannot bypass the wait.
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # -- enqueue ----------------------------------------------------------

    def enqueue(self, items: list[dict[str, Any]], extraction_version: str,
                *, insert_only: bool = False) -> dict[str, int]:
        """Idempotent enqueue.

        A finished message is requeued only when its pinned revisions or the
        extraction version changed. A repeat enqueue of the *same* digest never
        resets a pending retry/backoff, a live lease or a dead letter: those
        states are only advanced by the consumer. A live lease is never
        overwritten even when the digest changed (the running worker owns it);
        the refresh is recorded so the next scan after ack picks it up.

        ``insert_only`` is the discovery-deferred scan: the roster carries no
        revisions, so a rescan must never reinterpret a finished row as changed
        work. Only genuinely new QIDs are inserted; existing rows keep their
        status, attempts and lease, and merely get still-missing descriptive
        fields backfilled (never re-confirmed ones, which would cost a re-run).
        """
        counts = {"added": 0, "updated": 0, "unchanged": 0}
        now = self._now()
        seen: set[str] = set()
        for item in items:
            qid = item["qid"]
            if qid in seen:  # one row per QID, first roster entry wins
                continue
            seen.add(qid)
            revision_map = dict(item.get("revisions", {}) or {})
            digest = digest_item(item, extraction_version)
            row = self._conn.execute("SELECT * FROM messages WHERE qid=?", (qid,)).fetchone()
            if row is None:
                self._conn.execute(
                    """INSERT INTO messages(qid, expected_name, forced_primary_language, reason,
                       revisions, status, lease_owner, lease_expires_at, attempts, max_attempts,
                       last_error, digest, first_seen, updated_at, last_extraction_version,
                       last_revisions)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (qid, item.get("expected_name"), item.get("forced_primary_language"),
                     item.get("reason"), json.dumps(revision_map, sort_keys=True), PENDING, None, None,
                     0, self.max_attempts, None, digest, now, now, None, None),
                )
                counts["added"] += 1
                continue

            if insert_only:
                self._backfill(row, item, now)
                counts["unchanged"] += 1
                continue

            current_revisions = json.loads(row["revisions"] or "{}")
            last_revisions = json.loads(row["last_revisions"] or "{}")
            if row["status"] == DONE:
                # Only what was actually extracted matters: the pinned revisions
                # and the extraction version. A roster display name arriving
                # later is not new work and must not trigger another run.
                same = (last_revisions == revision_map
                        and row["last_extraction_version"] == extraction_version)
            else:
                # Pending/leased/dead: compare against the *current* payload so a
                # repeat enqueue of the same work is a strict no-op.
                same = row["digest"] == digest and current_revisions == revision_map
            if same:
                # Same work as already recorded: never reset backoff/lease/dead.
                counts["unchanged"] += 1
                continue

            if row["status"] == LEASED and (row["lease_expires_at"] or 0) > now:
                # A live lease owns this row; do not clobber its work.
                counts["leased_skipped"] = counts.get("leased_skipped", 0) + 1
                continue

            if row["status"] == DEAD:
                # Keep the dead letter (operator decides), but record the new payload.
                self._conn.execute(
                    """UPDATE messages SET expected_name=?, forced_primary_language=?, reason=?,
                       revisions=?, digest=?, updated_at=? WHERE qid=?""",
                    (item.get("expected_name"), item.get("forced_primary_language"), item.get("reason"),
                     json.dumps(revision_map, sort_keys=True), digest, now, qid),
                )
                counts["dead_updated"] = counts.get("dead_updated", 0) + 1
                continue

            # Genuinely changed work (new revision / extraction upgrade): requeue
            # with a fresh attempt budget and no stale lease.
            self._conn.execute(
                """UPDATE messages SET expected_name=?, forced_primary_language=?, reason=?,
                   revisions=?, status=?, lease_owner=?, lease_expires_at=?, lease_token=NULL,
                   lease_generation=COALESCE(lease_generation, 0)+1, attempts=0,
                   digest=?, updated_at=?, last_error=? WHERE qid=?""",
                (item.get("expected_name"), item.get("forced_primary_language"), item.get("reason"),
                 json.dumps(revision_map, sort_keys=True), PENDING, None, None, digest, now, None, qid),
            )
            counts["updated"] += 1
        self._conn.commit()
        return counts

    def _backfill(self, row: sqlite3.Row, item: dict[str, Any], now: float) -> None:
        """Fill still-missing descriptive fields only; never overwrite confirmed ones."""
        updates: dict[str, Any] = {}
        for column in ("expected_name", "forced_primary_language", "reason"):
            if row[column] in (None, "") and item.get(column):
                updates[column] = item[column]
        if not updates:
            return
        sets = ", ".join(f"{column}=?" for column in updates)
        self._conn.execute(
            f"UPDATE messages SET {sets}, updated_at=? WHERE qid=?",  # noqa: S608 - fixed columns
            (*updates.values(), now, row["qid"]),
        )

    # -- claiming / acknowledgement --------------------------------------

    def _row_to_message(self, row: sqlite3.Row) -> QueueMessage:
        return QueueMessage(
            qid=row["qid"], expected_name=row["expected_name"],
            forced_primary_language=row["forced_primary_language"], reason=row["reason"],
            revisions=json.loads(row["revisions"] or "{}"), status=row["status"],
            lease_owner=row["lease_owner"], lease_expires_at=row["lease_expires_at"],
            attempts=row["attempts"], max_attempts=row["max_attempts"],
            last_error=row["last_error"], digest=row["digest"], first_seen=row["first_seen"],
            updated_at=row["updated_at"], last_extraction_version=row["last_extraction_version"],
            last_revisions=json.loads(row["last_revisions"] or "{}"),
            defer_count=row["defer_count"] if "defer_count" in row.keys() else 0,
            lease_token=row["lease_token"] if "lease_token" in row.keys() else None,
            lease_generation=(row["lease_generation"]
                               if "lease_generation" in row.keys() else 0) or 0,
        )

    def recover_expired(self) -> int:
        now = self._now()
        cur = self._conn.execute(
            """UPDATE messages
               SET status=?, lease_owner=?, lease_expires_at=?, lease_token=NULL,
                   lease_generation=COALESCE(lease_generation, 0)+1
               WHERE status=? AND lease_expires_at IS NOT NULL AND lease_expires_at < ?""",
            (PENDING, None, None, LEASED, now),
        )
        self._conn.commit()
        return cur.rowcount

    def _lease_predicate(self, qid: str, now: float, *, owner: str | None = None,
                         lease_token: str | None = None) -> tuple[str, list[Any]]:
        """Atomic ownership + unexpired-lease predicate for terminal commits."""
        clauses = [
            "qid=?",
            "status=?",
            "lease_expires_at IS NOT NULL",
            "lease_expires_at >= ?",
        ]
        params: list[Any] = [qid, LEASED, now]
        if owner is not None:
            clauses.append("lease_owner=?")
            params.append(owner)
        if lease_token is not None:
            clauses.append("lease_token=?")
            params.append(lease_token)
        return " AND ".join(clauses), params

    def lease_active(self, qid: str, *, owner: str | None = None,
                     lease_token: str | None = None) -> bool:
        predicate, params = self._lease_predicate(
            qid, self._now(), owner=owner, lease_token=lease_token
        )
        row = self._conn.execute(
            f"SELECT 1 FROM messages WHERE {predicate} LIMIT 1", params
        ).fetchone()
        return row is not None

    def protect_artifact_promotion(self, qid: str, *, owner: str | None = None,
                                   lease_token: str | None = None,
                                   grace_seconds: float = 30.0) -> int | None:
        """Extend a live lease only for the local artifact promotion window.

        Returns the fenced lease generation, or ``None`` when the caller's
        generation/credential is no longer the active lease.  The extension is a
        short bounded grace for filesystem rename/fsync, not a renewal of model
        or network work.
        """
        now = self._now()
        predicate, params = self._lease_predicate(
            qid, now, owner=owner, lease_token=lease_token
        )
        grace_until = now + max(0.0, float(grace_seconds))
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                f"SELECT lease_generation FROM messages WHERE {predicate}", params
            ).fetchone()
            if row is None:
                self._conn.rollback()
                return None
            self._conn.execute(
                "UPDATE messages SET lease_expires_at=MAX(lease_expires_at, ?), updated_at=? "
                f"WHERE {predicate}",
                [grace_until, now, *params],
            )
            self._conn.commit()
            return int(row["lease_generation"] or 0)
        except Exception:
            self._conn.rollback()
            raise

    def set_throttle(self, seconds: float) -> float:
        """Defer *all* claims for ``seconds`` (HTTP 429 / Retry-After, cross-task)."""
        until = self._now() + max(0.0, float(seconds))
        self._conn.execute(
            "INSERT INTO meta(key, value) VALUES('throttle_until', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (repr(until),),
        )
        self._conn.commit()
        return until

    def throttle_until(self) -> float:
        row = self._conn.execute("SELECT value FROM meta WHERE key='throttle_until'").fetchone()
        try:
            return float(row["value"]) if row else 0.0
        except (TypeError, ValueError):
            return 0.0

    def next_due(self) -> float | None:
        """Earliest time the next pending message becomes claimable (None = none)."""
        row = self._conn.execute(
            "SELECT MIN(COALESCE(lease_expires_at, 0)) AS at FROM messages WHERE status=?",
            (PENDING,),
        ).fetchone()
        if row is None or row["at"] is None:
            return None
        return max(float(row["at"]), self.throttle_until())

    def claim(self, owner: str, lease_seconds: float | None = None) -> QueueMessage | None:
        """Atomically lease one *due* pending message.

        A pending row whose backoff has not elapsed (``lease_expires_at`` in the
        future) is not claimable. A global throttle defers every claim. The
        select-and-update runs inside ``BEGIN IMMEDIATE`` so two consumer
        processes cannot lease the same row.
        """
        lease = lease_seconds if lease_seconds is not None else self.lease_seconds
        now = self._now()
        if self.throttle_until() > now:
            return None
        token = uuid.uuid4().hex
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            # Expiry recovery and selection are one write transaction so a
            # reclaim cannot race a late terminal commit from the old owner.
            self._conn.execute(
                """UPDATE messages
                   SET status=?, lease_owner=?, lease_expires_at=?, lease_token=NULL,
                       lease_generation=COALESCE(lease_generation, 0)+1
                   WHERE status=? AND lease_expires_at IS NOT NULL AND lease_expires_at < ?""",
                (PENDING, None, None, LEASED, now),
            )
            row = self._conn.execute(
                "SELECT * FROM messages WHERE status=? "
                "AND (lease_expires_at IS NULL OR lease_expires_at <= ?) "
                "ORDER BY first_seen ASC LIMIT 1",
                (PENDING, now),
            ).fetchone()
            if row is None:
                self._conn.commit()
                return None
            generation = int(row["lease_generation"] or 0) + 1
            self._conn.execute(
                """UPDATE messages
                   SET status=?, lease_owner=?, lease_expires_at=?, lease_token=?,
                       lease_generation=?, updated_at=? WHERE qid=?""",
                (LEASED, owner, now + lease, token, generation, now, row["qid"]),
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return self._row_to_message(self._conn.execute("SELECT * FROM messages WHERE qid=?",
                                                       (row["qid"],)).fetchone())

    def ack(self, qid: str, extraction_version: str, revisions: dict[str, int],
            owner: str | None = None, digest: str | None = None,
            lease_token: str | None = None) -> bool:
        """Mark done. With ``owner`` set the lease must still belong to it.

        ``digest`` lets discovery-refreshed revisions become the row's new
        identity, so the next idempotent scan compares against what was actually
        extracted instead of the older scan payload.
        """
        now = self._now()
        predicate, lease_params = self._lease_predicate(
            qid, now, owner=owner, lease_token=lease_token
        )
        sql = ("UPDATE messages SET status=?, lease_owner=?, lease_expires_at=?, lease_token=NULL, "
               "attempts=0, last_error=?, updated_at=?, last_extraction_version=?, last_revisions=?")
        params: list[Any] = [DONE, None, None, None, now, extraction_version,
                             json.dumps(dict(revisions), sort_keys=True)]
        if digest is not None:
            sql += ", digest=?"
            params.append(digest)
            sql += ", revisions=?"
            params.append(json.dumps(dict(revisions), sort_keys=True))
        sql += f" WHERE {predicate}"
        params.extend(lease_params)
        cur = self._conn.execute(sql, params)
        self._conn.commit()
        return cur.rowcount == 1

    def nack(self, qid: str, error: str, backoff: float | None = None,
             owner: str | None = None, lease_token: str | None = None) -> str:
        """Release with exponential backoff, or dead-letter after max attempts.

        With ``owner``/``lease_token`` set, a stale or reclaimed worker cannot
        release another generation's lease.  Expiry is checked atomically in the
        UPDATE/WHERE path.  ``backoff`` (e.g. HTTP Retry-After) also opens a
        global throttle so the next school cannot fire before the deferral.
        """
        now = self._now()
        predicate, lease_params = self._lease_predicate(
            qid, now, owner=owner, lease_token=lease_token
        )
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                f"SELECT attempts, max_attempts FROM messages WHERE {predicate}",
                lease_params,
            ).fetchone()
            if row is None:
                self._conn.rollback()
                current = self._conn.execute(
                    "SELECT status FROM messages WHERE qid=?", (qid,)
                ).fetchone()
                return current["status"] if current else PENDING

            attempts = int(row["attempts"] or 0) + 1
            if attempts >= int(row["max_attempts"] or self.max_attempts):
                status = DEAD
                lease_expires = None
            else:
                status = PENDING
                delay = backoff if backoff is not None else backoff_seconds(attempts)
                lease_expires = now + max(0.0, delay)
            cur = self._conn.execute(
                """UPDATE messages
                   SET status=?, attempts=?, lease_owner=?, lease_expires_at=?,
                       lease_token=NULL, last_error=?, updated_at=?
                   WHERE qid=? AND status=? AND lease_expires_at >= ?
                         AND (? IS NULL OR lease_owner=?)
                         AND (? IS NULL OR lease_token=?)""",
                [status, attempts, None, lease_expires, str(error)[:300], now, qid,
                 LEASED, now, owner, owner, lease_token, lease_token],
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        if cur.rowcount != 1:
            current = self._conn.execute(
                "SELECT status FROM messages WHERE qid=?", (qid,)
            ).fetchone()
            return current["status"] if current else PENDING
        if backoff is not None and backoff > 0 and status == PENDING:
            self.set_throttle(backoff)
        return status

    def defer_cache_contention(self, qid: str, error: str, *,
                              retry_after: float | None = None,
                              owner: str | None = None,
                              lease_token: str | None = None,
                              category: str = "cache_lock") -> str:
        """Delay a leased message because a shared cache resource was busy.

        This is intentionally not :meth:`nack`: cache-lock contention is an
        execution-environment wait, so ``attempts``/``max_attempts`` and dead
        lettering are untouched.  ``defer_count`` is retained for sampling and
        alerting.  The delay is row-local; no global HTTP throttle is set.

        Owner fencing matches :meth:`nack`, so a worker whose lease has moved
        on cannot reschedule the new generation.
        """
        now = self._now()
        predicate, lease_params = self._lease_predicate(
            qid, now, owner=owner, lease_token=lease_token
        )
        tagged_error = f"CACHE_BUSY[{category}] {error}"[:300]
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                f"SELECT defer_count FROM messages WHERE {predicate}", lease_params
            ).fetchone()
            if row is None:
                self._conn.rollback()
                current = self._conn.execute(
                    "SELECT status FROM messages WHERE qid=?", (qid,)
                ).fetchone()
                return current["status"] if current else PENDING

            deferred = int(row["defer_count"] or 0) + 1
            if retry_after is None:
                retry_after = min(300.0, 5.0 * (2 ** min(deferred - 1, 6)))
            lease_expires = now + max(0.0, float(retry_after))
            cur = self._conn.execute(
                """UPDATE messages
                   SET status=?, lease_owner=?, lease_expires_at=?, lease_token=NULL,
                       defer_count=?, last_error=?, updated_at=?
                   WHERE qid=? AND status=? AND lease_expires_at >= ?
                         AND (? IS NULL OR lease_owner=?)
                         AND (? IS NULL OR lease_token=?)""",
                [PENDING, None, lease_expires, deferred, tagged_error, now, qid,
                 LEASED, now, owner, owner, lease_token, lease_token],
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        if cur.rowcount != 1:
            current = self._conn.execute(
                "SELECT status FROM messages WHERE qid=?", (qid,)
            ).fetchone()
            return current["status"] if current else PENDING
        return PENDING

    # Leo-facing short alias for the queue delay contract.
    def defer(self, qid: str, reason: str, retry_after: float | None = None,
              owner: str | None = None, lease_token: str | None = None, *,
              category: str = "cache_lock") -> str:
        return self.defer_cache_contention(
            qid, reason, retry_after=retry_after, owner=owner,
            lease_token=lease_token, category=category
        )

    def requeue_dead(self) -> int:
        cur = self._conn.execute(
            "UPDATE messages SET status=?, attempts=0, last_error=?, lease_owner=?, lease_expires_at=? "
            "WHERE status=?", (PENDING, None, None, None, DEAD)
        )
        self._conn.commit()
        return cur.rowcount

    # -- introspection / rollback ----------------------------------------

    def get(self, qid: str) -> QueueMessage | None:
        row = self._conn.execute("SELECT * FROM messages WHERE qid=?", (qid,)).fetchone()
        return self._row_to_message(row) if row else None

    def counts(self) -> dict[str, int]:
        rows = self._conn.execute("SELECT status, COUNT(*) AS n FROM messages GROUP BY status").fetchall()
        out = {s: 0 for s in STATUSES}
        for row in rows:
            out[row["status"]] = row["n"]
        return out

    def health(self) -> dict[str, Any]:
        now = self._now()
        counts = self.counts()
        stale = self._conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE status=? AND lease_expires_at IS NOT NULL "
            "AND lease_expires_at < ?", (LEASED, now),
        ).fetchone()["n"]
        active = self._conn.execute(
            "SELECT DISTINCT lease_owner FROM messages WHERE status=?", (LEASED,)
        ).fetchall()
        cache_defers = self._conn.execute(
            "SELECT COALESCE(SUM(defer_count), 0) AS n FROM messages"
        ).fetchone()["n"]
        return {
            "status": "ok" if counts[DEAD] == 0 or counts[PENDING] + counts[LEASED] == 0 else "degraded",
            "counts": counts,
            "backlog": counts[PENDING] + counts[LEASED],
            "stale_leases": stale,
            "cache_defers": int(cache_defers or 0),
            "active_owners": [r["lease_owner"] for r in active if r["lease_owner"]],
            "checked_at": now,
        }

    def rollback(self, extraction_version: str | None = None) -> dict[str, int]:
        """Return finished messages to pending for a re-run / rollback.

        When ``extraction_version`` is given, only messages last extracted at
        that version are rolled back; otherwise all done messages roll back.
        Leases and transient failures are cleared; dead-lettered messages are
        untouched unless :meth:`requeue_dead` is called.
        """
        now = self._now()
        if extraction_version is None:
            cur = self._conn.execute(
                """UPDATE messages SET status=?, lease_owner=?, lease_expires_at=?, updated_at=?
                   WHERE status=?""", (PENDING, None, None, now, DONE)
            )
        else:
            cur = self._conn.execute(
                """UPDATE messages SET status=?, lease_owner=?, lease_expires_at=?, updated_at=?
                   WHERE status=? AND last_extraction_version=?""",
                (PENDING, None, None, now, DONE, extraction_version),
            )
        self._conn.commit()
        return {"rolled_back": cur.rowcount}

    def pending_inputs(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM messages WHERE status IN (?, ?) ORDER BY first_seen ASC", (PENDING, LEASED)
        ).fetchall()
        return [self._row_to_message(r).as_input() for r in rows]
