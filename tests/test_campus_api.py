from contextlib import ExitStack
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

from backend.api.campus import api_server
from backend.pipelines import campus
from backend.pipelines.campus import config, db


class Albums(unittest.TestCase):
    def test_empty_query_missing_album_and_withdrawn_manifest(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "POLICY_DIR", Path(tmp)):
            policy = Path(tmp)
            digest = "a"*64
            (policy/"stream_changes.json").write_text("{}")
            (policy/"stream_exclusions.json").write_text(json.dumps({
                "Q1": {digest: dict(pageid=1, reason="duplicate", evidence="fixture")}}))
            with ExitStack() as cleanup:
                # visibility binds its policy files at import time.
                cleanup.enter_context(patch.dict(sys.modules))
                cleanup.enter_context(patch.object(campus, "visibility", create=True))
                sys.modules.pop(f"{campus.__name__}.visibility", None)
                server = cleanup.enter_context(api_server.ThreadingHTTPServer(("127.0.0.1", 0), api_server.Handler))
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                cleanup.callback(thread.join)
                cleanup.callback(server.shutdown)

                def get(suffix, code):
                    client = HTTPConnection(*server.server_address, timeout=5)
                    try:
                        client.request("GET", "/api/campus/v1/albums"+suffix)
                        response = client.getresponse()
                        self.assertEqual(response.status, code)
                        self.assertIn("no-store", response.getheader("Cache-Control"))
                        return json.loads(response.read())
                    finally:
                        client.close()

                conn = MagicMock()
                cursor = conn.cursor.return_value.__enter__.return_value
                cursor.fetchone.side_effect = [
                    None, ("Q1", {}, "University", "published", "licensed", "run"),
                    dict(latest_run_id="run", rights_status="licensed"), None]
                cursor.fetchall.return_value = [dict(run_id="stream-1", sha256=digest)]
                with patch.object(db, "connect") as connect:
                    connect.return_value.__enter__.return_value = conn
                    self.assertEqual(get("", 200), [])
                    get("/Q2", 404)
                    self.assertEqual(get("?qids=Q1", 200)[0]["qid"], "Q1")
                    manifest = get("/Q1/manifest", 200)
                    self.assertEqual(manifest["galleryStatus"], "empty")
                    self.assertEqual(manifest["photos"], [])
                    self.assertTrue(all(c.args == ("ro",) for c in connect.call_args_list))
                    connect.side_effect = db.psycopg.OperationalError("private")
                    self.assertEqual(get("/Q1", 503), {"error":"unavailable"})
