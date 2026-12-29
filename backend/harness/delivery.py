"""Status transport shared by the Research and model usage outboxes."""
import json
import os
import re
import subprocess
import sys
import time

from backend.status.metrics import validate


def enabled():
    remote = os.getenv("RESEARCH_STATUS_COMMAND") and re.fullmatch(
        r"[a-zA-Z0-9][\w.-]*", os.getenv("STATUS_SSH", "")
    )
    return os.getenv("STATUS_ENABLED") == "1" and bool(os.getenv("STATUS_DB") or remote)


def deliver(payload, module=None):
    if not enabled():
        return False
    local = os.getenv("STATUS_DB")
    if local:
        command = [sys.executable, "-B", "-m", "backend.status.metrics"]
    else:
        command = ["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                   os.environ["STATUS_SSH"], os.environ["RESEARCH_STATUS_COMMAND"]]
    for attempt in range(3):
        try:
            item = json.loads(payload)
            validate(item, int(time.time()))
            if (module and item["module"] != module) or len(payload.encode()) > 1024:
                raise ValueError()
            proc = subprocess.run(command, input=payload.encode(), timeout=8, capture_output=True, check=True)
            if local and proc.stdout.strip() == b"duplicate":
                verified = subprocess.run([*command, "--verify"], input=payload.encode(), timeout=8,
                                          capture_output=True, check=True)
                return verified.stdout.strip() == b"verified"
            if proc.stdout.strip() in (b"accepted", b"duplicate"):
                return True
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            pass
        if attempt < 2:
            time.sleep(2 ** attempt)
    return False
