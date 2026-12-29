"""Campus upload signing daemon.

Runs as its own process and is the only component that holds the storage
credential. It hands out one short-lived presigned PUT per reviewed object and
refuses everything else:

* only PUT is ever signed (no GET, DELETE, LIST or multipart);
* the key must be Q<id>/<sha256>.webp under the campus bucket;
* the hash must appear in that school's reviewed catalogue with an accepted
  licence, so unreviewed or unlicensed bytes cannot be uploaded;
* the object must not exist yet (the uploader is told to reuse it instead), and
  the presigned request carries If-None-Match: *, so even a race cannot
  overwrite an existing object;
* URLs expire in minutes.

The collector never sees the storage credential; it only receives the URL.

Configuration comes from a JSON file (default /etc/unirank-campus-sign.json).
The bearer token is read from a file so it does not appear in process
arguments or the environment.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .sigv4 import presign_put

QID_RE = re.compile(r"^Q[1-9][0-9]{0,9}$")
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
KEY_RE = re.compile(r"^(Q[1-9][0-9]{0,9})/([0-9a-f]{64})\.webp$")
LICENCE_RE = re.compile(
    r"^(cc0|cc[ -]?by(-sa|-nc|-nd)?([ -]\d(\.\d)?)?|public domain|pd|no restrictions)\b",
    re.IGNORECASE,
)
MAX_OBJECT_BYTES = 20 * 1024 * 1024
CATALOG_CACHE_SECONDS = 10.0


class Catalog:
    """Reviewed photo catalogues, reloaded when files change."""

    def __init__(self, catalog_dir: Path, registry_path: Path):
        self.catalog_dir = catalog_dir
        self.registry_path = registry_path
        self._loaded_at = 0.0
        self._signature_cached: tuple | None = None
        self._by_qid: dict[str, dict[str, dict]] = {}

    def _signature(self) -> tuple:
        paths = [self.registry_path] + sorted(self.catalog_dir.glob("*.json"))
        return tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in paths if p.exists())

    def load(self, force: bool = False) -> dict[str, dict[str, dict]]:
        if not force and time.monotonic() - self._loaded_at < CATALOG_CACHE_SECONDS:
            return self._by_qid
        signature = self._signature()
        if not force and self._by_qid and signature == self._signature_cached:
            self._loaded_at = time.monotonic()
            return self._by_qid
        registry = json.loads(self.registry_path.read_text(encoding="utf-8"))
        by_qid: dict[str, dict[str, dict]] = {}
        for qid, spec in registry.items():
            if not QID_RE.match(qid):
                continue
            catalog_file = self.catalog_dir / str(spec["catalog"])
            entries = json.loads(catalog_file.read_text(encoding="utf-8"))
            if not isinstance(entries, list):
                continue
            by_qid[qid] = {
                entry["hash"]: entry
                for entry in entries
                if isinstance(entry, dict) and isinstance(entry.get("hash"), str)
            }
        self._by_qid = by_qid
        self._signature_cached = signature
        self._loaded_at = time.monotonic()
        return by_qid

    def approved(self, qid: str, digest: str) -> bool:
        entry = self.load().get(qid, {}).get(digest)
        if not entry:
            return False
        if entry.get("reviewed") is not True:
            return False
        licence = str(entry.get("license") or "").strip()
        if not licence or not LICENCE_RE.match(licence):
            return False
        if entry.get("licenseValid") is False:
            return False
        return True


class Signer:
    def __init__(self, config: dict, token: str):
        self.config = config
        self.token = token
        self.bucket = config["bucket"]
        self.endpoint = config["endpoint"]
        self.filer = config["filer"].rstrip("/")
        self.region = config.get("region", "us-east-1")
        self.expires = int(config.get("expiresSeconds", 300))
        self.catalog = Catalog(Path(config["catalogDir"]), Path(config["catalogDir"]) / "registry.json")
        creds = json.loads(Path(config["credentialFile"]).read_text(encoding="utf-8"))
        self.access_key = creds["accessKey"]
        self.secret_key = creds["secretKey"]
        self.selftest = config.get("selftest") or None

    def exists(self, bucket: str, key: str) -> dict | None:
        url = f"{self.filer}/buckets/{quote(bucket)}/{quote(key)}"
        request = Request(url, method="HEAD")
        try:
            with urlopen(request, timeout=5) as response:
                return {
                    "size": int(response.headers.get("Content-Length") or 0),
                    "mtime": response.headers.get("Last-Modified") or "",
                }
        except HTTPError as error:
            if error.code == 404:
                return None
            raise
        except URLError as error:
            raise RuntimeError(f"filer unreachable: {error.reason}") from error

    def decide(self, payload: dict) -> tuple[int, dict]:
        qid = str(payload.get("qid") or "")
        digest = str(payload.get("hash") or "")
        size = payload.get("size")
        target = "gallery"

        if self.selftest and payload.get("selftest") is True:
            target = "selftest"
            bucket = self.selftest["bucket"]
            if not HASH_RE.match(digest):
                return 400, {"error": "bad-hash", "message": "hash must be a lowercase sha256"}
            key = f"{self.selftest['prefix'].strip('/')}/{digest}.webp"
            qid_for_catalog = str(payload.get("qid") or "")
        else:
            bucket = self.bucket
            if not QID_RE.match(qid):
                return 400, {"error": "bad-qid", "message": "qid must look like Q12345"}
            if not HASH_RE.match(digest):
                return 400, {"error": "bad-hash", "message": "hash must be a lowercase sha256"}
            key = f"{qid}/{digest}.webp"
            qid_for_catalog = qid

        if size is not None:
            if not isinstance(size, int) or size <= 0 or size > MAX_OBJECT_BYTES:
                return 400, {"error": "bad-size", "message": "size out of bounds"}

        if not self.catalog.approved(qid_for_catalog, digest):
            return 403, {
                "error": "not-approved",
                "message": "no reviewed, licence-cleared catalogue entry for this qid/hash",
            }

        existing = self.exists(bucket, key)
        if existing is not None:
            return 200, {
                "status": "exists",
                "key": key,
                "bucket": bucket,
                "target": target,
                "size": existing.get("size"),
                "mtime": existing.get("mtime"),
                "message": "object already present; reuse it instead of uploading",
            }

        url = presign_put(
            endpoint=self.endpoint,
            bucket=bucket,
            key=key,
            access_key=self.access_key,
            secret_key=self.secret_key,
            region=self.region,
            expires=self.expires,
            extra_headers={"if-none-match": "*"},
        )
        return 200, {
            "status": "signed",
            "bucket": bucket,
            "key": key,
            "target": target,
            "url": url,
            "expiresAt": (datetime.now(timezone.utc) + timedelta(seconds=self.expires))
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
            "headers": {"If-None-Match": "*", "Content-Type": "image/webp"},
        }


class Handler(BaseHTTPRequestHandler):
    server_version = "campus-sign/1"
    protocol_version = "HTTP/1.1"
    timeout = 5

    def log_message(self, fmt, *args):  # keep the log free of URLs and bodies
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def _send(self, status: int, body: dict):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def _authorised(self) -> bool:
        header = self.headers.get("Authorization", "")
        token = self.server.signer.token
        if not token:
            return False
        return hmac.compare_digest(header.encode(), f"Bearer {token}".encode())

    def do_GET(self):
        if self.path == "/health":
            signer: Signer = self.server.signer
            self._send(
                200,
                {
                    "status": "ok",
                    "bucket": signer.bucket,
                    "expiresSeconds": signer.expires,
                    "catalogs": len(signer.catalog.load()),
                    "selftest": bool(signer.selftest),
                },
            )
            return
        self._send(404, {"error": "not-found"})

    def _read_body(self) -> bytes:
        raw_length = self.headers.get("Content-Length", "")
        length = int(raw_length) if re.fullmatch(r"[0-9]{1,5}", raw_length) else 0
        if not 0 < length <= 4096:
            return b""
        body = self.rfile.read(length)
        return body if len(body) == length else b""

    def do_POST(self):
        body = self._read_body()
        if self.path != "/sign":
            self._send(404, {"error": "not-found"})
            return
        if not self._authorised():
            self._send(401, {"error": "unauthorised"})
            return
        if not body:
            self._send(400, {"error": "bad-request", "message": "body required"})
            return
        try:
            payload = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send(400, {"error": "bad-json"})
            return
        if not isinstance(payload, dict):
            self._send(400, {"error": "bad-json"})
            return
        try:
            status, body = self.server.signer.decide(payload)
        except Exception as error:  # never leak internals
            self.log_message("sign failure: %s", type(error).__name__)
            self._send(503, {"error": "signer-unavailable"})
            return
        self._send(status, body)

    def _reject_other(self):
        # Closing with unread request bytes can reset the connection before the 405 arrives.
        self._read_body()
        self._send(405, {"error": "method-not-allowed"})

    do_PUT = _reject_other
    do_DELETE = _reject_other
    do_PATCH = _reject_other
    do_HEAD = _reject_other


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Campus upload signing daemon")
    parser.add_argument("--config", default="/etc/unirank-campus-sign.json")
    parser.add_argument("--token-file", default="/run/secrets/campus-sign-token")
    args = parser.parse_args(argv)

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    token = Path(args.token_file).read_text(encoding="utf-8").strip()
    if not token:
        print("refusing to start without a token", file=sys.stderr)
        return 2
    signer = Signer(config, token)
    signer.catalog.load(force=True)

    server = ThreadingHTTPServer((config.get("listen", "127.0.0.1"), int(config.get("port", 8791))), Handler)
    server.signer = signer
    print(
        f"campus-sign listening on {config.get('listen', '127.0.0.1')}:{config.get('port', 8791)} "
        f"bucket={signer.bucket} ttl={signer.expires}s catalogs={len(signer.catalog.load())}",
        file=sys.stderr,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
