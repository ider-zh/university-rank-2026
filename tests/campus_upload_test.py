"""Tests for the campus upload signer and collector (stdlib unittest)."""
from __future__ import annotations

import hashlib
import json
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from backend.api.campus import sign_server, sigv4
from backend.pipelines.campus.collection import upload

DIGEST = "a" * 64
OTHER = "b" * 64


def write_catalog(root: Path, qid: str = "Q13371", reviewed: bool = True, licence: str = "CC BY-SA 4.0"):
    entries = [
        {
            "hash": DIGEST,
            "reviewed": reviewed,
            "license": licence,
            "title": "Sample",
            "author": "Tester",
            "source": "https://commons.wikimedia.org/wiki/File:Sample.jpg",
        }
    ]
    (root / "harvard.json").write_text(json.dumps(entries), encoding="utf-8")
    (root / "registry.json").write_text(
        json.dumps({qid: {"catalog": "harvard.json", "name": "Sample", "links": "links.json"}}),
        encoding="utf-8",
    )


class SigV4Test(unittest.TestCase):
    def test_presign_is_deterministic(self):
        kwargs = dict(
            endpoint="http://192.0.2.15:8333",
            bucket="unirank-campus",
            key=f"Q13371/{DIGEST}.webp",
            access_key="AK",
            secret_key="SK",
            expires=300,
            now=datetime(2026, 12, 19, 0, 0, 0, tzinfo=timezone.utc),
            extra_headers={"if-none-match": "*"},
        )
        first = sigv4.presign_put(**kwargs)
        second = sigv4.presign_put(**kwargs)
        self.assertEqual(first, second)
        self.assertIn("X-Amz-Signature=", first)
        self.assertIn("X-Amz-Expires=300", first)
        self.assertIn("X-Amz-SignedHeaders=host%3Bif-none-match", first)
        self.assertTrue(first.startswith("http://192.0.2.15:8333/unirank-campus/Q13371/"))

    def test_ttl_and_header_changes_change_signature(self):
        base = dict(
            endpoint="http://host:8333",
            bucket="b",
            key="Q1/" + DIGEST + ".webp",
            access_key="AK",
            secret_key="SK",
            now=datetime(2026, 12, 19, tzinfo=timezone.utc),
        )
        one = sigv4.presign_put(**base, expires=300, extra_headers={"if-none-match": "*"})
        two = sigv4.presign_put(**base, expires=60, extra_headers={"if-none-match": "*"})
        three = sigv4.presign_put(**base, expires=300, extra_headers={"if-none-match": "nope"})
        self.assertNotEqual(one, two)
        self.assertNotEqual(one, three)

    def test_rejects_silly_ttl(self):
        with self.assertRaises(ValueError):
            sigv4.presign_put(
                endpoint="http://h:1", bucket="b", key="k", access_key="a", secret_key="s", expires=0
            )


class CatalogTest(unittest.TestCase):
    def test_catalog_loading_and_licence_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_catalog(root)
            catalog = sign_server.Catalog(root, root / "registry.json")
            self.assertTrue(catalog.approved("Q13371", DIGEST))
            self.assertFalse(catalog.approved("Q13371", OTHER))
            self.assertFalse(catalog.approved("Q99999", DIGEST))

    def test_unreviewed_and_bad_licence_rejected(self):
        for kwargs in ({"reviewed": False}, {"licence": "All rights reserved"}, {"licence": ""}):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                write_catalog(root, **kwargs)
                catalog = sign_server.Catalog(root, root / "registry.json")
                self.assertFalse(catalog.approved("Q13371", DIGEST), kwargs)


