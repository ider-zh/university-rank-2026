"""Opt-in, real OpenCode process with a loopback-only fake completion."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from backend.research.tools import review


class FakeProvider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, reason in [({"role": "assistant", "content": '{"decision":"review"}'}, None),
                              ({}, "stop")]:
            data = dict(id="test", model="fixture", object="chat.completion.chunk", created=1,
                        choices=[dict(index=0, delta=delta, finish_reason=reason)],
                        usage=dict(prompt_tokens=20, completion_tokens=5, total_tokens=25))
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


@unittest.skipUnless(os.getenv("RESEARCH_SMOKE") == "1", "set RESEARCH_SMOKE=1 with local OpenCode v1")
class RuntimeTest(unittest.TestCase):
    def test_loopback(self):
        with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), FakeProvider) as server:
            config = Path(tmp) / "test.json"
            provider = dict(npm="@ai-sdk/openai-compatible", name="Loopback",
                            options=dict(baseURL=f"http://127.0.0.1:{server.server_port}/v1"),
                            models=dict(fixture=dict(name="fixture")))
            config.write_text(json.dumps(dict(provider=dict(localtest=provider))), encoding="utf8")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.dict(os.environ, RESEARCH_MODEL="localtest/fixture", RESEARCH_PROVIDER_FILE=str(config)):
                    self.assertEqual(review(dict(year=2026), []), ("review", 25))
            finally:
                server.shutdown()
                thread.join()
