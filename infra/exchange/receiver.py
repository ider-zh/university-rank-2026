"""One receipt ledger per install root. All writers use the same generation."""

import os
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from .bundle import Batch, directory, encode, path, publish, regular, require, sha, sync, token


@dataclass(frozen=True)
class Stream:
    domain: str
    partition: str
    producer: str
    contract: str

    def key(self):
        return encode([token(x) for x in (self.domain, self.partition, self.producer, self.contract)])


@dataclass(frozen=True)
class Review:
    rows: int
    revisions: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class State:
    epoch: int
    writer: str | None
    sequence: int
    withdrawal: int
    revision: int
    current: str | None


def receipt(batch):
    return encode(dict(batch=batch.id, version=batch.version, through=batch.last,
                       withdrawal=batch.withdrawal))


def acknowledge(data, expected, raw):
    batch = Batch.read(path(data, "exchange/outgoing/" + sha(expected)), expected)
    require(raw == receipt(batch), "unmatched receipt")
    publish(path(data, f"exchange/outgoing/{expected}.ack.json"), raw)


class Receiver:
    def __init__(self, data: Path, root: Path, stream: Stream, review: Callable[[Path, Batch], Review]):
        self.data = data
        self.root = directory(root)
        self.stream = stream
        self.review = review
        self.ledger = path(root, "exchange.sqlite")
        self.releases = directory(path(root, "releases"))

    @property
    def pointer(self):
        return self.root / "current"

    def initialize(self, writer, *, through=0, withdrawal=0):
        require(all(type(n) is int and 0 <= n < 2**63 for n in (through, withdrawal)),
                "invalid checkpoint")
        require(not self.ledger.exists() and not os.path.lexists(self.pointer)
                and not any(self.releases.iterdir()), "expected empty installation")
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE state(stream BLOB, epoch INTEGER, writer TEXT, seq INTEGER, floor INTEGER);
                CREATE TABLE inbox(id TEXT PRIMARY KEY, version TEXT UNIQUE, name TEXT UNIQUE,
                                   seq INTEGER UNIQUE, floor INTEGER, manifest BLOB);
                CREATE TABLE sources(key TEXT PRIMARY KEY, revision INTEGER);
                CREATE TABLE switches(rev INTEGER PRIMARY KEY, previous TEXT, target TEXT, done INTEGER);
            """)
            db.execute("INSERT INTO state VALUES (?,1,?,?,?)",
                       (self.stream.key(), token(writer), through, withdrawal))
        sync(self.root)

    @contextmanager
    def transaction(self):
        regular(self.ledger)
        with closing(sqlite3.connect(self.ledger, timeout=30)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            stream, epoch, writer, seq, floor = db.execute("SELECT * FROM state").fetchone()
            require(stream == self.stream.key(), "wrong stream")
            switch = db.execute("SELECT rev,previous,target,done FROM switches ORDER BY rev DESC LIMIT 1").fetchone()
            rev, previous, current, done = switch or (0, None, None, True)
            self._reconcile(db, rev, previous, current, done)
            yield db, State(epoch, writer, seq, floor, rev, current)

    def _reconcile(self, db, rev, previous, current, done):
        actual = self._read_pointer()
        if actual != current:
            require(not done and actual == previous,
                    "unexpected current release")
            if current:
                batch = self._stored(db, current)
                batch.check(path(self.releases, current))
                self._write_pointer(current)
            else:
                os.replace(self.pointer, self.root / f"retired-{rev}")
        if not done:
            sync(self.root)
            db.execute("UPDATE switches SET done=1 WHERE rev=?", (rev,))

    def _read_pointer(self):
        if not os.path.lexists(self.pointer):
            return None
        target = os.readlink(self.pointer)
        require(target.startswith("releases/"), "unexpected current release")
        return sha(target[9:])

    def _write_pointer(self, current):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            link = Path(tmp) / "current"
            link.symlink_to("releases/" + current, target_is_directory=True)
            os.replace(link, self.pointer)

    def state(self):
        with self.transaction() as (_, state):
            return state

    def fence(self, epoch):
        with self.transaction() as (db, state):
            require(epoch == state.epoch and state.writer, "stale writer")
            db.execute("UPDATE state SET writer=NULL, epoch=epoch+1")
            return replace(state, epoch=epoch + 1, writer=None)

    def resume(self, stopped: State, writer, *, readable_contracts):
        with self.transaction() as (db, state):
            require(state == stopped and state.writer is None, "stale checkpoint")
            require(self.stream.contract in readable_contracts, "incompatible reader")
            db.execute("UPDATE state SET writer=?", (token(writer),))
            return replace(state, writer=writer)

    @staticmethod
    def _stored(db, name):
        row = db.execute("SELECT id,manifest FROM inbox WHERE name=?", (sha(name),)).fetchone()
        require(row, "unknown release")
        batch = Batch.parse(row[1])
        require(batch.id == row[0], "damaged receipt")
        return batch

    def _install(self, db, packet, batch, name):
        final = path(self.releases, name)
        with tempfile.TemporaryDirectory(dir=self.releases) as tmp:
            stage = Path(tmp) / "releases" / name
            batch.check(packet / "payload")
            batch.copy(packet / "payload", stage)
            review = self.review(stage, batch)
            require(review.rows == batch.rows, "incorrect row count")
            seen = set()
            for key, revision in review.revisions:
                require(key and key not in seen and type(revision) is int and revision >= 0,
                        "invalid source revision")
                seen.add(key)
                result = db.execute("""INSERT INTO sources VALUES (?,?) ON CONFLICT(key)
                    DO UPDATE SET revision=excluded.revision WHERE revision<excluded.revision""",
                                    (key, revision))
                require(result.rowcount == 1, "replayed source revision")
            if final.exists():
                batch.check(final)
            else:
                stage.rename(final)
            sync(self.releases)

    def receive(self, expected, epoch, *, reconcile: Callable[[Path, Batch], None] | None = None):
        packet = path(self.data, "exchange/incoming/" + sha(expected))
        with self.transaction() as (db, state):
            require(epoch == state.epoch and state.writer, "stale writer")
            known = db.execute("SELECT name,manifest FROM inbox WHERE id=?", (expected,)).fetchone()
            if known:
                name = known[0]
                batch = Batch.parse(known[1])
                require(batch.id == expected, "damaged receipt")
                batch.check(path(self.releases, name))
            else:
                batch = Batch.read(packet, expected)
                require(Stream(batch.domain, batch.partition, batch.producer, batch.contract) == self.stream,
                        "wrong stream")
                require(batch.first == state.sequence + 1 and batch.withdrawal >= state.withdrawal,
                        "gap, replay or stale withdrawal")
                name = sha(batch.version) if batch.contract in {"unirank-rosters-v1", "unirank-site-v1"} else expected
                db.execute("INSERT INTO inbox VALUES (?,?,?,?,?,?)",
                           (expected, batch.version, name, batch.last, batch.withdrawal, batch.raw))
                self._install(db, packet, batch, name)
                db.execute("UPDATE state SET seq=?,floor=?", (batch.last, batch.withdrawal))
                if state.current and batch.withdrawal > state.withdrawal:
                    db.execute("INSERT INTO switches VALUES (?,?,NULL,0)", (state.revision + 1, state.current))
            if reconcile:
                reconcile(path(self.releases, name), batch)
        raw = receipt(batch)
        with self.transaction():
            publish(path(self.data, f"exchange/ack/{expected}.json"), raw)
        return raw

    def activate(self, name, expected: State, *, rollback=False):
        with self.transaction() as (db, state):
            require(state.writer and state == expected, "stale activation")
            batch = self._stored(db, name)
            require(batch.withdrawal == state.withdrawal and (rollback or batch.last == state.sequence),
                    "stale release")
            batch.check(path(self.releases, name))
            if state.current != name:
                db.execute("INSERT INTO switches VALUES (?,?,?,0)", (state.revision + 1, state.current, name))
        applied = self.state()
        require(applied.current == name and applied.epoch == expected.epoch, "activation superseded")
        return applied