class SignerDecideTest(unittest.TestCase):
    def build(self, tmp: Path, selftest=False):
        write_catalog(tmp)
        creds = tmp / "creds.json"
        creds.write_text(json.dumps({"accessKey": "AK", "secretKey": "SK"}), encoding="utf-8")
        config = {
            "bucket": "unirank-campus",
            "endpoint": "http://192.0.2.15:8333",
            "filer": "http://127.0.0.1:8889",
            "region": "us-east-1",
            "expiresSeconds": 300,
            "catalogDir": str(tmp),
            "credentialFile": str(creds),
        }
        if selftest:
            config["selftest"] = {"bucket": "test", "prefix": "unirank-campus-selftest"}
        signer = sign_server.Signer(config, "token")
        signer.exists = lambda bucket, key: None  # type: ignore[assignment]
        return signer

    def test_signs_only_approved_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            signer = self.build(Path(tmp))
            status, body = signer.decide({"qid": "Q13371", "hash": DIGEST, "size": 10})
            self.assertEqual(status, 200)
            self.assertEqual(body["status"], "signed")
            self.assertEqual(body["key"], f"Q13371/{DIGEST}.webp")
            self.assertIn("X-Amz-Signature=", body["url"])
            self.assertEqual(body["headers"]["If-None-Match"], "*")

    def test_reuses_existing_object_without_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            signer = self.build(Path(tmp))
            signer.exists = lambda bucket, key: {"size": 10, "mtime": "now"}  # type: ignore[assignment]
            status, body = signer.decide({"qid": "Q13371", "hash": DIGEST, "size": 10})
            self.assertEqual(status, 200)
            self.assertEqual(body["status"], "exists")
            self.assertNotIn("url", body)

    def test_rejects_bad_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            signer = self.build(Path(tmp))
            cases = [
                {"qid": "../etc", "hash": DIGEST},
                {"qid": "Q13371", "hash": DIGEST.upper()},
                {"qid": "Q13371", "hash": OTHER},
                {"qid": "Q13371", "hash": "short"},
                {"qid": "Q13371", "hash": DIGEST, "size": 0},
                {"qid": "Q13371", "hash": DIGEST, "size": 10**9},
            ]
            for payload in cases:
                status, body = signer.decide(payload)
                self.assertIn(status, (400, 403), payload)
                self.assertNotIn("url", body)

    def test_selftest_goes_to_scratch_bucket(self):
        with tempfile.TemporaryDirectory() as tmp:
            signer = self.build(Path(tmp), selftest=True)
            status, body = signer.decide({"qid": "Q13371", "hash": DIGEST, "size": 10, "selftest": True})
            self.assertEqual(status, 200)
            self.assertEqual(body["bucket"], "test")
            self.assertTrue(body["key"].startswith("unirank-campus-selftest/"))

    def test_selftest_is_off_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            signer = self.build(Path(tmp))
            status, body = signer.decide({"qid": "Q13371", "hash": DIGEST, "size": 10, "selftest": True})
            self.assertEqual(body["bucket"], "unirank-campus")
            self.assertEqual(body["key"], f"Q13371/{DIGEST}.webp")


