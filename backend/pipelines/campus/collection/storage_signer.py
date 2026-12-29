"""storage_signer.py — 校园对象存储的本地签名/校验进程（标准库，Python 3.11 / Linux）。

客户端只能发一行 JSON ``{op, qid, sha256}``：qid 必须是严格字符串 ``Q<正整数>``，
不接受整数、不接受缺 Q、不接受前导零；历史 Q13371 永远只能 verify。

* 固定套接字（0660，父目录不可被组/其他人写），连接只读一行，长度 <= 512 字节。
* 受信白名单只读：``albums/<qid>.json``、``cache/<qid>/<sha256>.webp``、``approvals/``，
  以 Path 传给同目录 ``storage.load_album``，并核对 album.qid / item.qid / item.key。
* 重读受信本地 webp 复算 SHA256，之后才访问对象存储。
* 固定端点 storage.invalid:8333，不用代理、不跟随重定向、有超时、响应上限 16 MiB。
* GET 200 且回读哈希一致 -> reused；其余 GET 结果一律禁止写入。
* 仅严格解析 ``<Error><Code>NoSuchKey</Code></Error>`` + op=upload + 服务端配置
  allowCreate 严格为 True 时，做一次 ``if-none-match: *`` 条件 PUT 并回读校验 -> created。
* 412/409 竞争只再 GET 一次，一致则 reused，否则拒绝。
* GET / PUT 的 canonical request 末行均为 UNSIGNED-PAYLOAD，并把真实
  ``x-amz-content-sha256`` 签入头（GET 为空哈希、PUT 为 body 哈希，且必须等于 key）。
* 客户端永远看不到 URL / 签名 / 凭据；异常只返回固定 ``{"error":"E_DENIED"}``，无日志。
* 凭据只从 0600 的固定配置文件读取，不读环境变量；失败即拒绝启动。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import re
import socket
import stat
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple, Protocol
from urllib.parse import quote, urlsplit

__all__ = [
    "Denied", "Response", "Credentials", "Deps", "HttpTransport", "Transport",
    "parse_request", "handle", "respond", "read_request_line", "read_local_object",
    "load_config", "album_path", "cache_dir", "approval_dir", "object_path",
    "s3_error_code", "bind_socket", "serve", "main",
]

# ---------------------------------------------------------------- 固定常量
SOCKET_PATH = "/run/campus/storage.sock"
APPROVED_ROOT = "/etc/campus/approved"
CONFIG_PATH = "/etc/campus/signer.json"

BUCKET = "unirank-campus"
REGION = "us-east-1"
SERVICE = "s3"
ENDPOINT_HOST = os.getenv("CAMPUS_STORAGE_HOST", "storage.invalid")
ENDPOINT_PORT = 8333
BASE_URL = f"http://{ENDPOINT_HOST}:{ENDPOINT_PORT}"

PRESIGN_TTL = 60
MAX_OBJECT = 16 * 1024 * 1024
MAX_LINE = 512
IO_TIMEOUT = 5.0
PROTECTED_QID = "Q13371"

OP_VERIFY = "verify"
OP_UPLOAD = "upload"
ERROR_CODE = "E_DENIED"

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
QID_RE = re.compile(r"Q[1-9][0-9]*")
HEX64_RE = re.compile(r"[0-9a-f]{64}")
OBJECT_RE = re.compile(r"unirank-campus/Q[1-9][0-9]*/[0-9a-f]{64}\.webp")


class Denied(Exception):
    """内部失败信号，消息永不外泄。"""


class Response(NamedTuple):
    status: int
    headers: Mapping[str, str]
    body: bytes


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- 严格 JSON / 请求
def _reject_constant(_value: str) -> Any:
    raise ValueError("non-finite constant")


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for name, value in pairs:
        if name in obj:
            raise ValueError("duplicate key")
        obj[name] = value
    return obj


def parse_request(raw: bytes) -> tuple[str, str, str]:
    """严格解析一行：只能是 {op, qid, sha256}，qid 为严格字符串 Q<正整数>。"""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_LINE:
        raise Denied
    try:
        text = bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        raise Denied from None
    if not text or "\n" in text or "\r" in text:
        raise Denied
    try:
        doc = json.loads(text, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise Denied from None
    if type(doc) is not dict or set(doc) != {"op", "qid", "sha256"}:
        raise Denied
    op, qid, digest = doc["op"], doc["qid"], doc["sha256"]
    if type(op) is not str or op not in (OP_VERIFY, OP_UPLOAD):
        raise Denied
    if type(qid) is not str or not QID_RE.fullmatch(qid):  # 整数 / 缺 Q / 前导零都拒绝
        raise Denied
    if type(digest) is not str or not HEX64_RE.fullmatch(digest):
        raise Denied
    return op, qid, digest


# ---------------------------------------------------------------- 受信路径
def album_path(root: Path | str, qid: str) -> Path:
    return Path(root) / "albums" / f"{qid}.json"


def cache_dir(root: Path | str, qid: str) -> Path:
    return Path(root) / "cache" / qid


def approval_dir(root: Path | str) -> Path:
    return Path(root) / "approvals"


def object_path(qid: str, digest: str) -> str:
    return f"{BUCKET}/{qid}/{digest}.webp"


def read_local_object(root: Path | str, qid: str, digest: str) -> bytes:
    """只读地重读受信缓存 webp：不跟随符号链接，限制大小。"""
    path = cache_dir(root, qid) / f"{digest}.webp"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        raise Denied from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_OBJECT:
            raise Denied
        chunks: list[bytes] = []
        total = 0
        while True:
            block = os.read(fd, 65536)
            if not block:
                break
            total += len(block)
            if total > MAX_OBJECT:
                raise Denied
            chunks.append(block)
        return b"".join(chunks)
    except OSError:
        raise Denied from None
    finally:
        os.close(fd)


# ---------------------------------------------------------------- 凭据 / 进程配置
@dataclass(frozen=True)
class Credentials:
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)

    def __repr__(self) -> str:  # 永不泄露
        return "Credentials(<redacted>)"


def load_config(path: str = CONFIG_PATH) -> tuple[Credentials, bool]:
    """只从 0600 固定文件读取；allowCreate 必须是严格 bool，缺省为 False。"""
    try:
        info = os.lstat(path)
    except OSError:
        raise Denied from None
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise Denied
    try:
        raw = Path(path).read_bytes()
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs,
                         parse_constant=_reject_constant)
    except (OSError, ValueError, UnicodeError):
        raise Denied from None
    if type(doc) is not dict:
        raise Denied
    access_key, secret_key = doc.get("accessKey"), doc.get("secretKey")
    if type(access_key) is not str or type(secret_key) is not str:
        raise Denied
    if not access_key or len(secret_key) < 16:
        raise Denied
    flag = doc.get("allowCreate", False)
    if type(flag) is not bool:  # 字符串 "true" / 1 一律视为配置错误
        raise Denied
    return Credentials(access_key, secret_key), flag


# ---------------------------------------------------------------- SigV4 预签名（内部唯一入口）
def _uri_encode(value: str) -> str:
    return quote(value, safe="-_.~")


def _canonical_uri(key: str) -> str:
    return "/" + "/".join(_uri_encode(segment) for segment in key.split("/"))


def _presign(method: str, path: str, *, credentials: Credentials, body: bytes = b"",
             now: datetime | None = None, ttl: int = PRESIGN_TTL) -> tuple[str, dict[str, str]]:
    """只签 unirank-campus/Q<正整数>/<64hex>.webp 的 GET / PUT；头一律内部生成。"""
    if method not in ("GET", "PUT") or type(path) is not str or not OBJECT_RE.fullmatch(path):
        raise Denied
    digest = path.rsplit("/", 1)[1][: -len(".webp")]
    if method == "GET":
        if body not in (b"", None):
            raise Denied
        payload = EMPTY_SHA256
    else:
        if not isinstance(body, (bytes, bytearray)) or not body:
            raise Denied
        body = bytes(body)
        if sha256_hex(body) != digest:  # body 必须与 key 中的哈希一致
            raise Denied
        payload = digest
    if type(ttl) is not int or not (1 <= ttl <= PRESIGN_TTL):
        raise Denied

    moment = (now or _utcnow()).astimezone(timezone.utc)
    amz_date = moment.strftime("%Y%m%dT%H%M%SZ")
    datestamp = amz_date[:8]
    scope = f"{datestamp}/{REGION}/{SERVICE}/aws4_request"

    headers: dict[str, str] = {
        "host": f"{ENDPOINT_HOST}:{ENDPOINT_PORT}",
        "x-amz-content-sha256": payload,
    }
    if method == "PUT":  # 写入必须带条件、长度、md5、类型
        headers.update({
            "if-none-match": "*",
            "content-type": "image/webp",
            "content-length": str(len(body)),
            "content-md5": base64.b64encode(
                hashlib.md5(body, usedforsecurity=False).digest()).decode("ascii"),
        })

    signed_names = sorted(headers)
    canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in signed_names)
    signed_headers = ";".join(signed_names)

    query = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{credentials.access_key}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(ttl),
        "X-Amz-SignedHeaders": signed_headers,
    }
    canonical_query = "&".join(
        f"{_uri_encode(name)}={_uri_encode(value)}" for name, value in sorted(query.items())
    )
    canonical_request = "\n".join(
        (method, _canonical_uri(path), canonical_query, canonical_headers,
         signed_headers, "UNSIGNED-PAYLOAD")
    )
    string_to_sign = "\n".join(
        ("AWS4-HMAC-SHA256", amz_date, scope,
         sha256_hex(canonical_request.encode("utf-8")))
    )
    signing_key = ("AWS4" + credentials.secret_key).encode("utf-8")
    for part in (datestamp, REGION, SERVICE, "aws4_request"):
        signing_key = hmac.new(signing_key, part.encode("utf-8"), hashlib.sha256).digest()
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    url = f"{BASE_URL}{_canonical_uri(path)}?{canonical_query}&X-Amz-Signature={signature}"
    return url, {name: value for name, value in headers.items() if name != "host"}


# ---------------------------------------------------------------- 传输
class Transport(Protocol):
    def request(self, method: str, url: str, headers: Mapping[str, str],
                body: bytes | None, timeout: float = IO_TIMEOUT) -> Response: ...


class HttpTransport:
    """只连固定 storage.invalid:8333；不用代理、不跟随重定向、限制响应大小。"""

    def request(self, method: str, url: str, headers: Mapping[str, str],
                body: bytes | None = None, timeout: float = IO_TIMEOUT) -> Response:
        parts = urlsplit(url)
        try:
            port = parts.port or 80
        except ValueError:
            raise Denied from None
        if (parts.scheme != "http" or parts.hostname != ENDPOINT_HOST or port != ENDPOINT_PORT
                or parts.username or parts.password or parts.fragment
                or not parts.path.startswith("/")):
            raise Denied
        target = f"{parts.path}?{parts.query}" if parts.query else parts.path
        conn = http.client.HTTPConnection(ENDPOINT_HOST, ENDPOINT_PORT, timeout=timeout)
        try:
            conn.request(method, target, body=body, headers=dict(headers))
            resp = conn.getresponse()
            data = resp.read(MAX_OBJECT + 1)
            if len(data) > MAX_OBJECT:
                raise Denied
            return Response(resp.status, {k.lower(): v for k, v in resp.getheaders()}, data)
        except Denied:
            raise
        except (OSError, http.client.HTTPException):
            raise Denied from None
        finally:
            conn.close()


def s3_error_code(body: bytes) -> str:
    """严格解析 XML <Error><Code>…</Code></Error>，其它形状一律返回空串。"""
    if not body or len(body) > 4096:
        return ""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return ""
    if root.tag != "Error":
        return ""
    code = root.findtext("Code")
    return code.strip() if isinstance(code, str) else ""


# ---------------------------------------------------------------- 依赖容器（测试可注入）
@dataclass
class Deps:
    storage: Any
    transport: Transport
    credentials: Credentials
    approved_root: Path = field(default_factory=lambda: Path(APPROVED_ROOT))
    allow_create: bool = False
    presign_ttl: int = PRESIGN_TTL
    io_timeout: float = IO_TIMEOUT
    clock: Callable[[], datetime] = _utcnow


# ---------------------------------------------------------------- 业务判定
def _load_album(deps: Deps, album: Path, cache: Path, approval: Path, mode: str) -> Mapping[str, Any]:
    try:
        result = deps.storage.load_album(album, cache, approval, mode)
    except Denied:
        raise
    except Exception:
        raise Denied from None
    if not isinstance(result, Mapping):
        raise Denied
    return result


def _confirm_item(album: Mapping[str, Any], qid: str, digest: str) -> None:
    """album.qid、item.qid、item.key 必须与请求一致。"""
    if album.get("qid") != qid:
        raise Denied
    items = album.get("items")
    if not isinstance(items, (list, tuple)):
        raise Denied
    expected = f"{qid}/{digest}.webp"
    for item in items:
        if not isinstance(item, Mapping):
            continue
        if (item.get("qid") == qid and item.get("sha256") == digest
                and item.get("key") == expected):
            return
    raise Denied


def _send(deps: Deps, method: str, url: str, headers: Mapping[str, str],
          body: bytes | None) -> Response:
    try:
        return deps.transport.request(method, url, headers, body, deps.io_timeout)
    except Denied:
        raise
    except Exception:
        raise Denied from None


def _get(deps: Deps, key: str) -> Response:
    url, headers = _presign("GET", key, credentials=deps.credentials,
                            now=deps.clock(), ttl=deps.presign_ttl)
    return _send(deps, "GET", url, headers, None)


def _put(deps: Deps, key: str, body: bytes) -> Response:
    url, headers = _presign("PUT", key, credentials=deps.credentials, body=body,
                            now=deps.clock(), ttl=deps.presign_ttl)
    return _send(deps, "PUT", url, headers, body)


def handle(op: str, qid: str, digest: str, deps: Deps) -> dict[str, Any]:
    """单个请求的完整判定；任何失败路径都抛 Denied，由 respond 统一脱敏。"""
    if op not in (OP_VERIFY, OP_UPLOAD):
        raise Denied
    if qid == PROTECTED_QID and op != OP_VERIFY:  # 历史校永远只读
        raise Denied

    root = Path(deps.approved_root)
    album = _load_album(deps, album_path(root, qid), cache_dir(root, qid),
                        approval_dir(root), op)
    _confirm_item(album, qid, digest)

    local = read_local_object(root, qid, digest)
    if sha256_hex(local) != digest:
        raise Denied

    key = object_path(qid, digest)
    current = _get(deps, key)
    if current.status == 200:
        if sha256_hex(current.body) != digest:
            raise Denied  # 远端与审核内容冲突：绝不写入
        return {"action": "reused", "sha256": digest, "bytes": len(current.body)}

    if current.status != 404 or s3_error_code(current.body) != "NoSuchKey":
        raise Denied  # 403 / 非 404 / 缺桶 / 非严格 NoSuchKey 一律拒绝

    if op != OP_UPLOAD or not deps.allow_create:
        raise Denied  # verify 永不写；开关关闭不创建

    created = _put(deps, key, local)
    if created.status in (200, 201):
        check = _get(deps, key)
        if check.status != 200 or sha256_hex(check.body) != digest:
            raise Denied
        return {"action": "created", "sha256": digest, "bytes": len(check.body)}

    if created.status in (409, 412):  # 并发竞争：只再 GET 一次
        again = _get(deps, key)
        if again.status != 200 or sha256_hex(again.body) != digest:
            raise Denied
        return {"action": "reused", "sha256": digest, "bytes": len(again.body)}
    raise Denied


# ---------------------------------------------------------------- 套接字协议
def respond(deps: Deps, raw: bytes) -> bytes:
    """单行请求 -> 单行响应；任何异常只输出固定安全码。"""
    try:
        op, qid, digest = parse_request(raw)
        result = handle(op, qid, digest, deps)
        payload: dict[str, Any] = {"action": result["action"], "sha256": result["sha256"],
                                   "bytes": int(result["bytes"])}
    except Exception:
        payload = {"error": ERROR_CODE}
    try:
        data = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    except Exception:
        return b'{"error":"E_DENIED"}\n'
    if len(data) > MAX_LINE:
        return b'{"error":"E_DENIED"}\n'
    return data + b"\n"


def read_request_line(conn: Any, limit: int = MAX_LINE) -> bytes:
    """读且只读一行；超长、无换行、换行后仍有字节都拒绝。"""
    buf = bytearray()
    while True:
        remaining = limit + 1 - len(buf)
        if remaining <= 0:
            raise Denied
        try:
            chunk = conn.recv(remaining)
        except (socket.timeout, TimeoutError):
            raise Denied from None
        except OSError:
            raise Denied from None
        if not chunk:
            raise Denied
        buf.extend(chunk)
        index = buf.find(b"\n")
        if index >= 0:
            if index > limit or len(buf) > index + 1:
                raise Denied
            return bytes(buf[:index])


def prepare_socket_parent(path: str) -> str:
    parent = os.path.dirname(path)
    if not parent:
        raise Denied
    try:
        info = os.stat(parent)
    except OSError:
        raise Denied from None
    if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022:
        raise Denied  # 目录不存在或组/其他人可写
    return parent


def bind_socket(path: str = SOCKET_PATH) -> socket.socket:
    """只绑新套接字：已存在任何文件都不覆盖，绑定后校验权限为 0660。"""
    prepare_socket_parent(path)
    if os.path.lexists(path) or len(os.fsencode(path)) >= 108:
        raise Denied
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    previous = os.umask(0o007)
    try:
        sock.bind(path)
    except OSError:
        sock.close()
        raise Denied from None
    finally:
        os.umask(previous)
    try:
        os.chmod(path, 0o660)
        info = os.lstat(path)
        if not stat.S_ISSOCK(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o660:
            raise Denied
        sock.listen(8)
    except BaseException:
        sock.close()
        raise
    return sock


def serve(deps: Deps, sock: socket.socket) -> None:
    """串行处理连接：一连接一行、一行一响应、无日志。"""
    while True:
        try:
            conn, _ = sock.accept()
        except OSError:
            return
        try:
            conn.settimeout(deps.io_timeout)
            try:
                line = read_request_line(conn)
            except Denied:
                line = None
            data = respond(deps, line) if line is not None else b'{"error":"E_DENIED"}\n'
            try:
                conn.sendall(data)
            except OSError:
                pass
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass


def _storage_module() -> Any:
    """生产用同目录 storage.py；作为 backend.pipelines.campus.collection 包导入时用相对导入。"""
    try:
        from . import storage as module  # type: ignore[import-not-found]
    except ImportError:
        module = None
    if module is not None:
        if not callable(getattr(module, "load_album", None)):
            raise Denied
        return module
    import importlib.util

    location = Path(__file__).resolve().parent / "storage.py"
    spec = importlib.util.spec_from_file_location("campus_storage", location)
    if spec is None or spec.loader is None:
        raise Denied
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception:
        raise Denied from None
    if not callable(getattr(module, "load_album", None)):
        raise Denied
    return module


def main() -> int:
    try:
        credentials, allow_create = load_config()
        deps = Deps(storage=_storage_module(), transport=HttpTransport(),
                    credentials=credentials, allow_create=allow_create)
        sock = bind_socket()
    except Denied:
        return 1
    try:
        serve(deps, sock)
    except KeyboardInterrupt:
        return 0
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
