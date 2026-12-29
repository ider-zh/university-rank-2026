"""Frozen, explicitly selected files. Transport only the outgoing digest directory."""

import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def token(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,149}", value),
            "invalid identifier")
    return value


def sha(value):
    require(isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value), "invalid digest")
    return value


def path(root: Path, name: str):
    target = root.joinpath(*(token(part) for part in name.split("/")))
    require(target.absolute() == target.resolve(), "linked path")
    return target


def directory(target):
    require(target.absolute() == target.resolve(), "linked directory")
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    return target


def regular(file):
    info = file.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "expected private regular file")
    return file


def sync(directory):
    if os.name == "posix":
        fd = os.open(directory, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def publish(target, data):
    directory(target.parent)
    if target.is_file() and regular(target).read_bytes() == data:
        return
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        file = Path(tmp) / "record"
        with file.open("xb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(file, target)
    sync(target.parent)


@dataclass(frozen=True)
class File:
    name: str
    size: int
    sha256: str

    def __post_init__(self):
        for part in self.name.split("/"):
            token(part)
        require(type(self.size) is int and self.size >= 0, "invalid file size")
        sha(self.sha256)

    @classmethod
    def inspect(cls, root, name):
        with regular(path(root, name)).open("rb") as stream:
            checksum = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(block)
            return cls(name, stream.tell(), checksum.hexdigest())


@dataclass(frozen=True)
class Batch:
    domain: str
    version: str
    partition: str
    producer: str
    contract: str
    commit: str
    upstream: str
    created: str
    first: int
    last: int
    rows: int
    withdrawal: int
    files: tuple[File, ...]

    def __post_init__(self):
        for field in (self.domain, self.version, self.partition, self.producer, self.contract):
            token(field)
        require(re.fullmatch("[0-9a-f]{40}", self.commit), "invalid commit")
        sha(self.upstream)
        require(datetime.fromisoformat(self.created).tzinfo, "missing timestamp offset")
        require(all(type(n) is int and 0 <= n < 2**63 for n in
                    (self.first, self.last, self.rows, self.withdrawal))
                and 0 < self.first <= self.last, "invalid counters")
        names = [item.name for item in self.files]
        require(names and names == sorted(set(names)), "empty or duplicate inventory")

    @property
    def raw(self):
        return encode(asdict(self))

    @property
    def id(self):
        return digest(self.raw)

    @classmethod
    def read(cls, packet, expected):
        require({item.name for item in packet.iterdir()} == {"batch.json", "payload"},
                "unexpected packet inventory")
        raw = regular(path(packet, "batch.json")).read_bytes()
        require(digest(raw) == sha(expected), "unexpected batch")
        return cls.parse(raw)

    @classmethod
    def parse(cls, raw):
        fields = json.loads(raw)
        fields["files"] = tuple(File(**item) for item in fields["files"])
        batch = cls(**fields)
        require(batch.raw == raw, "noncanonical batch")
        return batch

    def check(self, root):
        require(root.absolute() == root.resolve() and root.is_dir(), "invalid payload root")
        names = set()
        for item in root.rglob("*"):
            require(not item.is_symlink(), "linked inventory")
            if not item.is_dir():
                names.add(item.relative_to(root).as_posix())
        require(names == {item.name for item in self.files}, "incomplete or unexpected files")
        for item in self.files:
            require(File.inspect(root, item.name) == item, "changed file")

    def copy(self, source, target):
        for item in self.files:
            output = path(target, item.name)
            directory(output.parent)
            with regular(path(source, item.name)).open("rb") as src, output.open("xb") as dst:
                shutil.copyfileobj(src, dst)
                dst.flush()
                os.fsync(dst.fileno())
        self.check(target)
        for parent, _, _ in os.walk(target, topdown=False):
            sync(parent)


def freeze(data: Path, source: Path, names, **metadata):
    batch = Batch(files=tuple(File.inspect(source, name) for name in sorted(names)), **metadata)
    packet = path(data, "exchange/outgoing/" + batch.id)
    if not packet.exists():
        directory(packet.parent)
        with tempfile.TemporaryDirectory(dir=packet.parent) as tmp:
            stage = Path(tmp) / "packet"
            batch.copy(source, stage / "payload")
            publish(stage / "batch.json", batch.raw)
            stage.rename(packet)
            sync(packet.parent)
    Batch.read(packet, batch.id).check(packet / "payload")
    return batch


@dataclass(frozen=True)
class Peer:
    config: Path

    def _push(self, source, name, inventory=None):
        config = regular(self.config)
        require(config.absolute() == config.resolve(), "linked SSH config")
        ssh = shlex.join(["ssh", "-a", "-T", "-F", str(config.absolute()), "-oBatchMode=yes",
                          "-oStrictHostKeyChecking=yes", "-oClearAllForwardings=yes", "-oConnectTimeout=8"])
        args = ["rsync", "-e", ssh, "--timeout=90", "--checksum", "--partial", "--no-whole-file",
                "--out-format=%n"]
        if inventory:
            args.append("--files-from=-")
        args.extend(["--", source, "unirank-exchange:" + name])
        for delay in (1, 2, None):
            try:
                return subprocess.run(args, input=inventory, check=True, capture_output=True,
                                      text=True).stdout.splitlines()
            except subprocess.CalledProcessError as error:
                message = (error.stderr or "").lower()
                busy = "another instance of rrsync is already accessing this directory" in message
                denied = any(reason in message for reason in ("permission denied", "host key verification",
                             "host identification has changed", "not allowed", "invalid option", "unknown option"))
                transient = error.returncode in (10, 30, 35) or any(reason in message for reason in (
                    "connection reset by peer", "connection timed out", "connection refused",
                    "kex_exchange_identification: connection closed by remote host", "broken pipe"))
                if delay is None or denied or not (busy or transient):
                    raise
                time.sleep(delay)

    def send_ack(self, data, expected, *, status=False):
        name = sha(expected) + (".status.json" if status else ".json")
        source = regular(path(data, "exchange/ack/" + name))
        return self._push(str(source.absolute()), name)


def transfer(sender: Path, receiver: Path | Peer, expected: str):
    source = path(sender, "exchange/outgoing/" + sha(expected))
    batch = Batch.read(source, expected)
    batch.check(source / "payload")
    inventory = "batch.json\n" + "".join(f"payload/{item.name}\n" for item in batch.files)
    if isinstance(receiver, Peer):
        return receiver._push(str(source.absolute()) + "/", expected + "/", inventory)
    target = directory(path(receiver, "exchange/incoming/" + expected))
    for item in target.rglob("*"):
        require(not item.is_symlink(), "linked destination")
        if not item.is_dir():
            regular(item)
    return subprocess.run(
        ["rsync", "--files-from=-", "--checksum", "--partial", "--no-whole-file", "--out-format=%n",
         "--", str(source.absolute()) + "/", str(target.absolute()) + "/"],
        input=inventory,
        check=True, capture_output=True, text=True,
    ).stdout.splitlines()
