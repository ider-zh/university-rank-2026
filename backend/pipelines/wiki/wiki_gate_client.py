#!/usr/bin/env python3
"""Reference 227-side client for the 220 wiki content gate.

Standard library only. Handles 429 Retry-After and exponential backoff on
the client side; caches nothing itself (220 owns the persistent cache).
Prints status/X-Cache/retry information to stdout for reproducible tests.

Example:
  python3 wiki_gate_client.py --base http://127.0.0.1:8899 \
      --lang en --title "Harvard University" --out /tmp/harvard-en.json
"""

from __future__ import annotations

import argparse
import os
import json
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def fetch(url: str, timeout: int, max_attempts: int) -> tuple[int, dict, bytes]:
    for attempt in range(max_attempts):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            headers = dict(exc.headers) if exc.headers else {}
            if exc.code == 429:
                retry = headers.get("Retry-After") or headers.get("retry-after")
                try:
                    delay = float(retry) if retry is not None else 2.0**attempt
                except (TypeError, ValueError):
                    delay = 2.0**attempt
                delay = min(max(delay, 0.0), 30.0) + random.uniform(0, 0.2)
                print(
                    f"429 attempt={attempt + 1} retry_after={retry} sleeping={delay:.2f}",
                    flush=True,
                )
                if attempt + 1 < max_attempts:
                    time.sleep(delay)
                    continue
            return exc.code, headers, exc.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"network error attempt={attempt + 1}: {exc}", flush=True)
            if attempt + 1 < max_attempts:
                time.sleep(min(2.0**attempt, 20.0) + random.uniform(0, 0.2))
                continue
            return 502, {}, str(exc).encode("utf-8", "replace")
    return 502, {}, b""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default=os.getenv("UNIRANK_220_BASE_URL", "http://127.0.0.1:8899"))
    ap.add_argument("--lang", default="en")
    ap.add_argument("--title")
    ap.add_argument("--pageid")
    ap.add_argument("--revision")
    ap.add_argument("--qid")
    ap.add_argument("--path")
    ap.add_argument("--out")
    ap.add_argument("--timeout", type=int, default=30)
    ap.add_argument("--max-attempts", type=int, default=4)
    args = ap.parse_args()

    if args.qid:
        url = args.base + "/wikidata/sitelinks?" + urllib.parse.urlencode(
            {"qid": args.qid}
        )
    elif args.path:
        url = args.base + args.path
    elif args.pageid:
        parts = [args.base, "wiki", args.lang, "pageid", urllib.parse.quote(args.pageid, safe="")]
        url = "/".join(parts)
        if args.revision:
            url += "?" + urllib.parse.urlencode({"revision": args.revision})
    else:
        title = args.title or "Harvard University"
        url = "/".join(
            [args.base, "wiki", args.lang, "title", urllib.parse.quote(title, safe="")]
        )
        if args.revision:
            url += "?" + urllib.parse.urlencode({"revision": args.revision})

    status, headers, body = fetch(url, args.timeout, args.max_attempts)
    print(f"status={status} x_cache={headers.get('X-Cache') or headers.get('x-cache')}")
    print(f"url={url}")
    if args.out:
        with open(args.out, "wb") as fh:
            fh.write(body)
        print(f"saved={args.out} bytes={len(body)}")
    else:
        text = body.decode("utf-8", "replace")
        try:
            data = json.loads(text)
            summary = {
                k: data[k]
                for k in ("lang", "title", "pageid", "revid", "qid", "cache", "error")
                if k in data
            }
            if "content" in data:
                summary["content_chars"] = len(data["content"])
            if "sitelinks" in data:
                summary["sitelink_count"] = len(data["sitelinks"])
            print(json.dumps(summary, ensure_ascii=False))
        except ValueError:
            print(text[:500])
    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
