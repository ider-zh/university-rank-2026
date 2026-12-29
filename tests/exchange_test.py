import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from infra.exchange.bundle import Batch, Peer, freeze, transfer
from infra.exchange.receiver import Receiver, Review, Stream, acknowledge


def review(folder, batch):
    rows = json.loads((folder / "approved.json").read_bytes())
    if len(rows) != int((folder / "index/count").read_bytes()) or any(row["id"] != "Q1" for row in rows):
        raise ValueError("unmatched projection")
    return Review(len(rows), tuple((row["id"], row["revision"]) for row in rows))


class ExchangeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.sender = self.root / "sender"
        self.receiver = self.root / "receiver"
        self.source = self.root / "snapshot"
        self.source.mkdir()
        self.names = ["approved.json", "index/count"]
        (self.source / "index").mkdir()
        (self.source / "index/count").write_bytes(b"1")
        (self.source / "approved.json").write_bytes(b'[{"id":"Q1","revision":2}]')
        self.install = self.receiver / "profiles"
        self.stream = Stream("profiles", "all", "publisher", "projection-v1")
        self.reader = self.reopen()
        self.reader.initialize("old")

    def reopen(self):
        return Receiver(self.receiver, self.install, self.stream, review)

    def stage(self, n=1, **changes):
        batch = self.packet(n, **changes)
        if shutil.which("rsync"):
            transfer(self.sender, self.receiver, batch.id)
        else:
            shutil.copytree(self.sender / "exchange/outgoing" / batch.id, self.incoming(batch))
        return batch.id

    def packet(self, n=1, **changes):
        fields = dict(domain="profiles", producer="publisher", partition="all", contract="projection-v1",
                      version=f"v{n}", commit="1" * 40, upstream="a" * 64, created="2026-12-01T12:00:00+00:00",
                      first=n, last=n, rows=1, withdrawal=0)
        return freeze(self.sender, self.source, self.names, **(fields | changes))

    def incoming(self, batch):
        return self.receiver / "exchange/incoming" / batch.id

    def test_frozen_files_and_pin(self):
        batch = self.packet()
        self.assertEqual(self.packet().id, batch.id)
        (self.source / "index/count").write_bytes(b"0")
        root = self.sender / "exchange/outgoing" / batch.id
        self.assertEqual((root / "payload/index/count").read_bytes(), b"1")
        with self.assertRaises(ValueError):
            Batch.read(root, self.packet().id)
        (root / "payload/index/count").write_bytes(b"2")
        with self.assertRaises(ValueError):
            Batch.read(root, batch.id).check(root / "payload")

    def test_paths_and_counters(self):
        for name in ("../index", "C:/data", "x\\y", "/index", "index//count", ".env"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                freeze(self.sender, self.source, [name])
        for invalid in (dict(partition=".."), dict(first=True), dict(rows=-1), dict(first=2)):
            with self.assertRaises(ValueError):
                self.packet(**invalid)

    @unittest.skipUnless(os.name == "posix", "requires POSIX symlinks")
    def test_escaped_inventory(self):
        (self.source / "linked").symlink_to(self.source / "index")
        with self.assertRaises(ValueError):
            freeze(self.sender, self.source, ["linked/count"])
        (self.source / "link").hardlink_to(self.source / "index/count")
        with self.assertRaises(ValueError):
            self.packet()

    @unittest.skipUnless(shutil.which("rsync"), "requires rsync")
    def test_resume_only_missing_or_corrupt_files(self):
        batch = self.packet()
        packet = self.incoming(batch)
        transfer(self.sender, self.receiver, batch.id)
        (packet / "payload/index/count").write_bytes(b"0")
        sent = transfer(self.sender, self.receiver, batch.id)
        self.assertEqual(sent, ["payload/index/count"])
        self.assertEqual(transfer(self.sender, self.receiver, batch.id), [])
        Batch.read(packet, batch.id).check(packet / "payload")

    @unittest.skipUnless(os.name == "posix" and shutil.which("rsync"), "requires POSIX rsync")
    def test_interrupted_rsync_leaves_no_receipt(self):
        self.names.append("part.bin")
        (self.source / "part.bin").write_bytes(bytes(range(256)) * 512)
        batch = self.packet()
        interrupted = subprocess.run([sys.executable, "-c", """
import resource, subprocess, sys
from pathlib import Path
from infra.exchange.bundle import transfer
resource.setrlimit(resource.RLIMIT_FSIZE, (8192, 8192))
try:
    transfer(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
except subprocess.CalledProcessError:
    sys.exit(42)
""", str(self.sender), str(self.receiver), batch.id])
        self.assertEqual(interrupted.returncode, 42)
        with self.assertRaises((ValueError, FileNotFoundError)):
            self.reader.receive(batch.id, 1)
        self.assertEqual(self.reader.state().sequence, 0)
        self.assertFalse((self.receiver / "exchange/ack").exists())
        self.assertIn("payload/part.bin", transfer(self.sender, self.receiver, batch.id))
        self.reader.receive(batch.id, 1)
        self.assertEqual(self.reader.state().sequence, 1)

    def test_restored_checkpoint_rejects_replay(self):
        restored = Receiver(self.receiver, self.receiver / "restored", self.stream, review)
        restored.initialize("new", through=10, withdrawal=3)
        for key in (self.stage(10, withdrawal=3), self.stage(11, withdrawal=2)):
            with self.assertRaises(ValueError):
                restored.receive(key, 1)
        restored.receive(self.stage(11, withdrawal=3), 1)
        self.assertEqual(restored.state().sequence, 11)

    def test_reject_unlisted_outgoing_file(self):
        batch = self.packet()
        (self.sender / "exchange/outgoing" / batch.id / "extra").write_bytes(b"out-of-scope")
        with self.assertRaises(ValueError):
            transfer(self.sender, self.receiver, batch.id)

    def test_bounded_reconnect_keeps_the_original_inventory(self):
        config = self.root / "ssh_config"
        config.touch()
        peer = Peer(config)
        key = self.packet().id
        reset = subprocess.CalledProcessError(255, "rsync", stderr="Connection reset by peer")
        busy = subprocess.CalledProcessError(1, "rsync", stderr="Another instance of rrsync is already accessing this directory.")
        done = subprocess.CompletedProcess("rsync", 0, stdout="payload/index/count\n")
        with patch("time.sleep") as sleep, patch("subprocess.run", side_effect=[busy, reset, done]) as run:
            self.assertEqual(transfer(self.sender, peer, key), ["payload/index/count"])
            self.assertEqual(run.call_args_list, [run.call_args] * 3)
            self.assertIn("unirank-exchange:" + key + "/", run.call_args.args[0])
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2])
        for error, attempts in ((reset, 3), (subprocess.CalledProcessError(
                255, "rsync", stderr="Permission denied. Broken pipe"), 1),
                (subprocess.CalledProcessError(1, "rsync", stderr="unexpected option"), 1)):
            with patch("time.sleep"), patch("subprocess.run", side_effect=error) as run:
                with self.assertRaises(subprocess.CalledProcessError):
                    transfer(self.sender, peer, key)
                self.assertEqual(run.call_count, attempts)

    @unittest.skipUnless(os.name == "posix" and shutil.which("rsync"), "requires Linux projection host")
    def test_campus_contract_before_installation(self):
        name = "public/media/catalog/campus/Q1.json"
        self.names = [name]
        source = self.source / name
        source.parent.mkdir(parents=True)
        empty = dict(schemaVersion=1, id="Q1", release="catalog", photos=[], galleryStatus="empty",
                     emptyReason="no_candidate", runId="sample", generatedAt="2026-12-01T12:00:00Z")

        def validate(folder, batch):
            subprocess.run(["node", "--input-type=module", "-e", """
import {readFileSync} from "node:fs";
import {validManifest} from "./contracts/campus.mjs";
const item = JSON.parse(readFileSync(process.argv[1], "utf8"));
if (!validManifest(item, "Q1", "catalog")) process.exit(1);
""", str(folder / name)], check=True)
            return Review(1)

        stream = Stream("campus", "all", "publisher", "campus-v1")
        root = self.receiver / "campus"
        receiver = Receiver(self.receiver, root, stream, validate)
        receiver.initialize("projection")
        source.write_text(json.dumps(empty))
        key = self.stage(domain=stream.domain, contract=stream.contract)
        acknowledge(self.sender, key, receiver.receive(key, 1))
        receiver.activate(key, receiver.state())
        source.write_text(json.dumps(dict(empty, preview=True)))
        rejected = self.stage(2, domain=stream.domain, contract=stream.contract)
        with self.assertRaises(subprocess.CalledProcessError):
            receiver.receive(rejected, 1)
        self.assertEqual(json.loads((root / "current" / name).read_bytes()), empty)
        self.assertEqual(receiver.state().sequence, 1)

    def test_lost_ack_and_no_duplicate_consumption(self):
        key = self.stage()
        ack = self.receiver / "exchange/ack" / (key + ".json")
        ack.mkdir(parents=True)
        with self.assertRaises(OSError):
            self.reader.receive(key, 1)
        self.assertEqual(self.reopen().state().sequence, 1)
        ack.rmdir()
        self.incoming(self.packet()).rename(self.root / "offline")
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda _: self.reopen().receive(key, 1), range(2)))
        self.assertEqual([ack.read_bytes()] * 2, replies)
        for raw in replies:
            acknowledge(self.sender, key, raw)
        self.assertEqual((self.sender / "exchange/outgoing" / (key + ".ack.json")).read_bytes(), replies[0])
        with self.assertRaises(ValueError):
            acknowledge(self.sender, key, b"{}")
        with self.assertRaises(ValueError):
            self.reader.receive(self.stage(2), 1)
        self.assertEqual(self.reader.state().sequence, 1)

    def test_partial_missing_corrupt_and_out_of_order(self):
        first = self.stage()
        future = self.stage(3)
        count = self.receiver / "exchange/incoming" / first / "payload/index/count"
        count.unlink()
        with self.assertRaises(ValueError):
            self.reader.receive(first, 1)
        count.write_bytes(b"9")
        with self.assertRaises(ValueError):
            self.reader.receive(first, 1)
        self.assertEqual(self.reader.state().sequence, 0)
        count.write_bytes(b"1")
        self.reader.receive(first, 1)
        with self.assertRaises(ValueError):
            self.reader.receive(future, 1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.reader.receive(self.stage(2, version="v1"), 1)
        self.assertEqual(self.reader.state().sequence, 1)
        self.assertFalse((self.install / "current").exists())

    def test_reject_unapproved_scope_and_rows(self):
        for fields in (dict(rows=2), dict(contract="other"), dict(producer="other")):
            with self.assertRaises(ValueError):
                self.reader.receive(self.stage(**fields), 1)
        (self.source / "approved.json").write_bytes(b'[{"id":"Q5","revision":2}]')
        with self.assertRaises(ValueError):
            self.reader.receive(self.stage(), 1)
        self.assertEqual(self.reader.state().sequence, 0)
        self.assertFalse(list(self.reader.releases.iterdir()))

    def test_fencing_and_compatible_restore(self):
        first = self.stage()
        stopped = self.reader.fence(1)
        with self.assertRaises(ValueError):
            self.reader.receive(first, 1)
        with self.assertRaises(ValueError):
            self.reader.resume(stopped, "new", readable_contracts={"v0"})
        current = self.reader.resume(stopped, "new", readable_contracts={self.stream.contract})
        with self.assertRaises(ValueError):
            self.reader.resume(stopped, "old", readable_contracts={self.stream.contract})
        with self.assertRaises(ValueError):
            self.reader.receive(first, 1)
        self.reader.receive(first, current.epoch)
        stopped = self.reader.fence(current.epoch)
        restored = self.reopen().resume(stopped, "old", readable_contracts={self.stream.contract})
        self.assertEqual((restored.writer, restored.epoch, restored.sequence), ("old", 3, 1))
        with self.assertRaises(ValueError):
            self.reader.receive(first, current.epoch)

    @unittest.skipUnless(os.name == "posix", "requires POSIX symlinks")
    def test_symlinked_inbox_and_release(self):
        key = self.stage()
        payload = self.receiver / "exchange/incoming" / key / "payload"
        (payload / "index").rename(self.root / "outside")
        (payload / "index").symlink_to(self.root / "outside")
        with self.assertRaises(ValueError):
            self.reader.receive(key, 1)
        (payload / "index").unlink()
        (self.root / "outside").rename(payload / "index")
        (self.reader.releases / key).symlink_to(payload)
        with self.assertRaises(ValueError):
            self.reader.receive(key, 1)
        self.assertEqual(self.reader.state().sequence, 0)

    @unittest.skipUnless(os.name == "posix", "requires POSIX symlinks")
    def test_recover_activation_and_never_restore_withdrawn(self):
        first = self.stage()
        self.reader.receive(first, 1)
        initial = self.reader.state()
        with patch("os.replace", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            self.reader.activate(first, initial)
        self.assertEqual(self.reopen().state().current, first)
        pointer = self.install / "current"
        self.assertEqual(pointer.resolve(), self.reader.releases / first)
        (self.source / "approved.json").write_bytes(b'[{"id":"Q1","revision":3}]')
        second = self.stage(2)
        self.reader.receive(second, 1)
        before = self.reader.state()
        active = self.reader.activate(second, before)
        restored = self.reader.activate(first, active, rollback=True)
        self.assertEqual((restored.current, restored.sequence), (first, 2))
        with self.assertRaises(ValueError):
            self.reader.activate(second, before)
        (self.source / "approved.json").write_bytes(b'[{"id":"Q1","revision":4,"withdrawn":true}]')
        removed = self.stage(3, withdrawal=1)
        self.reader.receive(removed, 1)
        self.assertFalse(pointer.exists())
        safe = self.reader.activate(removed, self.reader.state())
        with self.assertRaises(ValueError):
            self.reader.activate(first, safe, rollback=True)
        with self.assertRaises(ValueError):
            self.reader.receive(self.stage(4, withdrawal=0), 1)
        self.reader.receive(first, 1)
        self.assertTrue(json.loads((pointer / "approved.json").read_bytes())[0]["withdrawn"])
        self.assertEqual(self.reader.state(), safe)
