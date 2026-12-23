"""Non-blocking sidecar: durable v1 queue and explicit trusted SSH transport."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from backend.status.metrics import validate

RECEIVER = "python3 ~/project/unirank-status/metrics.py"


def wire(e, now):
    validate(e, now)
    raw = json.dumps(e, separators=(",", ":"), sort_keys=True).encode()
    if e["module"] != "wiki" or len(raw) > 1024:
        raise ValueError("invalid wiki event")
    return raw


def send(e, transport=subprocess.run):
    if os.getenv("STATUS_ENABLED") != "1":
        return "disabled"
    now = int(time.time())
    raw = wire(e, now)
    if e["kind"] == "heartbeat" and now-e["at"] >= 120:
        return "expired"
    host = os.environ.get("STATUS_SSH")
    if not host or host.startswith("-") or any(x.isspace() for x in host):
        return "unconfigured"
    cmd = ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=5", host]
    try:
        result = transport(cmd+[RECEIVER], input=raw, capture_output=True, timeout=8)
        if result.returncode or result.stdout.strip() not in (b"accepted", b"duplicate"):
            return "unconfirmed"
        check = transport(cmd+[RECEIVER+" --verify"], input=raw, capture_output=True, timeout=8)
        if check.returncode or check.stdout.strip() != b"verified":
            return "unconfirmed"
        return result.stdout.strip().decode()+"_verified"
    except (OSError, subprocess.SubprocessError):
        return "unconfirmed"


def flush(items, receipts):
    counts = Counter()
    receipts.mkdir(parents=True, exist_ok=True)
    next_write = 0
    for e in sorted(items, key=lambda e: (e["kind"] != "heartbeat", -e["at"])):
        raw = wire(e, int(time.time()))
        key = hashlib.sha256(raw).hexdigest()
        dest = receipts/key
        if dest.exists():
            counts[dest.read_text()] += 1
            continue
        if e["kind"] == "heartbeat" and time.time()-e["at"] >= 120:
            counts["expired"] += 1
            continue
        for attempt in range(3):
            time.sleep(max(0, next_write - time.monotonic()))
            next_write = time.monotonic()+1.05
            outcome = send(e)
            if outcome != "unconfirmed":
                break
            time.sleep(2**attempt)
        counts[outcome] += 1
        if outcome in ("disabled", "unconfigured", "unconfirmed"):
            break
        dest.write_text(outcome)
    return dict(counts)
