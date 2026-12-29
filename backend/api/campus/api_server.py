"""Loopback-only read-only campus API.

Binds 127.0.0.1 by default. Reads the campus DB through the `campus_ro` role;
there is no public write surface here. The optional internal write endpoint
requires a Bearer token and is reserved for future internal tooling.

Endpoints:
    GET /api/campus/v1/albums/<qid>/manifest
    GET /api/campus/v1/albums/<qid>
    GET /api/campus/v1/albums?qids=Q1,Q2
    POST /internal/write/...            (Bearer token required, 401 otherwise)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from backend.pipelines.campus import config, db
from backend.pipelines.campus.export_manifest import build_manifest

QID_RE = re.compile(r"^Q[1-9]\d*$")
API_PREFIX = "/api/campus/v1/albums"


class Handler(BaseHTTPRequestHandler):
    server_version = "unirank-campus-api/1.0"

    def log_message(self, fmt, *args):  # keep server logs quiet
        pass

    def _cors(self):
        origin = self.headers.get("Origin") or ""
        allowed = {config.CORS_ORIGIN, "http://localhost:4387", "http://127.0.0.1:4387"}
        if origin in allowed:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")

    def _send_json(self, status: int, payload: dict | list):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        etag = "W/" + hashlib.sha256(body).hexdigest()[:24]
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("ETag", etag)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _summary(self, qid: str) -> dict | None:
        with db.connect("ro") as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT qid, names, school_name, publish_status, rights_status, latest_run_id "
                    "FROM campus.albums WHERE qid=%s", (qid,))
                row = cur.fetchone()
        if row is None:
            return None
        return {"qid": row[0], "names": row[1], "schoolName": row[2],
                "publishStatus": row[3], "rightsStatus": row[4], "runId": row[5]}

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        try:
            self._get_album()
        except (db.psycopg.Error, OSError, ValueError, KeyError, TypeError):
            self._send_json(503, {"error": "unavailable"})

    def _get_album(self):
        parsed = urlparse(self.path)
        if parsed.path == f"{API_PREFIX}" or parsed.path == f"{API_PREFIX}/":
            qids = [q for q in parse_qs(parsed.query).get("qids", [""])[0].split(",") if q]
            out = [item for q in qids if QID_RE.match(q) and (item := self._summary(q))]
            return self._send_json(200, out)

        match = re.match(rf"^{API_PREFIX}/(Q[1-9]\d*)(/manifest)?$", parsed.path)
        if not match:
            return self._send_json(404, {"error": "not found"})
        qid, manifest = match.group(1), match.group(2)

        if manifest:
            payload = build_manifest(qid)
            if payload is None:
                return self._send_json(404, {"error": "no gallery for school", "qid": qid})
            return self._send_json(200, payload)
        summary = self._summary(qid)
        if summary is None:
            return self._send_json(404, {"error": "no gallery for school", "qid": qid})
        return self._send_json(200, summary)

    def do_POST(self):
        token = os.getenv("CAMPUS_WRITE_TOKEN", "")
        auth = self.headers.get("Authorization", "")
        if not token or auth != f"Bearer {token}":
            return self._send_json(401, {"error": "unauthorized"})
        # Reserved: worker writes through campus_rw directly; no public write action here.
        self._send_json(200, {"status": "reserved"})


def main(argv: list[str]) -> int:
    config.load_dotenv()
    host = os.getenv("CAMPUS_API_HOST", config.API_HOST)
    port = int(os.getenv("CAMPUS_API_PORT", str(config.API_PORT)))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"campus API listening on {host}:{port} (read-only, campus_ro)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
