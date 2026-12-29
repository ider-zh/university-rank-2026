"""Run on the authorized SSH client, independently of the extractor."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from backend.pipelines.wiki.pilot.status import flush


def monitor(folder, receipts):
    if os.environ.get("STATUS_ENABLED") != "1" or not os.environ.get("STATUS_SSH"):
        return "disabled"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", folder):
        raise ValueError("invalid batch directory")
    host = os.environ["STATUS_SSH"]
    if host.startswith("-") or any(c.isspace() for c in host):
        raise ValueError("invalid SSH configuration")
    # Read only sealed v1 data or the last heartbeat, never payloads from model caches.
    script = (f"cd \"$UNIRANK_DATA_ROOT\"/wiki/{folder} && "
              "if test -f status-outbox.jsonl; then cat status-outbox.jsonl; "
              "else tail -1 heartbeat.jsonl; fi")
    wait = 2
    for _ in range(240):
        try:
            response = subprocess.run(["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                                       "-oConnectTimeout=5", host, script], capture_output=True,
                                      timeout=10, check=True)
            items = [json.loads(line) for line in response.stdout.splitlines()]
            counts = flush(items, receipts)
            if "unconfirmed" in counts:
                raise OSError("unconfirmed")
            if any(item["kind"] == "task" for item in items):
                return counts
            wait = 2
            time.sleep(30)
        except (OSError, subprocess.SubprocessError):
            time.sleep(wait)
            wait = min(120, wait*2)
    return "pending"


if __name__ == "__main__":
    print(monitor(sys.argv[1], Path(os.environ["UNIRANK_DATA_ROOT"])/"wiki-receipts"))
