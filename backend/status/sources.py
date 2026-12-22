"""Receive a single aggregate from the trusted sampler. No network listener."""
import json
import os
import sys
from pathlib import Path

STATE = Path.home()/".local/share/unirank-status"
FIELDS = {"model": {"start","last","total","tasks","ok","d0","at"},
          "catalog": {"schools","facts","last","at"}}


def checked(name, obj):
    base = FIELDS[name]
    allowed = base | ({f"h{i}" for i in range(24)} if name == "model" else set())
    if not base <= set(obj) <= allowed or any(type(x) is not int or not 0 <= x < 2**53
                                             for x in obj.values()):
        raise ValueError()
    if obj["last"] > obj["at"] or ("ok" in obj and obj["ok"] > obj["tasks"]):
        raise ValueError()
    return obj


def save(path, obj):
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(obj, allow_nan=False, separators=(",", ":")))
    tmp.replace(path)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        name = sys.argv[1]
        data = checked(name, json.loads(sys.stdin.buffer.read(1024)))
        save(STATE/(name+".json"), data)
    except Exception:
        sys.exit(1)
