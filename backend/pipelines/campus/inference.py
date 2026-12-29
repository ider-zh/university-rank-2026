"""Fixed 227 inference adapter. Reuse the campus validators and shared lease."""

import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from backend.agents.campus.planning import confirmed_text, legacy_reference, legacy_text, lookup_text

from . import config
from .fetch import CacheMiss, save

# The same program runs on the deployment host or via SSH from a capture machine.
PROGRAM = """
import base64, json, sys, tempfile
from pathlib import Path
import configure, vision
request = json.load(sys.stdin)
with tempfile.TemporaryDirectory() as wd:
    vision.STATE_DIR = Path(wd)
    if request.get('lookup'):
        print(json.dumps(vision.lookup_text(request['qid'], request['prompt'], 'plan')))
    elif request.get('jpeg'):
        configure.verify()
        path = Path(wd)/'review.jpg'
        path.write_bytes(base64.b64decode(request['jpeg'],validate=True))
        vision.call('direct', path, qid=request['qid'])
    else:
        vision.call('plan', text=request['prompt'], qid=request['qid'], legacy=request.get('legacy'))
"""
KEYS = ("aliases", "landmarks", "scenes", "categories")


def validate_plan(rec):
    if rec.get("route") not in ("1.19.6", "2.6.7", "plan") or not (legacy_text(rec) or confirmed_text(rec)):
        raise ValueError("unconfirmed plan")
    for k in KEYS:
        values = rec["result"][k]
        if (
            not isinstance(values, list)
            or not 1 <= len(values) <= 20
            or not all(isinstance(s, str) and 2 <= len(s.strip()) <= 150 for s in values)
        ):
            raise ValueError("invalid plan " + k)


def execute(request, remote):
    jpeg = request["jpeg"]
    if remote:
        import shlex

        cmd = [
            "ssh",
            "-oBatchMode=yes",
            "-oConnectTimeout=8",
            os.environ["CAMPUS_SSH_HOST"],
            "cd " + shlex.quote(os.environ["CAMPUS_REMOTE_COLLECTION"]) + " && "
            + shlex.join([os.environ["CAMPUS_REMOTE_PYTHON"], "-B", "-c", PROGRAM]),
        ]
    else:
        cmd = [sys.executable, "-B", "-c", PROGRAM]
    for attempt in range(2 if jpeg else 1):
        output = subprocess.run(
            cmd,
            check=False,
            env={k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")},
            cwd=config.REPO_ROOT / "backend/pipelines/campus/collection",
            input=json.dumps(request).encode(),
            capture_output=True,
            timeout=470 if jpeg else 990,
        )
        if not output.returncode:
            break
        if not jpeg or attempt or output.returncode != 255:
            raise RuntimeError(f"inference adapter exit {output.returncode}")
        time.sleep(8)
    return json.loads(output.stdout)


def invoke(root, qid, prompt="", jpeg=b"", remote=False, replay=None):
    request = {"qid": qid, "prompt": prompt, "jpeg": base64.b64encode(jpeg).decode()}
    tag = hashlib.sha256(jpeg or prompt.encode()).hexdigest()
    folder = (replay or root) / ("vision" if jpeg else "plans")
    path = folder / f"{qid}-{tag}.json"
    if path.exists():
        rec = json.loads(path.read_text(encoding="utf8"))
        if (
            rec.get("error")
            or rec.get("qid") != qid
            or rec.get("sha256" if jpeg else "promptHash") != tag
            or (
                not jpeg
                and (
                    rec.get("model") != "newapi/qwen4-35b-a3b"
                    or rec.get("prompt") != prompt
                )
            )
        ):
            raise ValueError("cached inference identity mismatch")
        if not jpeg:
            if not legacy_text(rec):
                proof = (execute(dict(request, lookup=True), remote) if remote and not replay
                         else lookup_text(qid, prompt, "plan"))
                if not proof or any(proof[k] != rec.get(k) for k in ("task", "requestIds", "result")):
                    raise ValueError("unconfirmed cached plan")
            validate_plan(rec)
        if replay:
            with (root / "replayed-model.jsonl").open("a", encoding="utf8") as out:
                print(
                    json.dumps({"qid": qid, "key": tag, "model": rec["model"], "route": rec["route"]}),
                    file=out,
                )
        return rec
    if replay:
        raise CacheMiss(tag)
    folder.mkdir(parents=True, exist_ok=True)
    if not jpeg:
        request["legacy"] = legacy_reference(folder / "calls.jsonl", qid, tag)
    rec = execute(request, remote)
    rec["prompt"] = prompt or "backend/pipelines/campus/collection/vision.py:prompt"
    with (folder / "calls.jsonl").open("a", encoding="utf8") as log:
        print(json.dumps(rec, ensure_ascii=False), file=log)
    if rec.get("error") or rec["qid"] != qid or (rec["sha256"] if jpeg else rec["promptHash"]) != tag:
        raise RuntimeError(rec.get("error", "inference identity mismatch"))
    if not jpeg:
        validate_plan(rec)
    save(path, rec)
    return rec


def plan(root: Path, qid, names, remote=False, replay=None):
    prompt = (
        "Plan Wikimedia Commons photo searches for this university only. "
        "Give multilingual names (English, Chinese, local language), six specific campus "
        "buildings or landmarks, four campus scene search terms, and five likely Commons "
        "category names including main category and campus subcategories in English. "
        "No URLs, no tools. Use only short strings, no prose. Return exactly one JSON object "
        "with four arrays of strings keyed aliases, landmarks, scenes, categories. Data: "
        + json.dumps([qid, names], ensure_ascii=False)
    )
    return invoke(root, qid, prompt=prompt, remote=remote, replay=replay)["result"]
