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
import tempfile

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
        if payload["model"] != MODEL or key in self.seen or len(self.seen) >= 5:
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


def prepare(job, seed=True, *, ranking=False):
    """Seed only the pinned helper from the authorized SCU installation before dispatch."""
    binary = Path("home/.cache/opencode/bin/rg")
    installed = (BASE.parent.parent if ranking else BASE.parent) / "scu-public-20261226" / binary
    target = job / binary
    expected = "ebeaf56f8a25e102e9419933423738b3a2a613a444fd749d695e15eba53f71f2"
    if seed and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        if hashlib.sha256(installed.read_bytes()).hexdigest() != expected:
            raise RuntimeError("rg-source")
        shutil.copy(installed, target)
    if (
        not target.is_file()
        or target.is_symlink()
        or not os.access(target, os.X_OK)
        or hashlib.sha256(target.read_bytes()).hexdigest() != expected
    ):
        raise RuntimeError("rg-check")
    version = subprocess.check_output([target, "--version"], timeout=5).decode().splitlines()[0]
    if version.split()[:2] != ["ripgrep", "15.1.0"]:
        raise RuntimeError("rg-version")
    return dict(rg=version, sha256=expected)


def check_skill(work, output):
    path = work / ".agents/skills/unirank-research/SKILL.md"
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    fingerprint = hashlib.sha256(raw).hexdigest()
    if fingerprint != "b545ebf82ed252a4359647d3736913e8b3aa88ac633b6557c8c7d4147dc71187":
        raise RuntimeError("skill-source")
    body = raw.decode().split("\n---\n", 1)[1].strip()
    items = [x for x in json.loads(output) if x["name"] == "unirank-research"]
    if len(items) != 1 or Path(items[0]["location"]) != path or items[0]["content"].strip() != body:
        raise RuntimeError("skill-load")
    return fingerprint


def run(port, live, job, prompt, *, ranking=False):
    work = BASE / "workspace"
    profile = job / "home"
    profile.mkdir(exist_ok=True)
    options = dict(baseURL=f"http://127.0.0.1:{port}/v1", apiKey=TOKEN, timeout=1_150_000 if ranking else 600000)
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
    if ranking:
        # This profile can read only its local, sealed evidence packet.
        config["permission"].pop("research_search")
        config["permission"].pop("research_download")
        config["mcp"]["research"]["command"][3] = str(Path(__file__).with_name("ranking") / "reader.py")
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
    if live == "probe":
        proc = subprocess.run(
            [
                EXE,
                "run",
                "--pure",
                "--format",
                "json",
                "--model",
                "newapi/" + MODEL,
                "--title",
                "Offline dependency check",
                "--",
                "Load unirank-research",
            ],
            cwd=work,
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=180,
            capture_output=True,
            check=True,
        )
        events = [json.loads(line) for line in proc.stdout.splitlines()]
        tools = [r["part"] for r in events if r["type"] == "tool_use"]
        if len(tools) != 1 or tools[0]["tool"] != "skill" or tools[0]["state"]["status"] != "completed":
            raise RuntimeError("offline-skill")
        return tools[0]["state"]["output"]
    if not live:
        version = subprocess.check_output([EXE, "--version"], env=env, cwd=work, timeout=12).decode().strip()
        if version != "1.14.50":
            raise RuntimeError("opencode-version")
        for args in [["debug", "skill"], ["mcp", "list"]]:
            proc = subprocess.run([EXE, *args], cwd=work, env=env, timeout=150, capture_output=True)
            output = proc.stdout + proc.stderr
            expected = b"unirank-research" if args[0] == "debug" else b"connected"
            if proc.returncode or expected not in output or b"disconnected" in output:
                raise RuntimeError("preflight-" + args[0])
            if args[0] == "debug":
                skill = check_skill(work, proc.stdout)
        return dict(opencode=version, skill_sha256=skill, mcp=True)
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
        until = time.monotonic() + (1300 if ranking else 900)
        startup = time.monotonic() + 180
        while cli.poll() is None:
            if time.monotonic() > until or not Meter.seen and time.monotonic() > startup:
                Meter.closed = True
                record(kind="deadline", state="execution_unknown")
                break
            time.sleep(1)
        # Refuse subsequent requests at the deadline, without cancelling upstream work.
        record(kind="exit", code=cli.wait(timeout=610))


def launch(job, prompt, live, *, ranking=False):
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
        return run(1, False, job, prompt, ranking=ranking)
    else:
        with HTTPServer(("127.0.0.1", 0), Meter) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            run(server.server_port, True, job, prompt, ranking=ranking)
            server.shutdown()


class OfflineSkill(BaseHTTPRequestHandler):
    """Loopback only, with no upstream forwarding or secrets."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.steps += 1
        if self.server.steps > 2:
            return self.send_error(403)
        tool = dict(
            index=0,
            id="local",
            type="function",
            function=dict(name="skill", arguments=json.dumps({"name": "unirank-research"})),
        )
        first = self.server.steps == 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, reason in [
            (
                dict(role="assistant", tool_calls=[tool])
                if first
                else dict(role="assistant", content="done"),
                None,
            ),
            ({}, "tool_calls" if first else "stop"),
        ]:
            data = dict(
                id="probe",
                model=MODEL,
                object="chat.completion.chunk",
                created=1,
                choices=[dict(index=0, delta=delta, finish_reason=reason)],
            )
            self.wfile.write(("data: " + json.dumps(data) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


def diagnose():
    with tempfile.TemporaryDirectory(dir=BASE / "checks") as folder:
        job = Path(folder) / "Q1153539-2026"
        try:
            prepare(job, seed=False)
        except RuntimeError as exc:
            if str(exc) != "rg-check":
                raise
        else:
            raise RuntimeError("unexpected-helper")
        report = prepare(job)
        report.update(launch(job, "", False))
        with HTTPServer(("127.0.0.1", 0), OfflineSkill) as server:
            server.steps = 0
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                loaded = run(server.server_port, "probe", job, "")
            finally:
                server.shutdown()
            if server.steps != 2 or "# UniRank Research" not in loaded or "只作线索" not in loaded:
                raise RuntimeError("skill-output")
            return dict(
                report,
                blocked_without_rg=True,
                offline_skill_completed=True,
                loopback_steps=server.steps,
                gateway_calls=0,
                model_dispatch=(job / "audit/dispatched").exists(),
            )
