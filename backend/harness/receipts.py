"""Canonical payloads and redacted gateway receipts."""
import hashlib
import json
import os
import re
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path


def require(value, reason):
    if not value:
        raise ValueError(reason)


def decode(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "duplicate key")
        return result

    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: require(False, "non-finite"))


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else encode(data).encode()).hexdigest()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + uuid.uuid4().hex)
    tmp.write_bytes(data)
    os.replace(tmp, path)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def cause(exc):
    # Keep exception types, code locations and line numbers, never the exception message.
    return {
        "error": type(exc).__name__,
        "frames": [
            {"file": Path(t.filename).name, "line": t.lineno, "fn": t.name}
            for t in traceback.extract_tb(exc.__traceback__)[-6:]
        ],
    }


def save_json(file, doc):
    file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    atomic(file, (encode(doc) + "\n").encode("utf-8"))


def tokens(usage):
    inp, out = usage["prompt_tokens"], usage["completion_tokens"]
    total = usage["total_tokens"]
    cache = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
    reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
    require(
        all(type(x) is int and x >= 0 for x in (inp, out, total, cache, reasoning))
        and inp + out == total
        and inp > 0
        and cache <= inp
        and reasoning <= out,
        "usage",
    )
    return {
        "input": inp - cache,
        "output": out - reasoning,
        "reasoning": reasoning,
        "total": total,
        "cache": {"read": cache, "write": 0},
    }


def checked_meter(execution, records):
    ids = [r["id_sha256"] for r in execution["requests"]]
    require(all(isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key) for key in ids), "gateway id")
    require(0 < len(set(ids)) == len(ids) == len(records) <= 5, "unexpected request count")
    table = {}
    for raw in records:
        key, typ, inputs, outputs, cost, seconds, stream = raw.strip().split("|")
        failed_last = (
            key == ids[-1]
            and execution.get("state") == "error"
            and (
                execution.get("reason") == "gateway.stream-error"
                or execution.get("interruptedStream") is True
            )
        )
        # New API can leave stream_status empty for a non-streaming Chat Completion.
        if (
            stream == ""
            and any(r["id_sha256"] == key and r.get("nonstream") is True for r in execution["requests"])
            and not failed_last
        ):
            stream = "ok"
        require(
            key in ids and key not in table and typ == "2" and stream == ("error" if failed_last else "ok"),
            "gateway response",
        )
        require(all(re.fullmatch(r"[0-9]{1,12}", v) for v in [inputs, outputs, cost, seconds]), "meter type")
        table[key] = {
            "input": int(inputs),
            "output": int(outputs),
            "quota": int(cost),
            "seconds": int(seconds),
        }
        if failed_last:
            table[key]["stream"] = "error"
    return checked_usage(execution, table)


def checked_usage(execution, table):
    ids = [r["id_sha256"] for r in execution["requests"]]
    require(execution["state"] in ("completed", "error") and ids and len(ids) == len(table)
            and set(ids) == set(table), "unmatched invoice")
    for req in execution["requests"]:
        actual = table[req["id_sha256"]]
        require(all(type(actual.get(field)) is int and 0 <= actual[field] < 10**12
                    for field in ("quota", "seconds", "input", "output")), "invalid invoice")
        t = req["tokens"]
        if actual.get("stream") == "error" or (
            req["id_sha256"] == ids[-1]
            and execution["state"] == "error"
            and execution.get("reason") in {"harness.memory-limit", "harness.no-progress"}
        ):
            require(
                req.get("accounting") == "gateway-only"
                and type(t["total"]) is int
                and t == {"total": actual["input"] + actual["output"]},
                "aborted request accounting",
            )
            continue
        parts = (t["input"], t["output"], t["cache"]["read"], t["cache"]["write"], t["reasoning"], t["total"])
        require(
            all(type(part) is int and part >= 0 for part in parts)
            and actual["input"] == t["input"] + t["cache"]["read"] + t["cache"]["write"]
            and actual["output"] == t["output"] + t["reasoning"]
            and actual["input"] + actual["output"] == t["total"],
            "gateway tokens",
        )
    return table
