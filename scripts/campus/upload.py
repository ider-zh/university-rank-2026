"""Upload reviewed campus photographs through the campus signing daemon.

The collector's job is small on purpose: for each reviewed catalogue entry it
checks the local WebP bytes against the recorded SHA-256, asks the local signing
daemon for one short-lived PUT URL, uploads with If-None-Match: *, and then
reads the object back through the public CDN to confirm the hash. It never
holds a storage credential and never deletes or overwrites an object.

Exit codes: 0 all photos are present and CDN-verified, 1 at least one photo
failed or mismatched, 2 the run could not start (bad input or no signer).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_SIGNER = "http://127.0.0.1:8791"
DEFAULT_CDN = "https://cdn.knogen.com:10444/buckets"
RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}


def sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def find_asset(assets: list[Path], digest: str) -> Path | None:
    for root in assets:
        candidate = root / f"{digest}.webp"
        if candidate.is_file():
            return candidate
    return None


def post_json(url: str, token: str, payload: dict, timeout: float = 10.0) -> tuple[int, dict]:
    body = json.dumps(payload).encode("utf-8")
    request = Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        try:
            return error.code, json.loads(error.read().decode("utf-8"))
        except ValueError:
            return error.code, {"error": "http-error", "message": str(error.code)}


def put_bytes(url: str, headers: dict, data: bytes, timeout: float = 60.0) -> tuple[int, dict]:
    request = Request(url, data=data, method="PUT", headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, {"etag": response.headers.get("ETag", "")}
    except HTTPError as error:
        return error.code, {"body": error.read(512).decode("utf-8", "replace")}
    except URLError:
        raise


def read_back(cdn_base: str, bucket: str, key: str, expected: str, attempts: int = 3) -> str:
    """Fetch the object through the CDN and return its SHA-256."""
    url = f"{cdn_base.rstrip('/')}/{bucket}/{key}"
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            request = Request(url, headers={"Cache-Control": "no-cache"})
            with urlopen(request, timeout=60) as response:
                digest = hashlib.sha256()
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
                actual = digest.hexdigest()
            if actual != expected:
                raise ValueError(f"cdn hash mismatch: {actual} != {expected}")
            return actual
        except (URLError, HTTPError, ValueError) as error:
            last = error
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"cdn readback failed for {key}: {last}")


def upload_photo(
    *,
    qid: str,
    entry: dict,
    asset: Path,
    signer: str,
    token: str,
    cdn_base: str,
    selftest: bool = False,
    attempts: int = 3,
    backoff: float = 0.5,
    sleeper=time.sleep,
) -> dict:
    digest = entry["hash"]
    actual, size = sha256_file(asset)
    if actual != digest:
        return {"hash": digest, "status": "hash-mismatch", "error": f"local file is {actual}"}
    if not isinstance(entry.get("reviewed"), bool) or not entry["reviewed"]:
        return {"hash": digest, "status": "not-reviewed"}
    licence = str(entry.get("license") or "").strip()
    if not licence:
        return {"hash": digest, "status": "no-licence"}

    request_body = {"qid": qid, "hash": digest, "size": size}
    if selftest:
        request_body["selftest"] = True

    last_error = ""
    for attempt in range(1, attempts + 1):
        status, reply = post_json(f"{signer.rstrip('/')}/sign", token, request_body)
        if status == 200 and reply.get("status") == "exists":
            key = reply.get("key") or f"{qid}/{digest}.webp"
            verified = read_back(cdn_base, reply.get("bucket", ""), key, digest)
            return {
                "hash": digest,
                "status": "reused",
                "key": key,
                "size": size,
                "cdnSha256": verified,
                "attempts": attempt,
            }
        if status == 200 and reply.get("status") == "signed":
            url = reply["url"]
            headers = dict(reply.get("headers") or {})
            try:
                put_status, put_reply = put_bytes(url, headers, asset.read_bytes())
            except URLError as error:
                last_error = f"network: {error.reason}"
                sleeper(backoff * (2 ** (attempt - 1)))
                continue
            if put_status in (200, 201):
                key = reply["key"]
                verified = read_back(cdn_base, reply["bucket"], key, digest)
                return {
                    "hash": digest,
                    "status": "uploaded",
                    "key": key,
                    "size": size,
                    "cdnSha256": verified,
                    "attempts": attempt,
                }
            if put_status == 412:
                # Someone created the same content-addressed object first: reuse it.
                key = reply["key"]
                verified = read_back(cdn_base, reply["bucket"], key, digest)
                return {
                    "hash": digest,
                    "status": "reused",
                    "key": key,
                    "size": size,
                    "cdnSha256": verified,
                    "attempts": attempt,
                }
            if put_status in RETRY_STATUS or put_status == 403:
                last_error = f"put {put_status}"
                sleeper(backoff * (2 ** (attempt - 1)))
                continue
            return {"hash": digest, "status": "rejected", "error": f"put {put_status}"}
        if status in RETRY_STATUS:
            last_error = f"sign {status}: {reply.get('error', '')}"
            sleeper(backoff * (2 ** (attempt - 1)))
            continue
        return {
            "hash": digest,
            "status": "rejected",
            "error": f"sign {status}: {reply.get('message') or reply.get('error') or ''}",
        }
    return {"hash": digest, "status": "failed", "error": last_error or "retries exhausted"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload reviewed campus WebP files")
    parser.add_argument("--qid", required=True)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--assets", action="append", default=[], type=Path)
    parser.add_argument("--signer", default=os.environ.get("CAMPUS_SIGNER", DEFAULT_SIGNER))
    parser.add_argument("--token-file", default=os.environ.get("CAMPUS_SIGN_TOKEN_FILE", ""))
    parser.add_argument("--cdn-base", default=os.environ.get("CAMPUS_CDN_BASE", DEFAULT_CDN))
    parser.add_argument("--report", type=Path)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--apply", action="store_true", help="perform uploads (default: plan only)")
    parser.add_argument("--selftest", action="store_true", help="sign into the scratch test bucket")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args(argv)

    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    if not isinstance(catalog, list):
        print("catalog must be a JSON array", file=sys.stderr)
        return 2
    assets = args.assets or [args.catalog.parent]
    entries = [entry for entry in catalog if isinstance(entry, dict) and entry.get("reviewed") is True]
    if args.limit:
        entries = entries[: args.limit]

    plan = []
    for entry in entries:
        digest = entry.get("hash", "")
        asset = find_asset(assets, digest)
        if asset is None:
            plan.append({"hash": digest, "status": "missing-local", "error": "no local webp"})
            continue
        actual, size = sha256_file(asset)
        plan.append(
            {
                "hash": digest,
                "status": "ready" if actual == digest else "hash-mismatch",
                "file": str(asset),
                "size": size,
                "actual": actual,
            }
        )

    summary = {"qid": args.qid, "apply": args.apply, "total": len(plan), "items": plan}
    if not args.apply:
        for item in plan:
            print(f"{item['status']:14s} {item['hash']}")
        if args.report:
            args.report.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return 0

    if not args.token_file:
        print("--token-file is required with --apply", file=sys.stderr)
        return 2
    token = Path(args.token_file).read_text(encoding="utf-8").strip()
    if not token:
        print("empty signer token", file=sys.stderr)
        return 2

    results = []
    failures = 0
    for entry, planned in zip(entries, plan):
        if planned["status"] != "ready":
            results.append(planned)
            failures += 1
            continue
        result = upload_photo(
            qid=args.qid,
            entry=entry,
            asset=Path(planned["file"]),
            signer=args.signer,
            token=token,
            cdn_base=args.cdn_base,
            selftest=args.selftest,
            attempts=args.attempts,
        )
        results.append(result)
        if result.get("status") not in {"uploaded", "reused"}:
            failures += 1
        print(f"{result.get('status'):14s} {result['hash']} {result.get('error', '')}".rstrip())

    summary["items"] = results
    summary["uploaded"] = sum(1 for r in results if r.get("status") == "uploaded")
    summary["reused"] = sum(1 for r in results if r.get("status") == "reused")
    summary["failed"] = failures
    if args.report:
        args.report.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"qid={args.qid} uploaded={summary['uploaded']} reused={summary['reused']} failed={failures}"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
