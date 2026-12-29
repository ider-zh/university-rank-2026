"""Real Pydantic AI against deterministic Chat Completions responses."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

import httpx

from backend.harness.gateway import MODEL
from backend.harness.jobs import block_legacy, lookup, run_model, settle
from backend.harness.receipts import decode, digest, encode

TASK = dict(domain="profiles", subject="Q1", kind="draft", locale="ja", revision="r1", evidence="a" * 64)
TURN = dict(task=TASK, instructions="Return a short title", prompt="校名")
USAGE = dict(prompt_tokens=10, completion_tokens=4, total_tokens=14,
             prompt_tokens_details={"cached_tokens": 3}, completion_tokens_details={"reasoning_tokens": 1})


def response(content="大学", *, identifier="mock", stream=False, usage=USAGE, finish="stop"):
    headers = {"x-oneapi-request-id": identifier}
    common = dict(model=MODEL, created=1, id="chatcmpl-1")
    message = dict(role="assistant", content=content)
    if not stream:
        return httpx.Response(200, headers=headers, json=dict(
            **common, object="chat.completion", usage=usage,
            choices=[dict(index=0, message=message, finish_reason=finish)],
        ))
    common["object"] = "chat.completion.chunk"
    chunks = [
        dict(**common, choices=[dict(index=0, delta=message, finish_reason=None)]),
        dict(**common, choices=[dict(index=0, delta={}, finish_reason=finish)]),
        dict(**common, choices=[], usage=usage),
    ]
    raw = "".join("data: " + encode(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, headers=headers, content=raw.encode())


def invoice(identifier="mock", state="ok"):
    return [digest(identifier.encode()) + "|2|10|4|7|1|" + state]


class Jobs(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.root / "index.sqlite"),
                                     UNIRANK_MODEL_INDEX_ID=""))
        self.posts = []

    def gateway(self, request):
        data = decode(request.content)
        self.posts.append(data)
        return response(identifier="mock" + str(len(self.posts)), stream=data["stream"])

    def test_explicit_turns_and_scope(self):
        for language in ("zh", "en", "ja"):
            with self.subTest(language=language):
                turn = dict(TURN, task=dict(TASK, locale=language))
                first = run_model(self.root, turn, mock=self.gateway)
                self.assertEqual(first["state"], "completed", first)
                self.assertNotIn("result", first)
                self.assertNotIn("result", lookup(self.root, first["key"]))
                self.assertNotIn("result", run_model(self.root, turn, mock=self.gateway))
                self.assertEqual(first["requests"][0]["tokens"],
                                 dict(input=7, output=3, total=14, reasoning=1, cache=dict(read=3, write=0)))
                self.assertFalse(self.posts[-1].get("tools"))
                self.assertEqual([m["role"] for m in self.posts[-1]["messages"]], ["system", "user"])
                nxt = dict(turn, previous=first["key"], task=dict(turn["task"], kind="review"), prompt="確認")
                with self.assertRaises(ValueError):
                    run_model(self.root, nxt, mock=self.gateway)
                bills = invoice("mock" + str(len(self.posts)))
                with self.assertRaises(ValueError):
                    settle(self.root, first["key"], [bills[0].replace("|10|", "|9|")])
                self.assertFalse(settle(self.root, first["key"], bills)["reused"])
                self.assertTrue(settle(self.root, first["key"], bills)["reused"])
                first = lookup(self.root, first["key"])
                self.assertEqual(first["result"], "大学")
                for change in (dict(subject="Q2"), dict(locale="fr"), dict(revision="r2"), dict(evidence="f"*64)):
                    with self.assertRaises(ValueError):
                        run_model(self.root, dict(nxt, task=dict(nxt["task"], **change)), mock=self.gateway)
                second = run_model(self.root, nxt, mock=self.gateway)
                self.assertEqual(second["state"], "completed")
                self.assertEqual([m["content"] for m in self.posts[-1]["messages"]],
                                 [turn["instructions"], turn["prompt"], first["result"], nxt["prompt"]])
                self.assertTrue(run_model(self.root, nxt, mock=self.gateway)["reused"])
                self.assertEqual(lookup(self.root, second["key"])["previous"], first["key"])
                self.assertEqual(lookup(self.root, first["key"])["usage"]["quota"], 7)
        self.assertEqual(len(self.posts), 6)

    def test_stream_requires_complete_events_and_verified_usage(self):
        request = dict(TURN, stream=True)
        result = run_model(self.root, request, mock=self.gateway)
        self.assertEqual(result["state"], "completed", result)
        self.assertNotIn("result", result)
        self.assertTrue(self.posts[0]["stream_options"]["include_usage"])
        with self.assertRaises(ValueError):
            settle(self.root, result["key"], invoice("mock1", ""))
        self.assertEqual(settle(self.root, result["key"], invoice("mock1"))["usage"]["quota"], 7)
        self.assertEqual(lookup(self.root, result["key"])["result"], "大学")
        raw = response(stream=True).content.split(b"data: [DONE]")[0]
        partial = lambda _: httpx.Response(200, headers={"x-oneapi-request-id": "incomplete"}, content=raw)
        other = dict(request, task=dict(TASK, subject="Q2"))
        self.assertEqual(run_model(self.root, other, mock=partial)["state"], "execution_unknown")
        self.assertTrue(run_model(self.root, other, mock=self.gateway)["reused"])
        self.assertEqual(len(self.posts), 1)

    def test_schema_and_no_correction(self):
        schema = dict(type="object", required=["keep"], properties={"keep": {"type": "boolean"}},
                      additionalProperties=False)
        for i, content in enumerate(['{"keep":true}', '{"keep":1}', '{"keep":false,"keep":true}', 'bad']):
            task = dict(TASK, domain="news", kind=str(i))
            request = dict(TURN, task=task, schema=schema)

            def mock(req):
                self.posts.append(decode(req.content))
                return response(content, identifier=str(i))

            result = run_model(self.root, request, mock=mock)
            self.assertEqual(result["state"], "error" if i else "completed")
            self.assertNotIn("result", result)
            if not i:
                settle(self.root, result["key"], invoice(str(i)))
                self.assertEqual(lookup(self.root, result["key"])["result"], {"keep": True})
            self.assertFalse(self.posts[-1].get("tools"))
            self.assertTrue(run_model(self.root, request, mock=mock)["reused"])
            with self.assertRaises(ValueError):
                run_model(self.root, dict(request, prompt="changed"), mock=mock)
        self.assertEqual(len(self.posts), 4)

    def test_uncertain_post_freezes_until_exact_failure(self):
        def failed(req):
            self.posts.append(1)
            return httpx.Response(503, headers={"x-oneapi-request-id": "hidden"}, text="private")

        result = run_model(self.root, TURN, mock=failed)
        self.assertEqual(result["state"], "execution_unknown")
        self.assertNotIn("private", encode(result))
        self.assertNotIn("hidden", encode(result))
        self.assertTrue(run_model(self.root, TURN, mock=failed)["reused"])
        for lines in [invoice("hidden"), invoice("other", "error")]:
            with self.assertRaises(ValueError):
                settle(self.root, result["key"], lines)
        bill = invoice("hidden", "error")
        self.assertEqual(settle(self.root, result["key"], bill)["usage"]["quota"], 7)
        self.assertTrue(settle(self.root, result["key"], bill)["reused"])
        self.assertEqual(run_model(self.root, TURN, mock=failed)["state"], "error")
        self.assertEqual(len(self.posts), 1)

    def test_no_dispatch_on_legacy_or_interruption(self):
        with self.assertRaises(ValueError):
            run_model(self.root, TURN)
        key = block_legacy(self.root, TASK, "b"*64)
        self.assertEqual(block_legacy(self.root, TASK, "b"*64), key)
        self.assertEqual(run_model(self.root, TURN, mock=self.gateway)["state"], "execution_unknown")
        with self.assertRaises(ValueError):
            block_legacy(self.root, TASK, "c"*64)

        def interrupt(req):
            self.posts.append(1)
            raise asyncio.CancelledError()

        other = dict(TURN, task=dict(TASK, subject="Q2"))
        with self.assertRaises(asyncio.CancelledError):
            run_model(self.root, other, mock=interrupt)
        self.assertEqual(run_model(self.root, other, mock=self.gateway)["state"], "execution_unknown")
        self.assertEqual(self.posts, [1])

    def test_lookup_never_dispatches_or_creates_a_ledger(self):
        self.assertIsNone(lookup(self.root, digest(TASK)))
        self.assertFalse(list(self.root.iterdir()))

        def timeout(_):
            self.posts.append(1)
            raise httpx.ReadTimeout("private")

        receipt = run_model(self.root, TURN, mock=timeout)
        saved = lookup(self.root, digest(TASK))
        self.assertEqual(saved, dict(receipt, reused=True))
        self.assertEqual((saved["state"], saved["reason"]), ("execution_unknown", "gateway.timeout"))
        self.assertIsNone(saved["usage"])
        self.assertFalse(saved["settled"])
        self.assertEqual(self.posts, [1])

    def test_duplicate_id_and_corrupt_meter(self):
        for i, usage in enumerate([USAGE, USAGE, dict(USAGE, total_tokens=11)]):
            result = run_model(self.root, dict(TURN, task=dict(TASK, subject=f"Q{i+1}")),
                               mock=lambda _: response(usage=usage, identifier="mock" if i < 2 else "bad"))
            self.assertEqual(result["state"], "execution_unknown" if i else "completed")
            if i:
                self.assertNotIn("result", result)

    def test_node_to_cli_over_loopback(self):
        posts = self.posts

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                posts.append((self.path, decode(self.rfile.read(int(self.headers["Content-Length"])))))
                body = response(stream=True).content
                self.send_response(200)
                self.send_header("x-oneapi-request-id", "mock")
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                js = """
                    import { runModel } from './backend/harness/client.mjs';
                    import { readFileSync } from 'node:fs';
                    const {request, opts, records} = JSON.parse(readFileSync(0, 'utf8'));
                    const first = await runModel(request, opts);
                    const key = first.key;
                    await runModel({key, records}, {...opts, action:'settle'});
                    const next = await runModel({key}, {...opts, action:'lookup'});
                    console.log(JSON.stringify([first, next]));
                """
                opts = dict(python=sys.executable, root=str(self.root),
                            loopback=f"http://127.0.0.1:{server.server_port}/v1")
                proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True,
                                      input=encode(dict(request=dict(TURN, stream=True), opts=opts,
                                                        records=invoice())).encode(),
                                      timeout=180, check=True)
            finally:
                server.shutdown()
                worker.join()
        first, next_turn = decode(proc.stdout)
        self.assertEqual(first["state"], "completed", first)
        self.assertNotIn("result", first)
        self.assertEqual(next_turn["result"], "大学")
        self.assertTrue(next_turn["reused"])
        self.assertTrue(next_turn["settled"])
        self.assertEqual(next_turn["usage"]["quota"], 7)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][0], "/v1/chat/completions")
