"""HTTP JSON API for the province-line index (read-only, standard library only).

    python backend/pipelines/admissions/province-lines/serve.py --db .cache/province-lines.sqlite3 --port 8795

Endpoints (GET, JSON):
    /health
    /v1/meta
    /v1/provinces
    /v1/schools?province=33&q=清华&limit=50
    /v1/school-lines?province=33&school_id=140&batch=本科批&subject=综合
    /v1/major-lines?province=33&school_id=140&major_name=计算机
    /v1/trend?school_id=140&province=33&kind=major
    /v1/coverage?school_id=140
    /v1/unmapped?limit=50
    /v1/reconcile
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from store import Store  # noqa: E402

INT_KEYS = {"province", "school_id", "year", "limit", "offset"}
STORE: Store | None = None


def _filters(qs: dict) -> dict:
    out = {}
    for key, values in qs.items():
        if not values:
            continue
        raw = values[0].strip()
        if raw == "":
            continue
        if key in INT_KEYS:
            try:
                out[key] = int(raw)
            except ValueError:
                raise ValueError(f"{key} must be an integer")
        else:
            out[key] = raw
    return out


def route(path: str, qs: dict) -> tuple[int, dict]:
    f = _filters(qs)
    limit = min(int(f.get("limit", 200)), 1000)
    offset = int(f.get("offset", 0))
    if path == "/health":
        return 200, {"status": "ok", "lines": STORE.meta()["lines"]}
    if path == "/v1/meta":
        return 200, STORE.meta()
    if path == "/v1/provinces":
        return 200, {"provinces": STORE.provinces()}
    if path == "/v1/schools":
        return 200, {"schools": STORE.schools(f.get("province"), f.get("q"), limit)}
    if path == "/v1/school-lines":
        return 200, STORE.school_lines(f, limit, offset)
    if path == "/v1/major-lines":
        return 200, STORE.major_lines(f, limit, offset)
    if path == "/v1/trend":
        return 200, STORE.trend(f, f.get("series_by", "compare_key"))
    if path == "/v1/coverage":
        if not f.get("school_id") and not f.get("qid"):
            return 400, {"error": "school_id or qid required"}
        return 200, STORE.coverage(f.get("school_id"), f.get("qid"))
    if path == "/v1/unmapped":
        return 200, STORE.unmapped(limit)
    if path == "/v1/reconcile":
        return 200, STORE.reconcile()
    return 404, {"error": "not found"}


class Handler(BaseHTTPRequestHandler):
    server_version = "province-lines/1"

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        try:
            status, body = route(parsed.path.rstrip("/") or "/", parse_qs(parsed.query))
        except ValueError as exc:
            status, body = 400, {"error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            status, body = 500, {"error": type(exc).__name__, "detail": str(exc)}
        raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):  # noqa: N802
        self.send_response(405)
        self.send_header("Allow", "GET")
        self.end_headers()

    do_PUT = do_POST
    do_DELETE = do_POST

    def log_message(self, fmt, *args):  # keep stdout clean
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))


def main() -> int:
    global STORE
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8795)
    args = ap.parse_args()
    STORE = Store(args.db)
    print(json.dumps({"listening": f"http://{args.host}:{args.port}", **STORE.meta()}, ensure_ascii=False))
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
