"""Text-only campus jobs. Image bytes never enter the planning ledger."""
import hashlib
import json
import os
from pathlib import Path
import re

PLAN = ("aliases", "landmarks", "scenes", "categories")
STRINGS = {"type": "array", "items": {"type": "string", "minLength": 2, "maxLength": 150},
           "minItems": 1, "maxItems": 20}


def schema(size):
    if size is None:
        return {"type": "object", "required": list(PLAN), "additionalProperties": False,
                "properties": {key: STRINGS for key in PLAN}}
    return {"type": "object", "required": ["indices"], "additionalProperties": False,
            "properties": {"indices": {"type": "array", "uniqueItems": True,
                                       "items": {"type": "integer", "minimum": 0, "maximum": size-1}},
                           "categories": STRINGS}}


def legacy_text(record):
    return record.get("route") in (None, "1.19.6", "2.6.7") and not any(
        key in record for key in ("state", "settled", "task", "requestIds")
    )


def confirmed_text(record):
    return record.get("state") == "completed" and record.get("settled") is True


def task_for(qid, text, kind):
    from backend.harness.jobs import Task

    return Task(domain="campus", subject=qid, locale="multilingual", revision="commons-v1",
                kind=kind, evidence=hashlib.sha256(text.encode()).hexdigest())


def lookup_text(qid, text, kind):
    from backend.harness.jobs import lookup

    root = os.getenv("UNIRANK_HARNESS_ROOT")
    if not root:
        return None
    task = task_for(qid, text, kind)
    receipt = lookup(Path(root), task.key)
    if not receipt or not confirmed_text(receipt) or receipt["key"] != task.key:
        return None
    if receipt["simulated"] and os.getenv("UNIRANK_HARNESS_LIVE") == "1":
        return None
    return dict(task=task.key, requestIds=receipt["requestIds"], result=receipt["result"])


def legacy_reference(path, qid, digest):
    if not path.is_file():
        return None
    with path.open("rb") as source:
        for line in source:
            row = json.loads(line)
            if (row.get("qid") in (qid, None) and row.get("promptHash") == digest
                    and row.get("route") not in ("plan", "discovery")):
                return hashlib.sha256(line).hexdigest()
    return None


def plan_text(qid, text, links, record, *, legacy=None, root=None, mock=None, loopback=None):
    from backend.harness.jobs import block_legacy, lookup, run_model

    if not re.fullmatch(r"Q[1-9]\d*", qid) or not text.strip():
        raise ValueError("invalid campus task")
    root = root or Path(os.environ["UNIRANK_HARNESS_ROOT"])
    task = task_for(qid, text, "plan" if links is None else "discovery")
    record["task"] = task.key
    if legacy:
        block_legacy(root, task.model_dump(), legacy)
        raise RuntimeError("execution_unknown")
    live = os.getenv("UNIRANK_HARNESS_LIVE") == "1"
    if live and (not Path(os.environ.get("UNIRANK_MODEL_INDEX", "")).is_absolute()
                 or not os.environ.get("UNIRANK_MODEL_INDEX_ID", "").strip()):
        raise ValueError("missing shared index")
    receipt = lookup(root, task.key)
    if receipt is None:
        receipt = run_model(root, {"task": task.model_dump(), "prompt": text, "stream": True,
                                   "schema": schema(None if links is None else len(links))},
                            mock=mock, loopback=loopback, live=live)
    record.update(state=receipt["state"], requestIds=receipt["requestIds"],
                  reused=receipt["reused"], settled=receipt["settled"])
    if not confirmed_text(receipt) or receipt["simulated"] != (mock is not None or loopback is not None):
        raise RuntimeError("unconfirmed planning result")
    return receipt["result"]
