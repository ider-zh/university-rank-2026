#!/usr/bin/env python3
"""受限校园相册存储客户端。

校验相册与可信审批、与隔离签名服务收发一行 JSON、独立校验 CDN 与本地对象并落盘回执。
不接触凭据、签名或对象 URL；外部异常文本永不落盘，错误只使用固定白名单码。

  load_album(path, cache, approval, mode) -> dict
  run(album_path, cache, out, mode="verify", call=None, fetch=None, approval=None) -> dict
  CLI: python storage.py (verify|upload) Q123.json --cache DIR --out DIR
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import json
import os
import re
import socket
import ssl
import stat
import sys
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

__all__ = ["StorageError", "load_album", "run", "main"]

SOCKET_PATH = "/run/campus/storage.sock"
CDN_PREFIX = "https://cdn.knogen.com:10444/buckets/unirank-campus/"
SOCKET_TIMEOUT = CDN_TIMEOUT = 60.0
SOCKET_MAX_LINE = 64 * 1024
MAX_OBJECT_BYTES = 16 * 1024 * 1024
MAX_WEBP_W, MAX_WEBP_H = 1920, 1440
LOCK_WAIT_SECONDS = 10.0
HISTORICAL_VERIFY_ONLY = "Q13371"

STAGES = ("intake", "reuse", "cdn")
LINE_FIELDS = ("qid", "hash", "sha256", "key", "stage", "status", "action",
               "started", "ms", "result", "bytes", "runId", "error")
CREDIT_FIELDS = ("sha256", "title", "author", "commonsPage", "license", "licenseUrl")
FLAG_FIELDS = ("storageVerified", "cdnVerified", "missing")
REVIEW_FIELDS = frozenset({"reviewed", "status", "reviewedAt", "reviewer", "affiliationVerified"})
MISSING_REVIEW_FIELDS = frozenset({"reviewedAt", "reviewer", "affiliationVerified"})
LICENSE_VERSIONS = ("1.0", "2.0", "2.5", "3.0", "4.0")
RESP_KEYS = frozenset({"action", "sha256", "bytes", "error"})

BASE_DIR = Path(__file__).resolve().parent
APPROVALS_DIR = BASE_DIR / "approvals"
SCHEMA_PATH = BASE_DIR / "storage-album.schema.json"

ALBUM_NAME_RE = re.compile(r"Q[1-9][0-9]*\.json")
SHA_RE = re.compile(r"[0-9a-f]{64}")
COMMONS_RE = re.compile(r"https://commons\.wikimedia\.org/wiki/File:[^\s/][^\s]*")
LICENSE_RE = re.compile(r"CC (BY|BY-SA) ([0-9]\.[0-9])")


class StorageError(Exception):
    """固定错误码异常：code 不含路径、异常文本或凭据。"""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _fail(code: str):
    raise StorageError(code)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _ms(clock: float) -> int:
    return max(0, int((time.monotonic() - clock) * 1000))


def _iso(value) -> bool:
    """带时区的 ISO 时间串。"""
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.utcoffset() is not None


def _check_generated(value: str) -> None:
    """generatedAt 必须是真实时间：带时区、不为远期占位值。"""
    if not _iso(value):
        _fail("E_TIME")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.year < 2000 or parsed > datetime.now(timezone.utc) + timedelta(days=1):
        _fail("E_TIME")


# ---------------------------------------------------------------- JSON / schema


def _no_dup_pairs(pairs):
    seen = set()
    for key, _ in pairs:
        if key in seen:
            _fail("E_DUPKEY")
        seen.add(key)
    return dict(pairs)


def _read_json(path, code: str = "E_JSON"):
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        _fail(code)
    except UnicodeError:
        _fail(code)  # 编码异常同样只回落固定错误码，不外泄异常文本
    try:
        return json.loads(raw, object_pairs_hook=_no_dup_pairs)
    except StorageError:
        raise
    except (ValueError, UnicodeError):
        _fail(code)


def _parse_response_line(line: bytes) -> dict:
    """签名服务响应行：非法编码与重复键一律按协议错误处理。"""
    try:
        return json.loads(line.decode("utf-8"), object_pairs_hook=_no_dup_pairs)
    except StorageError:
        _fail("E_PROTO")
    except (ValueError, UnicodeError):
        _fail("E_PROTO")


def _check_schema(album) -> None:
    try:
        import jsonschema
    except ImportError:
        _fail("E_SCHEMA")
    try:
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        jsonschema.Draft7Validator(schema).validate(album)
    except StorageError:
        raise
    except jsonschema.exceptions.ValidationError:
        _fail("E_SCHEMA")
    except Exception:  # 读不到 / 解析失败 / schema 本身不合法
        _fail("E_SCHEMA")


# ---------------------------------------------------------------- 结构校验


def _qid_from_name(path) -> str:
    name = Path(path).name
    if not ALBUM_NAME_RE.fullmatch(name):
        _fail("E_NAME")
    return name[: -len(".json")]


def _license_ok(license_: str, url: str) -> bool:
    """CC0 / CC BY / CC BY-SA 三种写法：无尾斜杠、/、/deed.en 都算合法授权地址。"""
    if not isinstance(license_, str) or not isinstance(url, str):
        return False
    if license_ == "CC0":
        return bool(re.fullmatch(
            r"https://creativecommons\.org/publicdomain/zero/1\.0(?:/deed\.en|/)?", url
        ))
    match = LICENSE_RE.fullmatch(license_)
    if not match or match.group(2) not in LICENSE_VERSIONS:
        return False
    kind = "by" if match.group(1) == "BY" else "by-sa"
    return bool(re.fullmatch(
        r"https://creativecommons\.org/licenses/%s/%s(?:/deed\.en|/)?"
        % (kind, re.escape(match.group(2))),
        url,
    ))


def _digest(item: dict) -> str:
    """单条 item（剔除运行期标记）的 canonical JSON sha256，供审批比对。"""
    payload = {k: v for k, v in item.items() if k not in FLAG_FIELDS}
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _receipt_hash(item: dict) -> str:
    """回执里的 hash 只能是 item 自身 sha256 的派生值，与任何原始文件哈希无关。"""
    return item["sha256"]


def _check_item(item: dict, qid: str) -> None:
    """逐字段显式校验：类型、格式、枚举与跨字段一致性都不依赖 schema。"""
    if not isinstance(item, dict):
        _fail("E_ITEM")
    if item.get("qid") != qid:
        _fail("E_QID")
    sha = item.get("sha256")
    if not isinstance(sha, str) or not SHA_RE.fullmatch(sha):
        _fail("E_SHA")
    if item.get("key") != "%s/%s.webp" % (qid, sha):
        _fail("E_KEY")
    for field in ("title", "author"):
        value = item.get(field)
        if not isinstance(value, str) or not value.strip():
            _fail("E_ITEM")
    page = item.get("commonsPage")
    if not isinstance(page, str) or not page.strip() or not COMMONS_RE.fullmatch(page):
        _fail("E_ITEM")
    if not _license_ok(item.get("license"), item.get("licenseUrl")):
        _fail("E_ITEM")
    if "bytes" in item and (not _is_int(item["bytes"]) or item["bytes"] < 0):
        _fail("E_ITEM")
    for dim in ("width", "height"):
        if dim in item and (not _is_int(item[dim]) or item[dim] <= 0):
            _fail("E_ITEM")


def _check_credits(album: dict, items: list) -> None:
    wanted = Counter(tuple(item[f] for f in CREDIT_FIELDS) for item in items)
    found = Counter(tuple(credit[f] for f in CREDIT_FIELDS) for credit in album["credits"])
    if wanted != found:
        _fail("E_CREDIT")


def _check_review(item: dict, historical: bool) -> None:
    """审核元数据逐 item 校验。

    历史校 verify 只允许 reviewedAt / reviewer / affiliationVerified 三项在 missing 中声明缺失；
    其他校 missing 不得出现任何审核字段；显式 affiliationVerified=false 一律拒绝。
    """
    if item.get("reviewed") is not True or item.get("status") != "reviewed":
        _fail("E_REVIEW")
    missing = item.get("missing")
    if not isinstance(missing, list) or not all(isinstance(entry, str) for entry in missing):
        _fail("E_REVIEW")
    declared = set(missing) & REVIEW_FIELDS
    if declared and not (historical and declared <= MISSING_REVIEW_FIELDS):
        _fail("E_REVIEW")

    affiliation = item.get("affiliationVerified")
    if affiliation is False:  # 显式 false 任何情况都不放行
        _fail("E_REVIEW")
    if affiliation is not True and not (historical and "affiliationVerified" in declared):
        _fail("E_REVIEW")

    reviewer = item.get("reviewer")
    if reviewer is None:
        if not (historical and "reviewer" in declared):
            _fail("E_REVIEW")
    elif not isinstance(reviewer, str) or not reviewer.strip():
        _fail("E_REVIEW")

    reviewed_at = item.get("reviewedAt")
    if reviewed_at is None:
        if not (historical and "reviewedAt" in declared):
            _fail("E_REVIEW")
    elif not _iso(reviewed_at):
        _fail("E_REVIEW")


def _check_approval(approval, album: dict, items: list, qid: str, mode: str) -> None:
    doc = _read_json(Path(approval) / ("%s.json" % qid), code="E_APPROVAL")
    if not isinstance(doc, dict):
        _fail("E_APPROVAL")
    if doc.get("qid") != qid or doc.get("schoolName") != album["schoolName"]:
        _fail("E_APPROVAL")
    # 只读授权绝不允许 upload（upload 必须持有 upload 审批）；verify 可读 upload 审批。
    doc_mode = doc.get("mode")
    if doc_mode != mode and not (mode == "verify" and doc_mode == "upload"):
        _fail("E_APPROVAL")
    approved = doc.get("approved")
    if not isinstance(approved, dict):
        _fail("E_APPROVAL")
    if set(approved) != {item["sha256"] for item in items}:
        _fail("E_APPROVAL")
    for item in items:
        if approved[item["sha256"]] != _digest(item):
            _fail("E_APPROVAL")


# ---------------------------------------------------------------- 本地对象


def _check_webp(data: bytes, item: dict) -> None:
    try:
        from PIL import Image
    except ImportError:
        _fail("E_DECODE")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if (image.format or "").upper() != "WEBP" or getattr(image, "n_frames", 1) != 1:
                _fail("E_DECODE")
            image.load()
            width, height = image.size
    except StorageError:
        raise
    except Exception:
        _fail("E_DECODE")
    if width > MAX_WEBP_W or height > MAX_WEBP_H:
        _fail("E_DIM")
    if item.get("width") not in (None, width) or item.get("height") not in (None, height):
        _fail("E_DIM")


def _check_cache(cache, item: dict) -> None:
    sha = item["sha256"]
    path = Path(cache) / ("%s.webp" % sha)
    try:
        st = os.lstat(path)
    except OSError:
        _fail("E_CACHE")
    if stat.S_ISLNK(st.st_mode):
        _fail("E_SYMLINK")
    if not stat.S_ISREG(st.st_mode):
        _fail("E_CACHE")
    try:
        with open(path, "rb") as handle:  # 一次读取上限 + 1，不做二次读
            data = handle.read(MAX_OBJECT_BYTES + 1)
    except OSError:
        _fail("E_CACHE")
    if len(data) > MAX_OBJECT_BYTES:
        _fail("E_SIZE")
    want = item.get("bytes")
    if want is not None and len(data) != want:
        _fail("E_BYTES")
    if hashlib.sha256(data).hexdigest() != sha:
        _fail("E_HASH")
    _check_webp(data, item)


# ---------------------------------------------------------------- 公开校验入口


def load_album(path, cache, approval, mode):
    """校验相册 JSON + 可信白名单 + 本地对象，返回带 mode 的 album 字典。"""
    if mode not in ("verify", "upload"):
        _fail("E_MODE")
    qid = _qid_from_name(path)
    if mode != "verify" and qid == HISTORICAL_VERIFY_ONLY:
        _fail("E_APPROVAL")  # 历史校只读
    album = _read_json(path)
    _check_schema(album)
    if album["qid"] != qid:
        _fail("E_QID")
    school = album["schoolName"]
    if not isinstance(school, str) or not school.strip():
        _fail("E_ALBUM")
    _check_generated(album["generatedAt"])
    items = album["items"]
    if not items:
        _fail("E_COUNT")
    if album["count"] != len(items):
        _fail("E_COUNT")
    seen = set()
    for item in items:
        _check_item(item, qid)
        if item["sha256"] in seen:
            _fail("E_DUP")
        seen.add(item["sha256"])
    _check_credits(album, items)
    historical = qid == HISTORICAL_VERIFY_ONLY and mode == "verify"
    for item in items:
        _check_review(item, historical)
    _check_approval(approval, album, items, qid, mode)
    for item in items:
        _check_cache(cache, item)
    return dict(album, mode=mode, items=[dict(item) for item in items])


# ---------------------------------------------------------------- 签名服务客户端


def _socket_call(payload: dict, timeout: float = SOCKET_TIMEOUT):
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(SOCKET_PATH)
            sock.sendall(body)
            buf = b""
            while b"\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > SOCKET_MAX_LINE:
                    _fail("E_PROTO")
    except StorageError:
        raise
    except (OSError, socket.timeout):
        _fail("E_SOCKET")
    return _parse_response_line(buf.split(b"\n", 1)[0])


def _check_response(resp, mode: str, sha: str, want_bytes):
    """响应白名单校验，返回 (action, bytes)。"""
    if not isinstance(resp, dict) or set(resp) - RESP_KEYS:
        _fail("E_PROTO")
    if "error" in resp:
        if resp["error"] != "E_DENIED":  # 外部错误码只放行 E_DENIED，其余一律协议错误
            _fail("E_PROTO")
        _fail("E_DENIED")
    action = resp.get("action")
    if action not in ("reused", "created"):
        _fail("E_PROTO")
    if mode == "verify" and action == "created":
        _fail("E_VERIFY")
    if resp.get("sha256") != sha:
        _fail("E_READBACK")
    nbytes = resp.get("bytes")
    if not _is_int(nbytes) or not 0 < nbytes <= MAX_OBJECT_BYTES:
        _fail("E_PROTO")
    if want_bytes is not None and nbytes != want_bytes:
        _fail("E_READBACK")
    return action, nbytes


# ---------------------------------------------------------------- CDN 独立校验


def _cdn_fetch(url: str, timeout: float = CDN_TIMEOUT):
    """独立 HTTPS GET：无重定向、无环境代理、超时、流式大小上限。"""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        _fail("E_CDN_NET")
    target = urlunsplit(("", "", parts.path or "/", parts.query, ""))
    conn = None
    try:
        conn = http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout,
                                           context=ssl.create_default_context())
        conn.request("GET", target, headers={"Accept": "image/webp", "Connection": "close",
                                            "Accept-Encoding": "identity"})
        response = conn.getresponse()
        chunks, total = [], 0
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_OBJECT_BYTES:
                _fail("E_CDN_SIZE")
            chunks.append(chunk)
        return response.status, response.getheader("Content-Type") or "", b"".join(chunks)
    except StorageError:
        raise
    except Exception:
        _fail("E_CDN_NET")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _check_cdn(status, ctype, data, sha: str, want_bytes):
    if status != 200:
        _fail("E_CDN_STATUS")
    if not isinstance(ctype, str) or ctype.split(";", 1)[0].strip().lower() != "image/webp":
        _fail("E_CDN_TYPE")  # 只接受精确 image/webp，可带分号参数
    if not isinstance(data, (bytes, bytearray)):
        _fail("E_CDN_NET")
    raw = bytes(data)
    if len(raw) > MAX_OBJECT_BYTES:
        _fail("E_CDN_SIZE")
    if hashlib.sha256(raw).hexdigest() != sha or (want_bytes is not None and len(raw) != want_bytes):
        _fail("E_CDN_HASH")
    return len(raw)


# ---------------------------------------------------------------- 锁与回执


_HELD: set[str] = set()


def _acquire(fd: int) -> None:
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError:
            if time.monotonic() >= deadline:
                _fail("E_BUSY")
            time.sleep(0.05)


def _release(fd: int) -> None:
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def _lock(out_dir: Path):
    """进程内集合 + OS 文件锁串行化同一相册目录；锁由关闭 fd 自动释放，不删锁文件。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    key = str((out_dir / ".lock").resolve())
    if key in _HELD:
        _fail("E_BUSY")
    try:
        fd = os.open(out_dir / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        _fail("E_IO")
    try:
        _acquire(fd)
    except BaseException:
        os.close(fd)
        raise
    _HELD.add(key)
    try:
        yield
    finally:
        _HELD.discard(key)
        try:
            _release(fd)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


def _dump(target: Path, rows: list, run_id: str) -> None:
    """只写本 runId 的行，临时文件 + os.replace 原子替换；目录里其他文件一概不动。"""
    text = "".join(
        json.dumps({k: row[k] for k in LINE_FIELDS if k in row}, ensure_ascii=False,
                   sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows if row["runId"] == run_id
    )
    tmp = target.with_name(".%s.tmp-%s" % (target.name, run_id))
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        _fail("E_IO")


def _write_snapshots(out_dir: Path, rows: dict, run_id: str) -> None:
    for stage in STAGES:
        _dump(out_dir / ("%s.jsonl" % stage), rows[stage], run_id)


# ---------------------------------------------------------------- 单对象流程


def _process(rows: dict, album: dict, item: dict, run_id: str, call, fetch) -> None:
    qid, sha, key = album["qid"], item["sha256"], item["key"]
    want = item["bytes"] if _is_int(item.get("bytes")) else None
    base = {"qid": qid, "hash": _receipt_hash(item), "sha256": sha, "key": key, "runId": run_id}

    started, clock = _now_iso(), time.monotonic()
    action, nbytes, code = "unknown", None, None
    try:
        action, nbytes = _check_response(call({"op": album["mode"], "qid": qid, "sha256": sha}),
                                         album["mode"], sha, want)
    except StorageError as exc:
        code = exc.code
    except Exception:
        code = "E_SOCKET"
    if code is not None:
        action, nbytes = "unknown", None
    row = dict(base, stage="intake", action=action, started=started, ms=_ms(clock), bytes=nbytes)
    if code is None:
        rows["intake"].append(dict(row, status="success", result={"storage": "ok"}))
        if action == "reused":
            rows["reuse"].append(dict(row, stage="reuse", status="success",
                                      action="reused", result={"reuse": "ok"}))
    else:
        rows["intake"].append(dict(row, status="failed", result={}, error=code))

    # CDN 校验与服务结果互不依赖；action 沿用真实存储结果，存储失败则 unknown。
    cstarted, cclock = _now_iso(), time.monotonic()
    size, ccode = None, None
    try:
        size = _check_cdn(*fetch(CDN_PREFIX + key), sha=sha, want_bytes=want)
    except StorageError as exc:
        ccode = exc.code
    except Exception:
        ccode = "E_CDN_NET"
    crow = dict(base, stage="cdn", action=action, started=cstarted, ms=_ms(cclock), bytes=size)
    if ccode is None:
        rows["cdn"].append(dict(crow, status="success", result={"cdn": "ok"}))
    else:
        rows["cdn"].append(dict(crow, status="failed", result={}, bytes=None, error=ccode))


# ---------------------------------------------------------------- 编排


def _new_run_id() -> str:
    return "%s-%s" % (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"),
                      uuid.uuid4().hex[:12])


def run(album_path, cache, out, mode="verify", call=None, fetch=None, approval=None):
    """执行一次完整运行，返回按 stage 分列的成功 / 失败统计；校验失败抛 StorageError。"""
    if mode not in ("verify", "upload"):
        _fail("E_MODE")
    qid = _qid_from_name(album_path)
    out_dir = Path(out) / qid
    call = call or _socket_call
    fetch = fetch or _cdn_fetch
    run_id = _new_run_id()

    with _lock(out_dir):
        rows = {stage: [] for stage in STAGES}
        _write_snapshots(out_dir, rows, run_id)  # 取得锁先清空老的三份快照
        album = load_album(album_path, cache, approval or APPROVALS_DIR, mode)
        for item in album["items"]:
            _process(rows, album, item, run_id, call, fetch)
            _write_snapshots(out_dir, rows, run_id)  # 按对象更新，崩溃也留痕
        _write_snapshots(out_dir / "runs" / run_id, rows, run_id)  # 完成历史

    stats = {}
    for stage in STAGES:
        succeeded = sum(1 for row in rows[stage] if row["status"] == "success")
        stats[stage] = {"success": succeeded, "failed": len(rows[stage]) - succeeded}
    return {"runId": run_id, "qid": qid, "mode": mode,
            "ok": all(entry["failed"] == 0 for entry in stats.values()),
            "counts": {stage: len(rows[stage]) for stage in STAGES},
            "stages": stats}


# ---------------------------------------------------------------- CLI


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="storage.py", description="校园相册存储客户端")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, help_text in (("verify", "只读核验已上传对象"), ("upload", "请求签名服务创建/复用对象")):
        node = sub.add_parser(name, help=help_text)
        node.add_argument("album", help="相册 JSON，文件名必须是 Q<正整数>.json")
        node.add_argument("--cache", required=True, help="本地对象目录")
        node.add_argument("--out", required=True, help="回执根目录")
    return parser


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        summary = run(args.album, args.cache, args.out, mode=args.cmd)
    except StorageError as exc:
        print("storage: %s" % exc.code, file=sys.stderr)
        return 1
    except OSError:
        print("storage: E_OS", file=sys.stderr)
        return 1
    payload = {"runId": summary["runId"], "qid": summary["qid"], "mode": summary["mode"],
               "ok": summary["ok"], "stages": summary["stages"]}
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
