#!/usr/bin/env python3
import os, json, time, subprocess

BASE = os.environ.get("GAOKAO_BASE", "/data/unirank/state/gaokao-cn")
APP = BASE + "/app"
PROCESSED = BASE + "/processed"
ST = BASE + "/raw/run-20261219/transfer-status"
YEARS = [2025, 2026, 2024, 2023, 2022, 2021, 2020]
status_file = PROCESSED + "/orchestrator-status.json"

def write_status(state):
    tmp = status_file + ".tmp"
    json.dump(state, open(tmp, "w"), ensure_ascii=False, indent=2)
    os.replace(tmp, status_file)

state = {"started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "years": {}}
write_status(state)

for y in YEARS:
    marker = f"{ST}/year-{y}.complete"
    while not os.path.exists(marker):
        state["years"][str(y)] = {"stage": "waiting_for_sha256_verified_transfer", "checked_at": time.time()}
        write_status(state)
        time.sleep(20)
    state["years"][str(y)] = {"stage": "building_annual", "started_at": time.time()}
    write_status(state)
    cmd = ["node", APP + "/backend/pipelines/admissions/gaokao/build-annual.mjs",
           "--root", BASE + "/raw/run-20261219", "--processed-root", PROCESSED, "--years", str(y)]
    if y in (2025, 2026):
        cmd += ["--compare-ref", BASE + "/reference/site-e10cee0a/public/data"]
    r = subprocess.run(cmd, cwd=APP, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        state["years"][str(y)] = {"stage": "build_failed", "stderr": r.stderr[-2000:], "stdout": r.stdout[-1000:]}
        write_status(state)
        continue
    state["years"][str(y)] = {"stage": "loading_pg", "build_tail": r.stdout.splitlines()[-3:], "updated_at": time.time()}
    write_status(state)
    rp = subprocess.run(["python3", BASE + "/app/scripts/pg_load_annual.py", str(y)], cwd=APP, capture_output=True, text=True, timeout=1800)
    state["years"][str(y)] = {
        "stage": "complete" if rp.returncode == 0 else "pg_failed",
        "pg_stdout": rp.stdout.strip()[-600:], "pg_stderr": rp.stderr.strip()[-1000:] if rp.returncode else "",
        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    write_status(state)