class UploadTest(unittest.TestCase):
    def entry(self):
        return {"hash": DIGEST, "reviewed": True, "license": "CC BY-SA 4.0"}

    def make_asset(self, tmp: Path) -> Path:
        path = tmp / f"{DIGEST}.webp"
        path.write_bytes(b"RIFFxxxxWEBP" + b"0" * 32)
        return path

    def test_hash_mismatch_never_signs(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset = Path(tmp) / f"{DIGEST}.webp"
            asset.write_bytes(b"not the pinned bytes")
            called = []
            upload.post_json = lambda *a, **k: called.append(1)  # type: ignore[assignment]
            result = upload.upload_photo(
                qid="Q13371",
                entry=self.entry(),
                asset=asset,
                signer="http://127.0.0.1:1",
                token="t",
                cdn_base="http://cdn",
            )
            self.assertEqual(result["status"], "hash-mismatch")
            self.assertEqual(called, [])

    def test_retries_network_failures_with_fresh_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset = self.make_asset(Path(tmp))
            digest = hashlib.sha256(asset.read_bytes()).hexdigest()
            entry = {"hash": digest, "reviewed": True, "license": "CC BY-SA 4.0"}
            calls = {"sign": 0, "put": 0}

            def fake_post(url, token, payload):
                calls["sign"] += 1
                return 200, {
                    "status": "signed",
                    "bucket": "unirank-campus",
                    "key": f"Q13371/{digest}.webp",
                    "url": f"http://s3/put/{calls['sign']}",
                    "headers": {"If-None-Match": "*"},
                }

            def fake_put(url, headers, data):
                calls["put"] += 1
                if calls["put"] < 3:
                    raise URLError("connection reset")
                return 200, {"etag": "x"}

            upload.post_json = fake_post  # type: ignore[assignment]
            upload.put_bytes = fake_put  # type: ignore[assignment]
            upload.read_back = lambda *a, **k: digest  # type: ignore[assignment]
            sleeps = []
            result = upload.upload_photo(
                qid="Q13371",
                entry=entry,
                asset=asset,
                signer="http://x",
                token="t",
                cdn_base="http://cdn",
                sleeper=sleeps.append,
            )
            self.assertEqual(result["status"], "uploaded")
            self.assertEqual(result["attempts"], 3)
            self.assertEqual(calls["sign"], 3)
            self.assertEqual(sleeps, [0.5, 1.0])

    def test_precondition_failure_is_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset = self.make_asset(Path(tmp))
            digest = hashlib.sha256(asset.read_bytes()).hexdigest()
            entry = {"hash": digest, "reviewed": True, "license": "CC BY-SA 4.0"}
            upload.post_json = lambda *a, **k: (  # type: ignore[assignment]
                200,
                {
                    "status": "signed",
                    "bucket": "unirank-campus",
                    "key": f"Q13371/{digest}.webp",
                    "url": "http://s3/put",
                    "headers": {"If-None-Match": "*"},
                },
            )
            upload.put_bytes = lambda *a, **k: (412, {})  # type: ignore[assignment]
            upload.read_back = lambda *a, **k: digest  # type: ignore[assignment]
            result = upload.upload_photo(
                qid="Q13371", entry=entry, asset=asset, signer="http://x", token="t", cdn_base="http://cdn"
            )
            self.assertEqual(result["status"], "reused")

    def test_policy_rejection_is_not_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            asset = self.make_asset(Path(tmp))
            digest = hashlib.sha256(asset.read_bytes()).hexdigest()
            entry = {"hash": digest, "reviewed": True, "license": "CC BY-SA 4.0"}
            calls = {"n": 0}

            def fake_post(*args, **kwargs):
                calls["n"] += 1
                return 403, {"error": "not-approved"}

            upload.post_json = fake_post  # type: ignore[assignment]
            result = upload.upload_photo(
                qid="Q13371", entry=entry, asset=asset, signer="http://x", token="t", cdn_base="http://cdn"
            )
            self.assertEqual(result["status"], "rejected")
            self.assertEqual(calls["n"], 1)


class HttpTest(unittest.TestCase):
    def setUp(self):
        import shutil

        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        write_catalog(self.root)
        creds = self.root / "creds.json"
        creds.write_text(json.dumps({"accessKey": "AK", "secretKey": "SK"}), encoding="utf-8")
        config = {
            "bucket": "unirank-campus",
            "endpoint": "http://127.0.0.1:8333",
            "filer": "http://127.0.0.1:8889",
            "catalogDir": str(self.root),
            "credentialFile": str(creds),
            "listen": "127.0.0.1",
            "port": 0,
        }
        signer = sign_server.Signer(config, "tok")
        signer.exists = lambda bucket, key: None  # type: ignore[assignment]
        self.server = sign_server.ThreadingHTTPServer((config["listen"], 0), sign_server.Handler)
        self.server.signer = signer
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_health_is_public(self):
        with urlopen(f"http://127.0.0.1:{self.port}/health", timeout=5) as response:
            body = json.loads(response.read())
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["bucket"], "unirank-campus")

    def assert_refused(self, request, status, error):
        with patch.object(self.server.signer, "decide") as decide:
            with self.assertRaises(HTTPError) as caught:
                urlopen(request, timeout=5)
            with caught.exception as response:
                self.assertEqual(response.code, status)
                self.assertEqual(json.loads(response.read()), {"error": error})
            decide.assert_not_called()

    def test_sign_requires_token(self):
        request = Request(f"http://127.0.0.1:{self.port}/sign", data=b"{}", method="POST")
        self.assert_refused(request, 401, "unauthorised")

    def test_sign_with_token(self):
        payload = json.dumps({"qid": "Q13371", "hash": DIGEST}).encode()
        request = Request(
            f"http://127.0.0.1:{self.port}/sign",
            data=payload,
            method="POST",
            headers={"Authorization": "Bearer tok", "Content-Type": "application/json"},
        )
        with urlopen(request, timeout=5) as response:
            body = json.loads(response.read())
        self.assertEqual(body["status"], "signed")

    def test_delete_is_refused(self):
        request = Request(
            f"http://127.0.0.1:{self.port}/sign",
            data=b"{}",
            method="DELETE",
            headers={"Authorization": "Bearer tok"},
        )
        self.assert_refused(request, 405, "method-not-allowed")

    def test_delete_consumes_only_bounded_body_before_reply(self):
        for length, expected in (("2", 2), ("4096", 4096), ("4097", 0), ("-1", 0)):
            with self.subTest(length=length):
                head = f"DELETE /sign HTTP/1.1\r\nHost: localhost\r\nContent-Length: {length}\r\n\r\n".encode()
                incoming = BytesIO(head + b"x" * 4097)
                client = Mock()
                client.makefile.return_value = incoming
                positions = []
                client.sendall.side_effect = lambda data: positions.append(incoming.tell())
                sign_server.Handler(client, ("127.0.0.1", 0), self.server)
                self.assertEqual(positions[0] - len(head), expected)


if __name__ == "__main__":
    unittest.main()
