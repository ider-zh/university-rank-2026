"""Exercise publication entry points with the real executor and isolated data."""
import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import httpx

from backend.harness import accounting, gateway, jobs
from backend.harness.gateway import MODEL
from infra.exchange.bundle import Batch, digest, encode, freeze
from infra.exchange.receiver import Receiver, Stream
from harness_test import invoice, response

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "backend/pipelines/publication"))
import content_generate as content
import overview_polish as polish
import publication_turns as turns
from publication_projection import approved

RELEASE = "catalog-20260101T000000Z"
ZH = "示例学院是一所位于河畔的高等教育机构。学院开设语言与历史课程，校园内设有图书馆和教学楼。"
EN = "Example College is a college on the river. It offers classes in languages and history and has a library."
INTRO = {lang: {"text": text, "sources": [lang + ".description"]} for lang, text in (("en", EN), ("zh", ZH))}
PART = {"text": ZH, "sources": ["zh.paragraph1"]}
DRAFT = {"issues": [], "summary": PART, "paragraphs": [PART]}
REVIEW = {"approved": True, "issues": []}


class Publication(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.index = self.root / "simulation.sqlite"
        self.ledger = self.root / "harness/publication"
        self.enterContext(mock.patch.dict(os.environ, {
            "UNIRANK_DATA_ROOT": str(self.root), "UNIRANK_MODEL_INDEX": str(self.index),
            "UNIRANK_ISOLATED_TEST": "1", "STATUS_ENABLED": "0", "UNIRANK_PUBLICATION_LIVE": "0",
            "UNIRANK_PUBLICATION_LOOPBACK": "http://127.0.0.1:1/v1",
        }))
        for name in ("UNIRANK_PUBLICATION_APPROVAL", "UNIRANK_MODEL_INDEX_ID",
                     "UNIRANK_PUBLICATION_POLISH_APPROVAL", "UNIRANK_PUBLICATION_CONTENT_APPROVAL"):
            os.environ.pop(name, None)
        for mod in (content, polish):
            self.enterContext(mock.patch.object(mod, "ROOT", self.root))
        self.put("private/content.config.json", dict(apiKey="offline", model="qwen3.8-27b", concurrency=1,
                                                   timeoutSeconds=1, baseUrl="http://127.0.0.1:1/v1"))
        self.put("src/data/catalog.json", dict(release=RELEASE))
        self.put(f"public/data/{RELEASE}/ranking.json", dict(universities=[dict(id="Q1")]))
        self.put(f"archives/content-cache/{RELEASE}-leads.json", {})
        self.put(f"public/overviews/{RELEASE}/Q1.json", dict(id="Q1", paragraphs=dict(zh=[ZH], en=[EN])))
        self.profile = dict(university={"id": "Q1"}, sourceSnapshot="20251201", profiles={
            k: dict(name="Example College", description=text, infobox=[], wikiUrl=None)
            for k, text in (("zh", ZH), ("en", EN))})
        self.put(f"public/data/{RELEASE}/universities/Q1.json", self.profile)
        self.posts = []
        self.answers = []
        self.enterContext(mock.patch.object(httpx, "AsyncHTTPTransport", return_value=httpx.MockTransport(self.send)))
        self.direct = self.enterContext(mock.patch("urllib.request.urlopen", side_effect=TimeoutError))

    def put(self, name, obj):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(obj), encoding="utf-8")
        return file

    def send(self, request):
        self.posts.append(json.loads(request.content))
        if not self.answers:
            raise httpx.ReadTimeout("interrupted")
        return response(json.dumps(self.answers.pop(0)), identifier=f"trial{len(self.posts)}")

    def invoke(self, mod, *extra):
        with mock.patch.object(sys, "argv", ["entry", "--limit", "1", *extra]), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                mod.main()
            except SystemExit as error:
                return error.code
        return 0

    def keys(self):
        with contextlib.closing(sqlite3.connect(self.index.as_uri() + "?mode=ro", uri=True)) as db:
            return [r[0] for r in db.execute("SELECT business FROM executions ORDER BY rowid")]

    def test_timeout_freezes_both_original_keys(self):
        for i, mod in enumerate((content, polish), 1):
            for _ in range(2):
                self.assertEqual(self.invoke(mod), 1)
                self.assertEqual(len(self.posts) + self.direct.call_count, i)
                self.assertEqual(len(self.keys()), i)
                self.assertEqual(jobs.lookup(self.ledger, self.keys()[-1])["state"], "execution_unknown")
        self.direct.assert_not_called()

    def test_confirmation_before_dependent_review_and_no_local_approval(self):
        self.answers = [INTRO, DRAFT, REVIEW]
        for i, mod in enumerate((content, polish, polish), 1):
            self.assertEqual(self.invoke(mod), 1)
            self.assertEqual(self.invoke(mod), 1)
            self.assertEqual(len(self.posts), i)
            key = self.keys()[-1]
            self.assertFalse(jobs.lookup(self.ledger, key)["settled"])
            with self.assertRaises(ValueError):
                jobs.settle(self.ledger, key, invoice("other"))
            self.assertEqual(self.invoke(mod), 1)
            self.assertEqual(len(self.posts), i)
            self.assertFalse((self.root / f"private/publication/{RELEASE}/{'content' if mod is content else 'polish'}/Q1.json").exists())
            jobs.settle(self.ledger, key, invoice(f"trial{i}"))
            if i != 2:
                self.assertEqual(self.invoke(mod), 0)
                self.assertEqual(self.invoke(mod), 0)
                self.assertEqual(len(self.posts), i)
        self.assertFalse(list(self.root.rglob("approved/Q1.json")))
        self.assertFalse((self.root / f"public/content/{RELEASE}/Q1.json").exists())
        self.assertEqual(self.invoke(polish, "--publish"), 1)
        self.assertEqual(len(self.posts), 3)

    def test_no_implicit_execution_or_missing_index(self):
        with mock.patch.dict(os.environ, UNIRANK_PUBLICATION_LOOPBACK=""):
            self.assertEqual(self.invoke(content), 1)
            self.assertEqual(self.invoke(polish), 1)
        del os.environ["UNIRANK_MODEL_INDEX"]
        self.assertEqual(self.invoke(content), 1)
        self.assertEqual(self.invoke(polish), 1)
        self.assertFalse(self.posts)
        self.direct.assert_not_called()

    def test_unconfirmed_rejection_cannot_start_a_revision(self):
        self.answers = [DRAFT, {"approved": False, "issues": ["修改句子"]}, DRAFT, REVIEW]
        for i in range(1, 5):
            self.assertEqual(self.invoke(polish), 1)
            self.assertEqual(self.invoke(polish), 1)
            self.assertEqual(len(self.posts), i)
            jobs.settle(self.ledger, self.keys()[-1], invoice(f"trial{i}"))
        self.assertEqual(self.invoke(polish), 0)
        row = json.loads((self.root / f"private/publication/{RELEASE}/polish/Q1.json").read_bytes())
        self.assertEqual([turn["key"] for turn in row["turns"]], self.keys())
        self.assertEqual(len(self.posts), 4)

    def test_same_legacy_evidence_across_releases_is_neither_paid_nor_approved(self):
        old = "catalog-20250101T000000Z"
        self.put("archives/content-cache/" + "a"*64 + ".json",
                 dict(id="Q1", release=old, sourceHash=content.digest(content.source_payload(self.profile, {}))))
        sources = polish.frozen_source(self.root, RELEASE, "Q1")["sources"]
        self.put(f"archives/overview-polish/{old}/{polish.VERSION}/approved/Q1.json",
                 dict(id="Q1", model=MODEL, fingerprint=polish.fingerprint(sources, MODEL)))
        for mod in (content, polish):
            self.assertEqual(self.invoke(mod), 1)
        self.assertFalse(self.posts)
        self.assertFalse((self.root / "private/publication").exists())

    def configure_host(self):
        os.environ.pop("UNIRANK_PUBLICATION_LOOPBACK")
        os.environ["UNIRANK_MODEL_INDEX_ID"] = accounting.initialize(self.ledger)["indexId"]
        # The transport is replaced in setUp. No gateway settings are consulted.
        self.enterContext(mock.patch.object(gateway, "endpoint", return_value=(gateway.OFFLINE, "offline")))
        os.environ.update(UNIRANK_PUBLICATION_LIVE="1", UNIRANK_ISOLATED_TEST="0")

    def test_legacy_and_index_identity(self):
        self.configure_host()
        task = turns.request("Q1", "introduction", content.PROMPT_VERSION, content.SYSTEM,
                             content.source_payload(self.profile, {}))["task"]
        jobs.block_legacy(self.ledger, task, "d" * 64)
        self.assertEqual(self.invoke(content), 1)
        with mock.patch.dict(os.environ, UNIRANK_MODEL_INDEX_ID="a" * 32):
            self.assertEqual(self.invoke(polish), 1)
        with mock.patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.root / "gone.sqlite")):
            self.assertEqual(self.invoke(polish), 1)
            self.assertFalse((self.root / "gone.sqlite").exists())
        self.assertFalse(self.posts)
        self.direct.assert_not_called()

    def test_initialized_host_with_no_gateway_is_disabled(self):
        os.environ.pop("UNIRANK_PUBLICATION_LOOPBACK")
        os.environ.update(HARNESS_GATEWAY_URL="", HARNESS_GATEWAY_HOST="", HARNESS_GATEWAY_KEY="")
        cmd = [sys.executable, "-B", "-m", "backend.harness", "--root", str(self.ledger), "--action", "init"]
        init = subprocess.run(cmd, capture_output=True, check=True, cwd=PROJECT)
        os.environ.update(UNIRANK_MODEL_INDEX_ID=json.loads(init.stdout)["indexId"],
                          UNIRANK_PUBLICATION_LIVE="1", UNIRANK_ISOLATED_TEST="0")
        for mod in (content, polish):
            self.assertEqual(self.invoke(mod), 1)
        self.assertFalse(self.posts)
        self.direct.assert_not_called()

    def receive(self, batch, release=RELEASE, model=MODEL, origin="settled"):
        part = batch.partition
        dest = self.root / "exchange/incoming" / batch.id
        shutil.copytree(self.root / "exchange/outgoing" / batch.id, dest)
        install = self.root / "private/publication/received" / part
        stream = Stream("publication", part, "publication", "publication-v1")
        Receiver(self.root, install, stream, None).initialize("local")
        approval = self.put(f"private/publication/approvals/{part}.json", dict(
            batch=batch.id, review="approved", release=release, epoch=1, withdrawal=batch.withdrawal,
            model=model, partition=part, origin=origin))
        os.environ["UNIRANK_PUBLICATION_APPROVAL"] = digest(approval.read_bytes())
        return approval

    def metadata(self):
        return dict(commit="c"*40, version="v1", first=1, last=1, withdrawal=3,
                    upstream="a"*64, created="2026-01-01T00:00:00Z")

    def test_confirmed_projection_with_transport_substitute_and_tampering(self):
        self.configure_host()
        self.answers = [INTRO]
        self.assertEqual(self.invoke(content), 1)
        key, = self.keys()
        self.assertNotIn("result", jobs.lookup(self.ledger, key))
        jobs.settle(self.ledger, key, invoice("trial1"))
        with contextlib.closing(sqlite3.connect(self.index.as_uri() + "?mode=ro", uri=True)) as db:
            payload, = db.execute("SELECT payload FROM outbox").fetchone()
            self.assertEqual(json.loads(payload)["module"], "publication")
        os.environ["UNIRANK_PUBLICATION_LIVE"] = "0"
        with mock.patch.dict(os.environ, UNIRANK_MODEL_INDEX_ID="a" * 32):
            self.assertEqual(self.invoke(content, "--prepare"), 1)
        with mock.patch.dict(os.environ, UNIRANK_MODEL_INDEX_ID=""):
            self.assertEqual(self.invoke(content, "--prepare"), 1)
        self.assertEqual(self.invoke(content, "--prepare", "--freeze", str(self.put("meta.json", self.metadata()))), 0)
        packet, = (self.root / "exchange/outgoing").iterdir()
        batch = Batch.read(packet, packet.name)
        approval = self.receive(batch)
        os.environ.pop("UNIRANK_MODEL_INDEX")
        os.environ.pop("UNIRANK_MODEL_INDEX_ID")
        self.index.rename(self.root / "disconnected.sqlite")
        with mock.patch.object(jobs, "lookup", side_effect=AssertionError):
            self.assertEqual(self.invoke(content), 0)
            self.assertEqual(self.invoke(content), 0)
        self.assertEqual(len(self.posts), 1)
        item = self.root / f"public/content/{RELEASE}/Q1.json"
        self.assertEqual(json.loads(item.read_bytes())["introductions"], INTRO)
        before = item.read_bytes()
        cmd = [sys.executable, "-B", str(Path(content.__file__).with_name("content_validate.py")), str(self.root)]
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        modified = json.loads(before)
        modified["introductions"]["zh"]["text"] += "测试。"
        item.write_bytes(encode(modified))
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        item.write_bytes(before)
        installed = self.root / "private/publication/received/content/releases" / batch.id / "Q1.json"
        original = installed.read_bytes()
        modified = json.loads(original)
        modified["record"]["introductions"]["en"]["text"] += " Extra words."
        installed.write_bytes(encode(modified))
        self.assertEqual(self.invoke(content), 1)
        self.assertEqual(before, item.read_bytes())
        installed.write_bytes(original)
        approval.write_bytes(approval.read_bytes() + b" ")
        self.assertEqual(self.invoke(content), 1)

    def test_untrusted_old_approval_and_pinned_archive_replay(self):
        os.environ.pop("UNIRANK_PUBLICATION_LOOPBACK")
        model = "qwen3.8-27b"
        frozen = polish.frozen_source(self.root, RELEASE, "Q1")
        record = dict(id="Q1", candidate=DRAFT, review=REVIEW, version=polish.VERSION, model=model,
                      fingerprint=polish.fingerprint(frozen["sources"], model))
        old = self.put(f"archives/overview-polish/{RELEASE}/{polish.VERSION}/approved/Q1.json", record)
        self.assertEqual(self.invoke(polish), 1)
        self.put("historic/Q1.json", dict(release=RELEASE, record=record, turns=[]))
        batch = freeze(self.root, self.root / "historic", ["Q1.json"], domain="publication", producer="publication",
                       partition="polish", contract="publication-v1", rows=1, **self.metadata())
        self.receive(batch, model=model, origin="archive")
        self.assertEqual(self.invoke(polish), 0)
        self.assertEqual(json.loads(old.read_bytes()), record)
        self.assertEqual(approved(self.root, RELEASE, "polish"), {"Q1": record})
        self.assertFalse(self.index.exists())
        labels = {"sourceHash": content.digest(frozen["sources"]), "summary": ZH, "model": model,
                  "status": "model-reviewed-not-human-verified", "version": polish.VERSION}
        self.put(f"reports/{RELEASE}/overview-polish/Q1.json", dict(record, sources=frozen["sources"]))
        overview = self.put(f"public/overviews/{RELEASE}/Q1.json", dict(frozen["overview"], polish=labels))
        cmd = [sys.executable, "-B", str(Path(polish.__file__).with_name("overview_validate.py")), str(self.root)]
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        labels["summary"] += "新增。"
        overview.write_bytes(encode(dict(frozen["overview"], polish=labels)))
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_historical_import_requires_exact_usage_and_original_output(self):
        self.configure_host()
        self.answers = [INTRO]
        self.assertEqual(self.invoke(content), 1)
        key, = self.keys()
        jobs.settle(self.ledger, key, invoice("trial1"))
        prior = jobs.lookup(self.ledger, key)
        os.environ["UNIRANK_PUBLICATION_LIVE"] = "0"
        old_root = self.root / "isolated-copy"
        old_root.mkdir()
        shutil.copyfile(self.ledger / "turns.sqlite", old_root / "turns.sqlite")
        with mock.patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.root / "history.sqlite")):
            os.environ.pop("UNIRANK_MODEL_INDEX_ID")
            os.environ["UNIRANK_MODEL_INDEX_ID"] = accounting.initialize(old_root)["indexId"]
            self.assertNotIn("result", jobs.lookup(old_root, key))
            self.assertEqual(jobs.index_history(old_root)["indexed"], 1)
            self.assertEqual(jobs.lookup(old_root, key)["result"], prior["result"])
            with jobs.ledger(old_root) as db:
                db.execute("UPDATE turns SET bill=json_set(bill, '$.' || request_id || '.input', 99)")
            self.assertNotIn("result", jobs.lookup(old_root, key))
            with self.assertRaises(ValueError):
                jobs.index_history(old_root)
        self.assertEqual(len(self.posts), 1)

    def test_simulation_does_not_authorize_offline_distribution(self):
        self.answers = [INTRO]
        self.assertEqual(self.invoke(content), 1)
        key, = self.keys()
        jobs.settle(self.ledger, key, invoice("trial1"))
        self.assertEqual(self.invoke(content), 0)
        os.environ.pop("UNIRANK_PUBLICATION_LOOPBACK")
        packet = freeze(self.root, self.root / f"private/publication/{RELEASE}/content", ["Q1.json"],
                        domain="publication", producer="publication", partition="content",
                        contract="publication-v1", rows=1, **self.metadata())
        self.receive(packet)
        self.assertEqual(self.invoke(content), 1)
        self.assertFalse((self.root / f"public/content/{RELEASE}/Q1.json").exists())
        self.assertFalse((self.root / "exchange/ack" / f"{packet.id}.json").exists())

    def test_real_cli_reuses_turn_across_processes(self):
        posts = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                posts.append(self.rfile.read(int(self.headers["Content-Length"])))
                reply = response(json.dumps(INTRO), identifier="cli")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("x-oneapi-request-id", "cli")
                self.end_headers()
                self.wfile.write(reply.content)

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            os.environ["UNIRANK_PUBLICATION_LOOPBACK"] = f"http://127.0.0.1:{server.server_port}/v1"

            def run():
                return subprocess.run([sys.executable, "-B", str(Path(content.__file__)), "--limit", "1"],
                                      cwd=self.root, timeout=120, capture_output=True).returncode
            try:
                self.assertEqual(run(), 1)
                key, = self.keys()
                self.assertEqual(run(), 1)
                jobs.settle(self.ledger, key, invoice("cli"))
                self.assertEqual(run(), 0)
                self.assertEqual(len(posts), 1)
                self.assertEqual(self.keys(), [key])
            finally:
                server.shutdown()
                thread.join()
