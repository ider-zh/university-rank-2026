"""校园存储签名、相册门禁与回执的离线测试。

覆盖：严格请求解析、Q13371 只读、Path 参数与三元一致性、幂等、并发竞争、内容冲突、
403/缺桶/非严格 404、传输失败恢复、SigV4 真实复算与范围、脱敏、配置与套接字。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlsplit

from backend.pipelines.campus.collection import storage_signer as s
from backend.pipelines.campus.collection import storage
from backend.status.campus import inventory
from PIL import Image

CREDS = s.Credentials("test-only", "synthetic-only-" * 3)
BODY = b"RIFF\x00\x00\x00\x00WEBPVP8 fake-payload-for-tests"
DIGEST = hashlib.sha256(BODY).hexdigest()
FS = "storage.invalid:8333"
FIXED_NOW = lambda: datetime(2026, 1, 1, tzinfo=timezone.utc)  # noqa: E731


class FakeStorage:
    """模拟受信审核人维护的白名单：真实读取 albums/*.json 并记录调用参数。"""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def load_album(self, path, cache, approval, mode):
        self.calls.append((path, cache, approval, mode))
        return json.loads(Path(path).read_text(encoding="utf-8"))


class MemoryS3:
    """内存 transport：按 S3 语义返回 200 / 403 / 404 / 412 并记录请求。"""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.requests: list[dict] = []
        self.forbidden = False
        self.bucket_present = True
        self.not_found_body = b"<Error><Code>NoSuchKey</Code></Error>"
        self.race_body: bytes | None = None
        self.fail_next = False

    def methods(self) -> list[str]:
        return [item["method"] for item in self.requests]

    def request(self, method, url, headers, body, timeout=s.IO_TIMEOUT):
        self.requests.append({"method": method, "url": url,
                              "headers": dict(headers), "body": body})
        if self.fail_next:
            self.fail_next = False
            raise OSError("transport down")
        key = urlsplit(url).path.lstrip("/")
        if self.forbidden:
            return s.Response(403, {}, b"<Error><Code>AccessDenied</Code></Error>")
        if not self.bucket_present:
            return s.Response(404, {}, b"<Error><Code>NoSuchBucket</Code></Error>")
        if method == "GET":
            if key in self.objects:
                return s.Response(200, {}, self.objects[key])
            return s.Response(404, {}, self.not_found_body)
        if method == "PUT":
            if headers.get("if-none-match") != "*":
                return s.Response(400, {}, b"")
            if self.race_body is not None:
                self.objects[key] = self.race_body
                return s.Response(412, {}, b"")
            if key in self.objects:
                return s.Response(412, {}, b"")
            self.objects[key] = body
            return s.Response(200, {}, b"")
        return s.Response(405, {}, b"")


class AlbumRoundTrip(unittest.TestCase):
    """Exercise the real schema, client, signer and status reader with synthetic bytes."""

    def setUp(self):
        stream = io.BytesIO()
        Image.new("RGB", (16, 8), "blue").save(stream, "WEBP")
        self.body = stream.getvalue()
        self.h = Harness(body=self.body, allow_create=True)
        self.addCleanup(self.h.close)
        self.h.deps.storage = storage
        sha = self.h.digest
        credit = dict(sha256=sha, title="Campus.jpg", author="Photographer",
                      commonsPage="https://commons.wikimedia.org/wiki/File:Campus.jpg",
                      license="CC BY-SA 4.0", licenseUrl="https://creativecommons.org/licenses/by-sa/4.0")
        date = "2025-01-01T00:00:00Z"
        self.item = dict(credit, qid="Q123", id=0, key=f"Q123/{sha}.webp",
                         sourceUrl="https://upload.wikimedia.org/Campus.jpg",
                         originalHash="1"*64, inputHash="2"*64, reviewed=True,
                         reviewedAt=date, reviewer="Reviewer", affiliationVerified=True,
                         status="reviewed", missing=[], width=16, height=8, bytes=len(self.body),
                         locale=dict(zh="校园", en="Campus", ja="キャンパス"),
                         features=["campus", "outside", "day"])
        self.album = dict(version="campus-album-v1", qid="Q123", schoolName="Test University",
                          generatedAt=date, count=1, credits=[credit], items=[self.item])
        self.out = self.h.root / "receipts"
        self.write("upload")

    def write(self, mode):
        self.h.album_file.write_text(json.dumps(self.album), encoding="utf-8")
        doc = dict(qid="Q123", mode=mode, schoolName=self.album["schoolName"],
                   approved={self.h.digest: storage._digest(self.item)})
        (self.h.approvals / "Q123.json").write_text(json.dumps(doc), encoding="utf-8")

    def cycle(self, mode="upload", reply=None, cdn=None):
        def call(request):
            return json.loads(s.respond(self.h.deps, json.dumps(request).encode()))

        def fetch(url):
            self.assertEqual(url, storage.CDN_PREFIX + self.item["key"])
            return cdn or (200, "image/webp", self.body)

        return storage.run(self.h.album_file, self.h.cache, self.out, mode,
                           call=reply or call, fetch=fetch, approval=self.h.approvals)

    def rows(self, stage):
        path = self.out / "Q123" / (stage + ".jsonl")
        return list(map(json.loads, path.read_bytes().splitlines()))

    def test_live_schema_and_replay_preserve_status_inventory(self):
        first = self.cycle()
        self.assertTrue(first["ok"])
        created, = self.rows("intake")
        self.assertEqual(created["action"], "created")
        self.assertEqual(self.rows("reuse"), [])
        self.assertEqual(created["hash"], self.h.digest)
        second = self.cycle("verify")
        self.assertTrue(second["ok"])
        self.assertEqual(self.h.s3.methods(), ["GET", "PUT", "GET", "GET"])
        self.assertNotEqual(first["runId"], second["runId"])
        for stage in storage.STAGES:
            row, = self.rows(stage)
            self.assertEqual((row["runId"], row["action"]), (second["runId"], "reused"))
            self.assertNotIn("publish", json.dumps(row))
            self.assertNotIn("X-Amz", json.dumps(row))
        saved = self.out / "Q123" / "runs" / first["runId"] / "intake.jsonl"
        self.assertEqual(json.loads(saved.read_bytes()), created)
        snapshot = inventory([created] + self.rows("intake"), now=2_000_000_000)
        self.assertEqual((snapshot["total"], snapshot["updated"]), (1, 0))

    def test_review_and_metadata_rejected_before_network(self):
        for field, value in [("qid", "Q111"), ("key", "../forged"), ("reviewed", False),
                             ("status", "pending"), ("status", "suppressed"), ("reviewer", None),
                             ("reviewedAt", None), ("affiliationVerified", False),
                             ("licenseUrl", "https://creativecommons.org/licenses/by/4.0"),
                             ("author", " "), ("missing", ["reviewer"]), ("width", 15)]:
            with self.subTest(field=field, value=value):
                old = self.item[field]
                self.item[field] = value
                self.write("upload")
                with self.assertRaises(storage.StorageError):
                    self.cycle()
                self.item[field] = old
        self.assertFalse(self.h.s3.requests)

    def test_approval_cannot_be_upgraded_or_self_asserted(self):
        self.write("verify")
        with self.assertRaises(storage.StorageError):
            self.cycle()
        with self.assertRaises(s.Denied):
            self.h.call()
        self.item["locale"]["en"] = "Changed after review"
        self.h.album_file.write_text(json.dumps(self.album), encoding="utf-8")
        with self.assertRaises(storage.StorageError):
            self.cycle("verify")
        self.assertFalse(self.h.s3.requests)

    def test_stale_success_cleared_after_cache_corruption(self):
        self.assertTrue(self.cycle()["ok"])
        (self.h.cache / (self.h.digest + ".webp")).write_bytes(b"x" * len(self.body))
        with self.assertRaises(storage.StorageError):
            self.cycle()
        for stage in storage.STAGES:
            self.assertEqual(self.rows(stage), [])

    def test_lost_put_response_recovers_without_second_write(self):
        request = self.h.s3.request
        def lost(method, *args):
            result = request(method, *args)
            if method == "PUT":
                raise TimeoutError("sensitive transport failure")
            return result
        self.h.s3.request = lost
        self.assertFalse(self.cycle()["ok"])
        self.assertEqual(self.rows("intake")[0]["error"], "E_DENIED")
        self.assertEqual(self.rows("reuse"), [])
        self.assertEqual(self.rows("cdn")[0]["status"], "success")
        self.assertTrue(self.cycle()["ok"])
        self.assertEqual(self.h.s3.methods(), ["GET", "PUT", "GET"])
        self.assertEqual(self.rows("reuse")[0]["action"], "reused")

    def test_cdn_independent_and_errors_redacted(self):
        for reply in [(302, "image/webp", self.body), (200, "image/webp2", self.body),
                      (200, "image/webp", b"wrong")]:
            self.assertFalse(self.cycle(cdn=reply)["ok"])
            self.assertEqual(self.rows("cdn")[0]["status"], "failed")
            self.assertEqual(self.rows("intake")[0]["status"], "success")
        self.assertFalse(self.cycle(reply=lambda _: {"error": "E_SECRET"})["ok"])
        self.assertEqual(self.rows("cdn")[0]["status"], "success")
        self.assertEqual(self.rows("intake")[0]["error"], "E_PROTO")


class StubConn:
    def __init__(self, data: bytes = b"", *, timeout: bool = False) -> None:
        self.data = data
        self.timeout = timeout

    def recv(self, size: int) -> bytes:
        if self.timeout:
            raise TimeoutError
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


class Harness:
    def __init__(self, *, qid="Q123", allow_create=False, body=BODY, album=None) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.qid = qid
        self.body = body
        self.digest = hashlib.sha256(body).hexdigest()
        self.album_file = s.album_path(self.root, qid)
        self.cache = s.cache_dir(self.root, qid)
        self.approvals = s.approval_dir(self.root)
        self.album_file.parent.mkdir(parents=True)
        self.cache.mkdir(parents=True)
        self.approvals.mkdir(parents=True)
        (self.cache / f"{self.digest}.webp").write_bytes(body)
        doc = album if album is not None else {
            "qid": qid,
            "items": [{"qid": qid, "sha256": self.digest, "key": f"{qid}/{self.digest}.webp"}],
        }
        self.album_file.write_text(json.dumps(doc), encoding="utf-8")

        self.storage = FakeStorage()
        self.s3 = MemoryS3()
        self.deps = s.Deps(storage=self.storage, transport=self.s3, credentials=CREDS,
                           approved_root=self.root, allow_create=allow_create, clock=FIXED_NOW)
        self.key = s.object_path(qid, self.digest)

    def call(self, op=s.OP_UPLOAD, qid=None, digest=None):
        return s.handle(op, self.qid if qid is None else qid,
                        self.digest if digest is None else digest, self.deps)

    def close(self):
        self._tmp.cleanup()


def assert_signature(case, url, method, headers):
    """独立复算 SigV4，验证规范化请求、签名范围与签名值。"""
    parts = urlsplit(url)
    pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k != "X-Amz-Signature"]
    query = dict(pairs)
    signature = dict(parse_qsl(parts.query))["X-Amz-Signature"]
    names = query["X-Amz-SignedHeaders"].split(";")
    values = dict(headers)
    values["host"] = FS
    canonical_headers = "".join(f"{name}:{values[name]}\n" for name in names)
    canonical_query = "&".join(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}"
                               for k, v in sorted(pairs))
    canonical_request = "\n".join([method, parts.path, canonical_query,
                                   canonical_headers, query["X-Amz-SignedHeaders"],
                                   "UNSIGNED-PAYLOAD"])
    amz_date = query["X-Amz-Date"]
    scope = f"{amz_date[:8]}/us-east-1/s3/aws4_request"
    string_to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope,
                                hashlib.sha256(canonical_request.encode()).hexdigest()])
    key = ("AWS4" + CREDS.secret_key).encode()
    for part in (amz_date[:8], "us-east-1", "s3", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    case.assertEqual(signature, hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest())
    case.assertRegex(signature, r"^[0-9a-f]{64}$")
    case.assertEqual(query["X-Amz-Credential"], f"{CREDS.access_key}/{scope}")


class HandleTests(unittest.TestCase):
    def make(self, **kwargs) -> Harness:
        harness = Harness(**kwargs)
        self.addCleanup(harness.close)
        return harness

    def test_upload_creates_once_then_reads_back(self):
        h = self.make(allow_create=True)
        self.assertEqual(h.call(), {"action": "created", "sha256": DIGEST, "bytes": len(BODY)})
        self.assertEqual(h.s3.methods(), ["GET", "PUT", "GET"])
        self.assertEqual(h.s3.requests[1]["body"], BODY)

    def test_identical_reupload_is_reused_without_put(self):
        h = self.make(allow_create=True)
        h.s3.objects[h.key] = BODY
        self.assertEqual(h.call()["action"], "reused")
        self.assertEqual(h.s3.methods(), ["GET"])

    def test_verify_never_writes_even_when_switch_on(self):
        h = self.make(allow_create=True)
        with self.assertRaises(s.Denied):
            h.call(op=s.OP_VERIFY)
        self.assertEqual(h.s3.methods(), ["GET"])
        self.assertEqual(h.s3.objects, {})

    def test_upload_without_switch_is_denied(self):
        h = self.make(allow_create=False)
        with self.assertRaises(s.Denied):
            h.call()
        self.assertEqual(h.s3.methods(), ["GET"])

    def test_protected_qid_is_verify_only(self):
        h = self.make(allow_create=True, qid=s.PROTECTED_QID)
        with self.assertRaises(s.Denied):
            h.call(op=s.OP_UPLOAD)
        self.assertEqual(h.s3.requests, [])
        self.assertEqual(h.storage.calls, [])

    def test_race_412_with_matching_object_is_reused(self):
        h = self.make(allow_create=True)
        h.s3.race_body = BODY
        self.assertEqual(h.call()["action"], "reused")
        self.assertEqual(h.s3.methods(), ["GET", "PUT", "GET"])

    def test_race_412_with_conflict_is_denied(self):
        h = self.make(allow_create=True)
        h.s3.race_body = b"someone-else-content"
        with self.assertRaises(s.Denied):
            h.call()

    def test_forbidden_get_never_writes(self):
        h = self.make(allow_create=True)
        h.s3.forbidden = True
        with self.assertRaises(s.Denied):
            h.call()
        self.assertEqual(h.s3.methods(), ["GET"])

    def test_missing_bucket_is_denied(self):
        h = self.make(allow_create=True)
        h.s3.bucket_present = False
        with self.assertRaises(s.Denied):
            h.call()
        self.assertEqual(h.s3.methods(), ["GET"])

    def test_non_strict_404_body_is_denied(self):
        for body in (b"", b"oops", b"<Error><Code>NoSuchKey</Code>", b"<html>404</html>"):
            h = self.make(allow_create=True)
            h.s3.not_found_body = body
            with self.assertRaises(s.Denied, msg=body):
                h.call()
            self.assertEqual(h.s3.methods(), ["GET"])

    def test_remote_content_conflict_is_denied(self):
        h = self.make(allow_create=True)
        h.s3.objects[h.key] = b"different-bytes-at-same-key"
        with self.assertRaises(s.Denied):
            h.call()
        self.assertEqual(h.s3.methods(), ["GET"])

    def test_hash_not_in_album_is_denied_before_network(self):
        h = self.make(album={"qid": "Q123", "items": [
            {"qid": "Q123", "sha256": "0" * 64, "key": f"Q123/{'0' * 64}.webp"}]})
        with self.assertRaises(s.Denied):
            h.call()
        self.assertEqual(h.s3.requests, [])

    def test_album_qid_mismatch_is_denied(self):
        h = self.make(album={"qid": "Q999", "items": [
            {"qid": "Q123", "sha256": DIGEST, "key": f"Q123/{DIGEST}.webp"}]})
        with self.assertRaises(s.Denied):
            h.call()
        self.assertEqual(h.s3.requests, [])

    def test_item_qid_or_key_mismatch_is_denied(self):
        for item in (
            {"qid": "Q999", "sha256": DIGEST, "key": f"Q123/{DIGEST}.webp"},
            {"qid": "Q123", "sha256": DIGEST, "key": f"other/{DIGEST}.webp"},
        ):
            h = self.make(album={"qid": "Q123", "items": [item]})
            with self.assertRaises(s.Denied):
                h.call()
            self.assertEqual(h.s3.requests, [])

    def test_tampered_or_missing_local_is_denied(self):
        h = self.make(allow_create=True)
        (h.cache / f"{DIGEST}.webp").write_bytes(b"tampered")
        with self.assertRaises(s.Denied):
            h.call()
        self.assertEqual(h.s3.requests, [])
        os.remove(h.cache / f"{DIGEST}.webp")
        with self.assertRaises(s.Denied):
            h.call()
        self.assertEqual(h.s3.requests, [])

    def test_transport_error_then_recovery(self):
        h = self.make(allow_create=True)
        h.s3.fail_next = True
        with self.assertRaises(s.Denied):
            h.call()
        h.s3.objects[h.key] = BODY
        self.assertEqual(h.call()["action"], "reused")

    def test_load_album_gets_paths_and_op(self):
        h = self.make()
        h.s3.objects[h.key] = BODY
        h.call(op=s.OP_VERIFY)
        album, cache, approval, mode = h.storage.calls[0]
        self.assertEqual(album, h.root / "albums" / "Q123.json")
        self.assertEqual(cache, h.root / "cache" / "Q123")
        self.assertEqual(approval, h.root / "approvals")
        self.assertEqual(mode, "verify")
        self.assertIsInstance(album, Path)
        self.assertIsInstance(cache, Path)

    def test_storage_failure_is_denied(self):
        h = self.make()
        os.remove(h.album_file)
        with self.assertRaises(s.Denied):
            h.call()
        self.assertEqual(h.s3.requests, [])


class PresignTests(unittest.TestCase):
    def test_get_signature_matches_recompute(self):
        url, headers = s._presign("GET", s.object_path("Q123", DIGEST),
                                  credentials=CREDS, now=FIXED_NOW())
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query))
        self.assertTrue(url.startswith("http://storage.invalid:8333/unirank-campus/Q123/"))
        self.assertTrue(parts.path.endswith(f"/{DIGEST}.webp"))
        self.assertEqual(query["X-Amz-Expires"], "60")
        self.assertEqual(query["X-Amz-Date"], "20260101T000000Z")
        self.assertEqual(query["X-Amz-SignedHeaders"], "host;x-amz-content-sha256")
        self.assertEqual(headers["x-amz-content-sha256"], s.EMPTY_SHA256)
        self.assertNotIn("Authorization", {k.title() for k in headers})
        self.assertNotIn(CREDS.secret_key, url)
        assert_signature(self, url, "GET", headers)

    def test_put_signature_binds_condition_length_md5_type(self):
        url, headers = s._presign("PUT", s.object_path("Q123", DIGEST),
                                  credentials=CREDS, body=BODY, now=FIXED_NOW())
        query = dict(parse_qsl(urlsplit(url).query))
        self.assertEqual(query["X-Amz-SignedHeaders"],
                         "content-length;content-md5;content-type;host;if-none-match;"
                         "x-amz-content-sha256")
        self.assertEqual(headers["if-none-match"], "*")
        self.assertEqual(headers["content-type"], "image/webp")
        self.assertEqual(headers["content-length"], str(len(BODY)))
        self.assertEqual(headers["content-md5"],
                         base64.b64encode(hashlib.md5(BODY).digest()).decode())
        self.assertEqual(headers["x-amz-content-sha256"], DIGEST)
        assert_signature(self, url, "PUT", headers)

    def test_presign_rejects_out_of_scope_inputs(self):
        good = s.object_path("Q123", DIGEST)
        for method in ("DELETE", "POST", "HEAD", "PATCH"):
            with self.assertRaises(s.Denied):
                s._presign(method, good, credentials=CREDS, body=BODY)
        with self.assertRaises(s.Denied):  # GET 不得带 body
            s._presign("GET", good, credentials=CREDS, body=BODY)
        with self.assertRaises(s.Denied):  # body 哈希必须等于 key
            s._presign("PUT", good, credentials=CREDS, body=b"other")
        for ttl in (0, 61, -1):
            with self.assertRaises(s.Denied):
                s._presign("GET", good, credentials=CREDS, ttl=ttl)
        for bad in ("Q123/" + DIGEST + ".webp", "unirank-campus/Q0/" + DIGEST + ".webp",
                    "unirank-campus/Q01/" + DIGEST + ".webp",
                    "unirank-campus/Q123/" + DIGEST.upper() + ".webp",
                    "unirank-campus/Q123/" + DIGEST + ".png"):
            with self.assertRaises(s.Denied, msg=bad):
                s._presign("GET", bad, credentials=CREDS)

    def test_object_path_is_fixed_shape(self):
        self.assertEqual(s.object_path("Q123", DIGEST), f"unirank-campus/Q123/{DIGEST}.webp")


class ProtocolTests(unittest.TestCase):
    def make(self, **kwargs) -> Harness:
        harness = Harness(**kwargs)
        self.addCleanup(harness.close)
        return harness

    def test_parse_accepts_canonical_line(self):
        line = json.dumps({"op": "verify", "qid": "Q20001", "sha256": DIGEST}).encode()
        self.assertEqual(s.parse_request(line), ("verify", "Q20001", DIGEST))

    def test_parse_rejects_malformed_or_non_string_qid(self):
        good = {"op": "verify", "qid": "Q123", "sha256": DIGEST}
        bad = [
            b"", b"not json", b"[]",
            json.dumps({**good, "extra": 1}).encode(),
            json.dumps({"op": "verify", "qid": "Q123"}).encode(),
            json.dumps({**good, "op": "delete"}).encode(),
            json.dumps({**good, "qid": 123}).encode(),          # 整数拒绝
            json.dumps({**good, "qid": True}).encode(),
            json.dumps({**good, "qid": "123"}).encode(),         # 缺 Q 拒绝
            json.dumps({**good, "qid": "q123"}).encode(),
            json.dumps({**good, "qid": "Q0"}).encode(),
            json.dumps({**good, "qid": "Q01"}).encode(),
            json.dumps({**good, "qid": "Q-1"}).encode(),
            json.dumps({**good, "qid": "Q123\n"}).encode(),
            json.dumps({**good, "sha256": DIGEST.upper()}).encode(),
            json.dumps({**good, "sha256": DIGEST[:-1]}).encode(),
            json.dumps({**good, "sha256": 5}).encode(),
            b'{"op":"verify","op":"upload","qid":"Q123","sha256":"' + DIGEST.encode() + b'"}',
            b'{"op":"verify","qid":NaN,"sha256":"' + DIGEST.encode() + b'"}',
            b"  " + json.dumps(good).encode() + b"\n",
            b"\xff\xfe",
            b"x" * (s.MAX_LINE + 1),
        ]
        for line in bad:
            with self.assertRaises(s.Denied, msg=line[:40]):
                s.parse_request(line)

    def test_read_request_line_rules(self):
        line = b'{"op":"verify","qid":"Q123","sha256":"' + DIGEST.encode() + b'"}'
        self.assertEqual(s.read_request_line(StubConn(line + b"\n")), line)
        for conn in (StubConn(line), StubConn(b"x" * 600 + b"\n"),
                     StubConn(line + b"\n" + b"tail"), StubConn(b""),
                     StubConn(line + b"\n", timeout=True)):
            with self.assertRaises(s.Denied):
                s.read_request_line(conn)

    def test_error_is_single_fixed_code_and_redacted(self):
        h = self.make()  # 开关关闭 + 对象不存在 => 拒绝
        out = s.respond(h.deps, json.dumps({"op": "upload", "qid": "Q123",
                                            "sha256": DIGEST}).encode())
        self.assertEqual(out, b'{"error":"E_DENIED"}\n')
        for leak in (CREDS.access_key, CREDS.secret_key, "X-Amz", "http://"):
            self.assertNotIn(leak.encode(), out)

    def test_success_response_shape_and_no_leak(self):
        h = self.make(allow_create=True)
        h.s3.objects[h.key] = BODY
        out = s.respond(h.deps, json.dumps({"op": "upload", "qid": "Q123",
                                            "sha256": DIGEST}).encode())
        self.assertTrue(out.endswith(b"\n"))
        payload = json.loads(out)
        self.assertEqual(set(payload), {"action", "sha256", "bytes"})
        self.assertEqual(payload["sha256"], DIGEST)
        for leak in (b"X-Amz", b"Signature", b"http://", b"if-none-match",
                     CREDS.access_key.encode(), CREDS.secret_key.encode()):
            self.assertNotIn(leak, out)
        for record in h.s3.requests:
            names = {name.lower() for name in record["headers"]}
            self.assertNotIn("authorization", names)

    def test_credentials_repr_is_redacted(self):
        self.assertEqual(repr(CREDS), "Credentials(<redacted>)")
        self.assertNotIn(CREDS.secret_key, repr(CREDS))


@unittest.skipUnless(os.name == "posix", "posix only")
class EnvironmentTests(unittest.TestCase):
    def _config(self, root: str, payload: dict) -> str:
        path = os.path.join(root, "signer.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.chmod(path, 0o600)
        return path

    def test_load_config_requires_0600_and_strict_bool(self):
        with tempfile.TemporaryDirectory() as root:
            path = self._config(root, {"accessKey": "K", "secretKey": "s" * 32,
                                       "allowCreate": True})
            credentials, allow = s.load_config(path)
            self.assertEqual(credentials.access_key, "K")
            self.assertIs(allow, True)

            self._config(root, {"accessKey": "K", "secretKey": "s" * 32})
            self.assertIs(s.load_config(path)[1], False)  # 缺省关闭

            for bad in ("true", 1, 0, None):
                self._config(root, {"accessKey": "K", "secretKey": "s" * 32,
                                    "allowCreate": bad})
                with self.assertRaises(s.Denied):
                    s.load_config(path)

            os.chmod(path, 0o644)
            with self.assertRaises(s.Denied):
                s.load_config(path)
            with self.assertRaises(s.Denied):
                s.load_config(os.path.join(root, "missing.json"))

    def test_bind_socket_mode_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "storage.sock")
            with open(path, "wb") as handle:
                handle.write(b"keep-me")
            with self.assertRaises(s.Denied):
                s.bind_socket(path)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"keep-me")
            os.remove(path)
            sock = s.bind_socket(path)
            try:
                info = os.lstat(path)
                self.assertTrue(stat.S_ISSOCK(info.st_mode))
                self.assertEqual(stat.S_IMODE(info.st_mode), 0o660)
            finally:
                sock.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
