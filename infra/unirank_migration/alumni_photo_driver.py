"""Orchestration driver for the alumni photo ELT + incremental publish pipeline.

Runs directly on 229 (self-SSH to 229 / remote SSH to 227 via system `ssh`):
  - prepare: offline candidate pool (full/) -> 229 local prepared bundles + union ledger
  - publish: incremental waves from the ledger (`prepared` -> `published` / `blocked`)

CLI (from a checkout root or publisher package dir containing `infra/`):
  python3 -m infra.unirank_migration.alumni_photo_driver status
  python3 -m infra.unirank_migration.alumni_photo_driver once [--workers 12] [--batch-size 80] [--no-publish]
  python3 -m infra.unirank_migration.alumni_photo_driver loop [--interval 600]
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from infra.unirank_migration.alumni_photo_union import (
    PHOTO_OUT_DIR, LEDGER_PATH, PREPARE_STATUS_PATH, RUNNER_DIR,
    FULL_MANIFEST_PATH, UNION_ROSTER_PATH,
    REVIEW_POLICY, PHOTO_BATCH_SIZE,
    plan_incremental, ledger_state_counts, read_union_ledger,
    deploy_prepare_runner, publish_next_wave, SSH,
)

DRIVER_LOCK_PATH = PHOTO_OUT_DIR + "/driver.lock"


def compute_data_version(manifest_bytes):
    return hashlib.sha256(manifest_bytes).hexdigest()


def compute_plan_from_manifest(manifest_bytes, roster_doc, ledger):
    data_version = compute_data_version(manifest_bytes)
    seed_qids = sorted({r["qid"] for r in roster_doc["universities"]})
    return data_version, seed_qids, plan_incremental(seed_qids, ledger, data_version, review_policy=REVIEW_POLICY)


def driver_summary(manifest_bytes, roster_doc, ledger):
    data_version, seed_qids, plan = compute_plan_from_manifest(manifest_bytes, roster_doc, ledger)
    counts = ledger_state_counts(ledger)
    version_counts = ledger_state_counts(ledger, data_version)
    prepared_qs = sorted({
        v["schoolQid"] for v in ledger.values()
        if isinstance(v, dict) and v.get("state") == "prepared"
        and v.get("dataVersion") == data_version and v.get("schoolQid")
        and v.get("reviewPolicy") == REVIEW_POLICY
    })
    return {
        "dataVersion": data_version,
        "seedCount": len(seed_qids),
        "ledgerCounts": counts,
        "currentVersionCounts": version_counts,
        "preparedPending": len(prepared_qs),
        "planCount": len(plan),
        "planActions": {a: sum(1 for x in plan if x["action"] == a)
                        for a in sorted({x["action"] for x in plan})},
    }


@contextlib.contextmanager
def _driver_lock(path=DRIVER_LOCK_PATH):
    """Non-blocking exclusive lock when running locally on Linux (229); no-op on Windows."""
    if os.name != "posix":
        yield True
        return
    import fcntl
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a+b") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def _ssh_json(host, script, timeout=120):
    full = [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
            f"ider@192.168.1.{host}", "python3 -"]
    proc = subprocess.run(full, input=script.encode("utf-8"), capture_output=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError(f"{host} ssh failed: {proc.stderr.decode('utf-8', 'replace')[-600:]}")
    return json.loads(proc.stdout.decode("utf-8").strip().splitlines()[-1])


def collect_status():
    remote = (
        "import json, pathlib\n"
        f"m = pathlib.Path({FULL_MANIFEST_PATH!r}).read_bytes()\n"
        f"r = json.loads(pathlib.Path({UNION_ROSTER_PATH!r}).read_text(encoding='utf-8'))\n"
        f"lp = pathlib.Path({LEDGER_PATH!r})\n"
        "ledger = json.loads(lp.read_text(encoding='utf-8')) if lp.is_file() else {}\n"
        f"sp = pathlib.Path({PREPARE_STATUS_PATH!r})\n"
        "ps = json.loads(sp.read_text(encoding='utf-8')) if sp.is_file() else {}\n"
        "print(json.dumps({'manifest': m.decode('utf-8'), 'roster': r, 'ledger': ledger, 'prepareStatus': ps}))\n"
    )
    raw = _ssh_json("229", remote)
    summary = driver_summary(
        raw["manifest"].encode("utf-8"), raw["roster"], raw["ledger"],
    )
    summary["prepareStatus"] = raw["prepareStatus"]
    return summary


def run_prepare_sync(workers=12, timeout=21600):
    deploy_prepare_runner("229", workers=workers)
    full = [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
            "ider@192.168.1.229", f"/usr/bin/python3 -u {RUNNER_DIR}/run_prepare.py"]
    t0 = time.time()
    proc = subprocess.run(full, input=b"", capture_output=True, timeout=timeout)
    out = proc.stdout.decode("utf-8", "replace")
    err = proc.stderr.decode("utf-8", "replace")
    done_lines = [l for l in out.splitlines() if l.startswith("RUNNER_DONE ")]
    if proc.returncode or not done_lines:
        tail = (out + "\n" + err)[-1500:]
        raise RuntimeError(f"prepare runner failed rc={proc.returncode}: {tail}")
    final = json.loads(done_lines[-1][len("RUNNER_DONE "):])
    return {"returncode": proc.returncode, "wallSec": round(time.time() - t0, 1), "finalStatus": final}


def run_once(workers=12, batch_size=80, do_publish=True, max_waves=60):
    t0 = time.time()
    with _driver_lock() as acquired:
        if not acquired:
            return {"skipped": True, "reason": "driver lock already held"}
        before = collect_status()
        prep = None
        if before["planCount"] > 0:
            prep = run_prepare_sync(workers=workers)
        waves = []
        after_prep = collect_status()
        if do_publish and after_prep["preparedPending"] > 0:
            for _ in range(max_waves):
                wave = publish_next_wave(batch_size=batch_size,
                                         data_version=after_prep["dataVersion"])
                waves.append(wave)
                if wave.get("preparedRemaining", 0) == 0:
                    break
                if not wave.get("attempted") and not wave.get("published") and not wave.get("blocked"):
                    break
        after = collect_status()
        return {
            "ok": True, "skipped": False, "before": before, "prepare": prep,
            "waves": waves, "after": after, "durationSec": round(time.time() - t0, 1),
        }


def run_progressive(school_batch=50, workers=8, priority_qids=("Q16952",), max_waves=40,
                    timeout=10800, review_policy=REVIEW_POLICY):
    """Progressively re-prepare and publish under reviewPolicy in school batches.

    Wave 0 puts priority_qids (e.g. reported Q16952) first in a batch of `school_batch`
    schools, then advances batch by batch in order. Resumable from union-ledger:
    schools already published under review_policy are skipped by plan_incremental.
    """
    t_start = time.time()
    only_path = Path(RUNNER_DIR) / "only-qids.json"
    deploy_prepare_runner("229", workers=workers, pool_size=PHOTO_BATCH_SIZE)
    run_cmd = [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
               "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
               "ider@192.168.1.229", f"/usr/bin/python3 -u {RUNNER_DIR}/run_prepare.py"]
    write_code = (
        "import json,sys,pathlib; p=pathlib.Path(" + repr(str(only_path)) + "); "
        "qs=json.loads(sys.stdin.read()); "
        "t=p.with_suffix('.json.tmp'); t.write_text(json.dumps(qs), encoding='utf-8'); t.replace(p); print(len(qs))"
    )
    clear_code = (
        "import pathlib; pathlib.Path(" + repr(str(only_path)) + ").unlink(missing_ok=True); print('ok')"
    )
    def _cat_json(remote_path):
        script = f"import pathlib\np = pathlib.Path({remote_path!r})\nprint(p.read_text(encoding='utf-8'))"
        full = [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
                "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
                "ider@192.168.1.229", "python3 -"]
        pr = subprocess.run(full, input=script.encode("utf-8"), capture_output=True, timeout=120, check=True)
        return pr.stdout

    no_retry = set()
    waves = []
    try:
        for wave_idx in range(max_waves):
            manifest_bytes = _cat_json(FULL_MANIFEST_PATH)
            data_version = compute_data_version(manifest_bytes)
            roster_doc = json.loads(_cat_json(UNION_ROSTER_PATH).decode("utf-8"))
            ledger = read_union_ledger("229")
            seed_qids = sorted({r["qid"] for r in roster_doc["universities"]})
            plan = plan_incremental(seed_qids, ledger, data_version, review_policy=review_policy)
            pending_qs = [p["schoolQid"] for p in plan if p["schoolQid"] not in no_retry]
            if not pending_qs:
                break
            prio = [q for q in priority_qids if q in pending_qs]
            ordered = prio + [q for q in pending_qs if q not in prio]
            chunk = ordered[:school_batch]
            subprocess.run(
                [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
                 "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
                 "ider@192.168.1.229", "python3 -c " + json.dumps(write_code)],
                input=json.dumps(chunk).encode("utf-8"), capture_output=True, check=True, timeout=120)

            tw = time.time()
            proc = subprocess.run(run_cmd, input=b"", capture_output=True, timeout=timeout)
            prep_tail = proc.stdout.decode("utf-8", "replace")[-2000:]
            if proc.returncode != 0:
                waves.append({"wave": wave_idx, "chunk": len(chunk), "prepareRc": proc.returncode,
                              "tail": prep_tail[-800:]})
                no_retry.update(chunk)
                continue
            wave_pub = publish_next_wave(batch_size=school_batch, data_version=data_version,
                                         only_qids=chunk, review_policy=review_policy)
            after_ledger = read_union_ledger("229")
            for q in chunk:
                ent = after_ledger.get(f"{q}:{data_version}") or {}
                if ent.get("reviewPolicy") != review_policy or ent.get("state") in ("failed", "blocked", "no_people"):
                    no_retry.add(q)
            waves.append({"wave": wave_idx, "schoolsInBatch": len(chunk), "firstQid": chunk[0],
                          "q16952InBatch": "Q16952" in chunk, "prepareWallSec": round(time.time() - tw, 1),
                          "publish": wave_pub})
            print("PROGRESSIVE_WAVE " + json.dumps({
                "wave": wave_idx, "schools": len(chunk), "published": wave_pub.get("published"),
                "blocked": wave_pub.get("blocked"), "preparedRemaining": wave_pub.get("preparedRemaining"),
                "siteVersion": wave_pub.get("siteVersion"), "q16952InBatch": "Q16952" in chunk,
                "elapsedSec": round(time.time() - t_start, 1),
            }, ensure_ascii=False), flush=True)
    finally:
        subprocess.run(
            [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
             "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
             "ider@192.168.1.229", "python3 -c " + json.dumps(clear_code)],
            capture_output=True, timeout=120)
    after = collect_status()
    return {"ok": True, "waves": waves, "after": after, "durationSec": round(time.time() - t_start, 1)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Alumni photo ELT publish orchestrator (229)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    once_p = sub.add_parser("once")
    once_p.add_argument("--workers", type=int, default=8)
    once_p.add_argument("--batch-size", type=int, default=50)
    once_p.add_argument("--no-publish", action="store_true")
    loop_p = sub.add_parser("loop")
    loop_p.add_argument("--workers", type=int, default=8)
    loop_p.add_argument("--batch-size", type=int, default=50)
    loop_p.add_argument("--interval", type=int, default=600)
    prog_p = sub.add_parser("progressive")
    prog_p.add_argument("--school-batch", type=int, default=50)
    prog_p.add_argument("--workers", type=int, default=8)
    prog_p.add_argument("--max-waves", type=int, default=40)
    args = parser.parse_args(argv)

    if args.cmd == "status":
        print(json.dumps(collect_status(), ensure_ascii=False))
    elif args.cmd == "once":
        print(json.dumps(run_once(workers=args.workers, batch_size=args.batch_size,
                                  do_publish=not args.no_publish), ensure_ascii=False))
    elif args.cmd == "progressive":
        print(json.dumps(run_progressive(school_batch=args.school_batch, workers=args.workers,
                                        max_waves=args.max_waves), ensure_ascii=False))
    elif args.cmd == "loop":
        while True:
            try:
                res = run_once(workers=args.workers, batch_size=args.batch_size)
                print(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                  "run": res.get("after", res)}, ensure_ascii=False), flush=True)
            except Exception as exc:
                print(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                  "error": f"{type(exc).__name__}: {exc}"[:800]}, ensure_ascii=False), flush=True)
            time.sleep(max(30, int(args.interval)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
