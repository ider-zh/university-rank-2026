"""Metered 227 OpenCode process. Adapted from the SCU single-run fixture."""

import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess

import threading
import time
from urllib.parse import urlsplit

BASE = Path(__file__).resolve().parents[3]
HOME = Path.home()
EXE = HOME / ".opencode/bin/opencode"
MODEL = "qwen4-35b-a3b"
TOKEN = secrets.token_hex(24)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def record(**row):
    with (RUN / "timeline.jsonl").open("a") as stream:
        stream.write(json.dumps(dict(at=time.time(), **row)) + "\n")


class Meter(BaseHTTPRequestHandler):
    """One local client. Forward the original request body unchanged, log only timing and ID hashes."""

    seen = set()
    closed = False

    def log_message(self, *args):
        pass

    def do_POST(self):
        n = int(self.headers.get("content-length", "0"))
        if (
            self.path != "/v1/chat/completions"
            or not 0 < n <= 1024 * 1024
            or self.headers.get("authorization") != "Bearer " + TOKEN
            or Meter.closed
        ):
            return self.send_error(403)
        data = self.rfile.read(n)
        payload = json.loads(data)
        key = hashlib.sha256(data).hexdigest()
        if payload["model"] != MODEL or key in self.seen or len(self.seen) >= 6:
            return self.send_error(403)
        self.seen.add(key)
        seq = len(self.seen)
        record(
            kind="request",
            seq=seq,
            body_sha256=key,
            tools=[t["function"]["name"] for t in payload.get("tools", [])],
        )
        upstream = http.client.HTTPConnection(gateway.hostname, gateway.port, timeout=600)
        try:
            upstream.request(
                "POST",
                self.path,
                data,
                {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + provider["options"]["apiKey"],
                },
            )
            resp = upstream.getresponse()
            ids = {k.lower(): digest(v) for k, v in resp.getheaders() if k.lower().endswith("request-id")}
            record(kind="headers", seq=seq, status=resp.status, ids=ids)
            self.send_response(resp.status)
            self.send_header("Content-Type", resp.getheader("Content-Type"))
            self.end_headers()
            first = True
            while chunk := resp.read1(65536):
                if first:
                    record(kind="first_bytes", seq=seq)
                    first = False
                self.wfile.write(chunk)
            record(kind="end", seq=seq)
            if resp.status != 200:
                Meter.closed = True
        except Exception as exc:
            Meter.closed = True
            record(kind="unknown", seq=seq, error=type(exc).__name__)
        finally:
            upstream.close()


def prepare(job):
    """Seed only the pinned helper from the authorized SCU installation before dispatch."""
    binary = Path("home/.cache/opencode/bin/rg")
    installed = BASE.parent / "scu-public-20261226" / binary
    target = job / binary
    expected = "ebeaf56f8a25e102e9419933423738b3a2a613a444fd749d695e15eba53f71f2"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        if hashlib.sha256(installed.read_bytes()).hexdigest() != expected:
            raise RuntimeError("rg-source")
        shutil.copy(installed, target)
    if hashlib.sha256(target.read_bytes()).hexdigest() != expected or not os.access(target, os.X_OK):
        raise RuntimeError("rg-check")


def run(port, live, job, prompt):
    work = BASE / "workspace"
    profile = job / "home"
    profile.mkdir(exist_ok=True)
    options = dict(baseURL=f"http://127.0.0.1:{port}/v1", apiKey=TOKEN, timeout=600000)
    config = dict(
        model="newapi/" + MODEL,
        small_model="newapi/" + MODEL,
        provider={
            "newapi": dict(
                npm=provider["npm"], name="newapi", options=options, models={MODEL: provider["models"][MODEL]}
            )
        },
        enabled_providers=["newapi"],
        share="disabled",
        snapshot=False,
        autoupdate=False,
        permission={
            "*": "deny",
            "skill": {"*": "deny", "unirank-research": "allow"},
            "research_search": "allow",
            "research_fetch": "allow",
            "research_download": "allow",
        },
        agent={"title": {"disable": True}, "summary": {"disable": True}},
        mcp={
            "research": {
                "type": "local",
                "command": [
                    "/usr/bin/python3",
                    "-I",
                    "-B",
                    str(Path(__file__).with_name("budget_reader.py")),
                    job.name,
                ],
                "enabled": True,
                "timeout": 115000,
            }
        },
    )
    env = dict(
        HOME=str(profile),
        PATH=f"{profile}/.cache/opencode/bin:/usr/local/bin:/usr/bin:/bin",
        LANG="C.UTF-8",
        OPENCODE_CONFIG_CONTENT=json.dumps(config),
        OPENCODE_DISABLE_AUTOUPDATE="true",
        OPENCODE_DISABLE_MODELS_FETCH="true",
        OPENCODE_DISABLE_DEFAULT_PLUGINS="true",
        OPENCODE_DISABLE_CLAUDE_CODE="true",
        OPENCODE_DISABLE_LSP_DOWNLOAD="true",
        OPENCODE_DISABLE_SHARE="true",
        STATUS_ENABLED="0",
    )
    if not live:
        for args in [["debug", "skill"], ["mcp", "list"]]:
            proc = subprocess.run([EXE, *args], cwd=work, env=env, timeout=150, capture_output=True)
            output = proc.stdout + proc.stderr
            expected = b"unirank-research" if args[0] == "debug" else b"connected"
            if proc.returncode or expected not in output or b"disconnected" in output:
                raise RuntimeError("preflight-" + args[0])
        return
    (RUN / "dispatched").touch(exist_ok=False)
    record(kind="launch", model=MODEL, prompt_sha256=digest(prompt))
    with (RUN / "events.jsonl").open("xb") as out, (RUN / "cli.log").open("xb") as err:
        cli = subprocess.Popen(
            [
                EXE,
                "run",
                "--pure",
                "--format",
                "json",
                "--model",
                "newapi/" + MODEL,
                "--title",
                job.name,
                "--",
                prompt,
            ],
            cwd=work,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
        )
        until = time.monotonic() + 900
        startup = time.monotonic() + 180
        while cli.poll() is None:
            if time.monotonic() > until or not Meter.seen and time.monotonic() > startup:
                Meter.closed = True
                record(kind="deadline", state="execution_unknown")
                break
            time.sleep(1)
        # Refuse subsequent requests at the deadline, without cancelling upstream work.
        record(kind="exit", code=cli.wait(timeout=610))


def launch(job, prompt, live):
    global provider, gateway, RUN
    RUN = job / "audit"
    RUN.mkdir(parents=True, exist_ok=True)
    Meter.closed = False
    Meter.seen = set()
    provider = json.loads((HOME / ".config/opencode/opencode.jsonc").read_bytes())["provider"]["newapi"]
    gateway = urlsplit(provider["options"]["baseURL"])
    if (
        gateway.hostname != "192.168.1.220"
        or gateway.scheme != "http"
        or gateway.path != "/v1"
        or provider["npm"] != "@ai-sdk/openai-compatible"
        or MODEL not in provider["models"]
    ):
        raise RuntimeError("provider mismatch")
    if not live:
        run(1, False, job, prompt)
    else:
        with HTTPServer(("127.0.0.1", 0), Meter) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            run(server.server_port, True, job, prompt)
            server.shutdown()
