"""Minimal AWS Signature Version 4 query presigner (stdlib only).

Only PUT presigning is needed by the campus uploader: the signing daemon holds
the storage credential, the collector only receives one short-lived URL for one
object. Keeping this small and explicit avoids pulling an AWS SDK onto 227.
"""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone
from urllib.parse import quote

ALGORITHM = "AWS4-HMAC-SHA256"
UNSIGNED_PAYLOAD = "UNSIGNED-PAYLOAD"


def _quote(value: str, safe: str = "-_.~") -> str:
    return quote(value, safe=safe)


def canonical_uri(bucket: str, key: str) -> str:
    """S3-style canonical path: each segment encoded once, slashes kept."""
    return "/" + _quote(bucket) + "/" + "/".join(_quote(part) for part in key.split("/"))


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def presign_put(
    *,
    endpoint: str,
    bucket: str,
    key: str,
    access_key: str,
    secret_key: str,
    region: str = "us-east-1",
    expires: int = 300,
    now: datetime | None = None,
    extra_headers: dict[str, str] | None = None,
    session_token: str | None = None,
) -> str:
    """Return a presigned PUT URL for exactly one bucket/key pair."""
    if expires < 1 or expires > 604800:
        raise ValueError("expires must be between 1 and 604800 seconds")
    endpoint = endpoint.rstrip("/")
    scheme, _, host_path = endpoint.partition("://")
    host = host_path.split("/", 1)[0]
    if not scheme or not host:
        raise ValueError("endpoint must look like http://host:port")

    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    amz_date = moment.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = moment.strftime("%Y%m%d")

    headers = {"host": host}
    for name, value in (extra_headers or {}).items():
        headers[name.lower()] = value
    signed_header_names = sorted(headers)
    canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in signed_header_names)
    signed_headers = ";".join(signed_header_names)

    query = {
        "X-Amz-Algorithm": ALGORITHM,
        "X-Amz-Credential": f"{access_key}/{date_stamp}/{region}/s3/aws4_request",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(expires),
        "X-Amz-SignedHeaders": signed_headers,
    }
    if session_token:
        query["X-Amz-Security-Token"] = session_token
    canonical_query = "&".join(
        f"{_quote(name)}={_quote(value)}" for name, value in sorted(query.items())
    )

    uri = canonical_uri(bucket, key)
    canonical_request = "\n".join(
        ["PUT", uri, canonical_query, canonical_headers, signed_headers, UNSIGNED_PAYLOAD]
    )
    scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            ALGORITHM,
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    k_date = _sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, "s3")
    k_signing = _sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    return f"{scheme}://{host}{uri}?{canonical_query}&X-Amz-Signature={signature}"
