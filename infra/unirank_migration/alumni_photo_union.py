"""Alumni photo workflow expansion to the ranked-university union with incremental runs.

Seed = official ranked university union (1000 QIDs, verified equal to site ranking.json).
Incremental contract:
  - Key = (schoolQid, dataVersion), stored as "<QID>:<sha256>" in a persistent ledger on 229.
  - A school is processed at most once per (dataVersion, reviewPolicy). Subsequent runs process only:
      * new_school: schools newly added to the union seed (never completed before)
      * data_update: schools whose input dataVersion or reviewPolicy changed
      * retry: transient failures from earlier runs under the same reviewPolicy
  - Terminal states per (school, dataVersion, reviewPolicy): prepared / published / no_people / blocked.
  - Selection policy: agent portrait verification on final crop + person screen excluding
    negative/controversial people and Chinese politicians / China-politics figures; candidates
    ordered by Wikipedia in-degree (enDegree) descending in photo batches of 50 per school,
    advancing to the next batch sequentially until target people are filled or pool exhausted.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from infra.unirank_migration.alumni_photo_media import (
    REMOTE_PREPARE, OPENCC_NODE_SCRIPT, DEFAULT_OPENCC_DIR, pure_source,
    school_once_key, canonical_bytes, clean_credit_text,
)
from infra.unirank_migration.alumni_photo_publish import (
    upload_sprite_227, upload_sprites_batch_227, row_from_prepared, publish_photo_batch, SSH,
)

UNION_ROSTER_PATH = "/home/ider/workspace/unirank-alumni/253/data/ranked_university_union.json"
FULL_SOURCE_ROOT = "/home/ider/workspace/unirank-alumni/253/data/full"
FULL_MANIFEST_PATH = FULL_SOURCE_ROOT + "/manifest.json"
PHOTO_OUT_DIR = "/data/unirank/alumni-photo"
LEDGER_PATH = PHOTO_OUT_DIR + "/union-ledger.json"
LEDGER_LOCK_PATH = PHOTO_OUT_DIR + "/union-ledger.lock"
RUNNER_DIR = PHOTO_OUT_DIR + "/union-runner"
PREPARE_STATUS_PATH = PHOTO_OUT_DIR + "/union-prepare-status.json"
VENV_PYTHON = "/data/unirank/venvs/alumni-photo/bin/python"
STABLE_NODE_BIN = "/home/ider/.local/share/fnm/node-versions/v25.5.0/installation/bin/node"

TERMINAL_STATES = ("prepared", "published", "no_people", "blocked")
REVIEW_POLICY = "agent-portrait-zhpolitics-v1"
PHOTO_BATCH_SIZE = 50


# ---------------------------------------------------------------------------
# Pure functions (unit tested locally; plan_incremental injected into 229 runner)
# ---------------------------------------------------------------------------

def plan_incremental(school_qids, ledger, data_version, review_policy=None):
    ledger = ledger or {}
    out = []
    for q in sorted(set(school_qids)):
        key = q + ":" + data_version
        entry = ledger.get(key)
        policy_match = (entry.get("reviewPolicy") == review_policy
                        if review_policy is not None and isinstance(entry, dict)
                        else True)
        if isinstance(entry, dict) and entry.get("state") in TERMINAL_STATES and policy_match:
            continue
        if (isinstance(entry, dict) and entry.get("state") == "failed"
                and (review_policy is None or entry.get("reviewPolicy") == review_policy)):
            out.append({"schoolQid": q, "action": "retry"})
            continue
        prefix = q + ":"
        had_prior = any(k != key and k.startswith(prefix)
                        and isinstance(v, dict) and v.get("state") in TERMINAL_STATES
                        for k, v in ledger.items())
        if isinstance(entry, dict) and entry.get("state") in TERMINAL_STATES:
            had_prior = True
        out.append({"schoolQid": q, "action": "data_update" if had_prior else "new_school"})
    return out


def merge_ledger_entry(ledger, school_qid, data_version, state, updated_at, extra=None):
    out = dict(ledger or {})
    key = school_qid + ":" + data_version
    prev = out.get(key) if isinstance(out.get(key), dict) else {}
    extra = dict(extra or {})
    prev_pol = prev.get("reviewPolicy")
    new_pol = extra.get("reviewPolicy", prev_pol)
    # Protect published only within the same reviewPolicy; a new policy re-run may replace it
    if prev.get("state") == "published" and prev_pol == new_pol and state in ("prepared", "failed"):
        state = "published"
    merged_extra = {k: v for k, v in prev.items()
                    if k not in ("state", "updatedAt", "schoolQid", "dataVersion")}
    merged_extra.update(extra)
    merged_extra.update(schoolQid=school_qid, dataVersion=data_version,
                        state=state, updatedAt=updated_at)
    out[key] = merged_extra
    return out


def sanitize_row_text(row):
    """Normalize all publish text fields to frozen alumni.text() rules (pure)."""
    r = json.loads(canonical_bytes(row).decode("utf-8"))
    for person in r["agent"]["people"]:
        names = person["names"]
        fallback_name = names.get("en") or person["id"]
        person["names"] = {k: clean_credit_text(v, fallback_name, limit=512) for k, v in names.items()}
        person["descriptions"] = {k: clean_credit_text(v, "Alumni of the university", limit=1024)
                                  for k, v in person["descriptions"].items()}
    for c in r["media"]["credits"]:
        c["title"] = clean_credit_text(c["title"], "Wikimedia Commons image", limit=1024)
        c["author"] = clean_credit_text(c["author"], "Wikimedia Commons contributor", limit=1024)
        c["license"] = clean_credit_text(c["license"], "See license", limit=300)
        c["sourceUrl"] = clean_credit_text(c["sourceUrl"], c["sourceUrl"], limit=1024)
        c["licenseUrl"] = clean_credit_text(c["licenseUrl"], c["licenseUrl"], limit=1024)
    return r


def ledger_state_counts(ledger, data_version=None):
    counts = {}
    for v in (ledger or {}).values():
        if not isinstance(v, dict):
            continue
        if data_version is not None and v.get("dataVersion") != data_version:
            continue
        s = v.get("state", "unknown")
        counts[s] = counts.get(s, 0) + 1
    return counts


# ---------------------------------------------------------------------------
# 229 remote scripts & runner construction
# ---------------------------------------------------------------------------

def build_prepare_one_script():
    body = (REMOTE_PREPARE.replace("__PURE_SOURCE__", pure_source())
            .replace("__OPENCC_SCRIPT__", repr(OPENCC_NODE_SCRIPT))
            .replace("DEFAULT_OPENCC_DIR_REMOTE", repr(DEFAULT_OPENCC_DIR)))
    return body.replace('PARAMS = json.loads(sys.argv[1])',
                        'PARAMS = json.loads(os.environ["ALUMNI_PREPARE_PARAMS"])')


PURE_FOR_RUNNER = (
    school_once_key.__globals__["is_qid"],
    school_once_key.__globals__["is_sha256"],
    school_once_key,
    plan_incremental,
    merge_ledger_entry,
    ledger_state_counts,
)


def build_prepare_runner_script(workers=8, pool_size=PHOTO_BATCH_SIZE, opencc_dir=DEFAULT_OPENCC_DIR,
                                node_bin=STABLE_NODE_BIN, attempts=3, review_policy=REVIEW_POLICY):
    import inspect
    pure_block = "\n\n\n".join(inspect.getsource(fn) for fn in PURE_FOR_RUNNER)
    template = r'''import concurrent.futures, fcntl, hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

TERMINAL_STATES = ("prepared", "published", "no_people", "blocked")
REVIEW_POLICY = __REVIEW_POLICY_REPR__
__PURE_BLOCK__

UNION_ROSTER = Path("''' + UNION_ROSTER_PATH + r'''")
FULL_ROOT = Path("''' + FULL_SOURCE_ROOT + r'''")
MANIFEST = Path("''' + FULL_MANIFEST_PATH + r'''")
OUT_DIR = Path("''' + PHOTO_OUT_DIR + r'''")
LEDGER_PATH = Path("''' + LEDGER_PATH + r'''")
LOCK_PATH = Path("''' + LEDGER_LOCK_PATH + r'''")
STATUS_PATH = Path("''' + PREPARE_STATUS_PATH + r'''")
RUNNER_DIR = Path("''' + RUNNER_DIR + r'''")
VENV_PYTHON = "''' + VENV_PYTHON + r'''"
WORKERS = ''' + str(int(workers)) + r'''
POOL_SIZE = ''' + str(int(pool_size)) + r'''
ONLY_QIDS_PATH = RUNNER_DIR / "only-qids.json"
OPENCC_DIR = ''' + repr(opencc_dir) + r'''
NODE_BIN = ''' + repr(node_bin) + r'''
ATTEMPTS = ''' + str(int(attempts)) + r'''
os.umask(0o077)
for d in (OUT_DIR / "prepared", OUT_DIR / "crops", OUT_DIR / "previews", RUNNER_DIR):
    d.mkdir(mode=0o700, parents=True, exist_ok=True)

manifest_bytes = MANIFEST.read_bytes()
manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
manifest = json.loads(manifest_bytes.decode("utf-8"))
wikidata_version = str((manifest.get("inputs") or {}).get("wikidata") or "")
data_version = manifest_sha256

roster = json.loads(UNION_ROSTER.read_text(encoding="utf-8"))["universities"]
seed_qids = sorted({r["qid"] for r in roster})
assert len(seed_qids) == 1000


def read_ledger():
    if LEDGER_PATH.is_file():
        return json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    return {}


def update_ledger_mutate(mutator):
    with LOCK_PATH.open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cur = read_ledger()
        new = mutator(cur)
        tmp = LEDGER_PATH.with_suffix(".json.tmp-" + str(os.getpid()))
        with tmp.open("w", encoding="utf-8") as f:
            f.write(json.dumps(new, ensure_ascii=False))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, LEDGER_PATH)
        fcntl.flock(lock, fcntl.LOCK_UN)
        return new


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def write_status(state, **extra):
    ledger = read_ledger()
    status = dict(state=state, dataVersion=data_version, manifestSha256=manifest_sha256,
                  wikidata=wikidata_version, seedCount=len(seed_qids),
                  counts=ledger_state_counts(ledger, data_version),
                  allVersionCounts=ledger_state_counts(ledger), updatedAt=iso_now(), **extra)
    tmp = STATUS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATUS_PATH)
    return status


node_bin = NODE_BIN if Path(NODE_BIN).is_file() else shutil.which("node") or "node"


def adopt_existing_prepared(q):
    stem = f"{q}@{data_version}"
    jf = OUT_DIR / "prepared" / (stem + ".json")
    wf = OUT_DIR / "prepared" / (stem + ".webp")
    if not (jf.is_file() and wf.is_file()):
        return None
    try:
        data = json.loads(jf.read_text(encoding="utf-8"))
        if data.get("dataVersion") != data_version or data.get("schoolQid") != q or not data.get("agentPeople"):
            return None
        if data.get("reviewPolicy") != REVIEW_POLICY:
            return None
        return dict(peopleCount=len(data["agentPeople"]),
                    spriteSha256=data["media"]["sprite"]["sha256"])
    except Exception:
        return None


ledger0 = read_ledger()
adopted = 0
def _adopt_mut(cur):
    global adopted
    m = cur
    for q in seed_qids:
        k = q + ":" + data_version
        if k in m and isinstance(m[k], dict) and m[k].get("state") in TERMINAL_STATES:
            continue
        got = adopt_existing_prepared(q)
        if got:
            m = merge_ledger_entry(m, q, data_version, "prepared", iso_now(),
                                   dict(source="offline-full-candidates", wikidata=wikidata_version, **got))
            adopted += 1
    return m
if adopted is not None:
    update_ledger_mutate(_adopt_mut)

ledger0 = read_ledger()
plan = plan_incremental(seed_qids, ledger0, data_version, review_policy=REVIEW_POLICY)
pending_qids = [p["schoolQid"] for p in plan]
if ONLY_QIDS_PATH.is_file():
    try:
        only_set = {str(x) for x in json.loads(ONLY_QIDS_PATH.read_text(encoding="utf-8"))}
        pending_qids = [q for q in pending_qids if q in only_set]
    except Exception as exc:
        raise SystemExit("invalid only-qids.json: " + str(exc)[:200])
actions = {}
for p in plan:
    actions[p["schoolQid"]] = p["action"]
write_status("running", plannedThisRun=len(pending_qids), adopted=adopted,
             completedThisRun=0, actions=actions)
print(f"START dataVersion={data_version} wikidata={wikidata_version} planned={len(pending_qids)} workers={WORKERS} adopted={adopted}", flush=True)

base_params = dict(
    source_root=str(FULL_ROOT), data_version=data_version, limit=16,
    pool_size=POOL_SIZE, photo_batch_size=POOL_SIZE, review_policy=REVIEW_POLICY,
    out_dir=str(OUT_DIR), opencc_dir=OPENCC_DIR,
    manifest_path=str(MANIFEST), manifest_sha256=manifest_sha256,
    require_sources_attendance=False, node_bin=NODE_BIN,
)
script_path = RUNNER_DIR / "prepare_one.py"
prepare_env_script = ''' + repr(build_prepare_one_script()) + r'''
if not script_path.is_file() or script_path.read_text(encoding="utf-8") != prepare_env_script:
    tmp_s = script_path.with_suffix(".py.tmp")
    tmp_s.write_text(prepare_env_script, encoding="utf-8")
    os.replace(tmp_s, script_path)


def process_one(q):
    t0 = time.time()
    params = dict(base_params, school_qid=q)
    env = dict(os.environ)
    env["ALUMNI_PREPARE_PARAMS"] = json.dumps(params, ensure_ascii=False)
    cand_file = FULL_ROOT / "schools" / (q + ".jsonl")
    cand_sha = hashlib.sha256(cand_file.read_bytes()).hexdigest() if cand_file.is_file() else None
    last_err = ""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            proc = subprocess.run([VENV_PYTHON, "-I", "-B", str(script_path)],
                                  env=env, capture_output=True, timeout=2400)
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"[:600]
            time.sleep(4)
            continue
        if proc.returncode == 0:
            out_lines = [l for l in proc.stdout.decode("utf-8", "replace").splitlines() if l.strip().startswith("{")]
            try:
                summary = json.loads(out_lines[-1])
                ppl = summary.get("people") or []
            except Exception as exc:
                last_err = f"parse summary failed: {exc}"[:600]
                ppl = []
            if ppl:
                return ("prepared", dict(peopleCount=len(ppl), candidateSha256=cand_sha,
                                        spriteSha256=summary["sprite"]["sha256"],
                                        reviewPolicy=REVIEW_POLICY,
                                        batchStats=summary.get("batchStats"),
                                        elapsedSec=round(time.time() - t0, 1)), time.time() - t0)
            last_err = "empty summary people"
        stderr_txt = proc.stderr.decode("utf-8", "replace")
        if "no eligible face-cropped people found" in stderr_txt:
            return ("no_people", dict(reason="no_eligible_face_cropped_people",
                                     candidateSha256=cand_sha, reviewPolicy=REVIEW_POLICY,
                                     elapsedSec=round(time.time() - t0, 1)), time.time() - t0)
        last_err = stderr_txt.strip().splitlines()[-1] if stderr_txt.strip() else f"rc={proc.returncode}"
        last_err = last_err[-600:]
        time.sleep(4)
    return ("failed", dict(error=last_err, candidateSha256=cand_sha, reviewPolicy=REVIEW_POLICY,
                          elapsedSec=round(time.time() - t0, 1)), time.time() - t0)


# Main worker pool runs after all helpers are defined above.
done_n = ok_n = np_n = fail_n = 0
t_start = time.time()
if pending_qids:
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(process_one, q): q for q in pending_qids}
        for fut in concurrent.futures.as_completed(futures):
            q = futures[fut]
            try:
                state, extra, dt = fut.result()
            except Exception as exc:
                state, extra, dt = "failed", dict(error=f"worker exc {type(exc).__name__}: {exc}"[:600]), 0.0
            extra.update(source="offline-full-candidates", wikidata=wikidata_version, action=actions.get(q))
            def _m(cur, q=q, state=state, extra=extra):
                return merge_ledger_entry(cur, q, data_version, state, iso_now(), extra)
            update_ledger_mutate(_m)
            done_n += 1
            if state == "prepared":
                ok_n += 1
            elif state == "no_people":
                np_n += 1
            else:
                fail_n += 1
            write_status("running", plannedThisRun=len(pending_qids), completedThisRun=done_n,
                         okThisRun=ok_n, noPeopleThisRun=np_n, failedThisRun=fail_n)
            print(f"[{done_n}/{len(pending_qids)}] {q} {state} n={extra.get('peopleCount', 0)} "
                  f"dt={dt:.1f}s elapsed={int(time.time()-t_start)}s ok={ok_n} noPeople={np_n} fail={fail_n} "
                  f"action={actions.get(q)}", flush=True)

final_status = write_status("done", plannedThisRun=len(pending_qids), completedThisRun=done_n,
                            okThisRun=ok_n, noPeopleThisRun=np_n, failedThisRun=fail_n,
                            durationSec=round(time.time() - t_start, 1))
print("RUNNER_DONE " + json.dumps(final_status, ensure_ascii=False), flush=True)
'''
    return template.replace("__PURE_BLOCK__", pure_block).replace("__REVIEW_POLICY_REPR__", repr(review_policy))


def deploy_prepare_runner(host="229", workers=8, pool_size=PHOTO_BATCH_SIZE):
    script = build_prepare_runner_script(workers=workers, pool_size=pool_size)
    remote = (
        "import os, pathlib, base64\n"
        f"d = pathlib.Path({RUNNER_DIR!r})\n"
        "d.mkdir(mode=0o700, parents=True, exist_ok=True)\n"
        f"p = d / 'run_prepare.py'\n"
        f"raw = base64.b64decode({__import__('base64').b64encode(script.encode('utf-8')).decode()!r})\n"
        "tmp = d / 'run_prepare.py.tmp'\n"
        "tmp.write_bytes(raw)\n"
        "os.replace(tmp, p)\n"
        "print(str(p), p.stat().st_size)\n"
    )
    out = _ssh_python(host, remote)
    return out.strip()


def start_prepare_runner(host="229", workers=12):
    # Kill only a stale run_prepare.py from this runner (none expected), then nohup-detach.
    remote = (
        "import os, pathlib, subprocess, time\n"
        f"rdir = pathlib.Path({RUNNER_DIR!r})\n"
        f"log_path = rdir / 'prepare.log'\n"
        f"status_path = pathlib.Path({PREPARE_STATUS_PATH!r})\n"
        "running = []\n"
        "for p in pathlib.Path('/proc').iterdir():\n"
        "    if not p.name.isdigit(): continue\n"
        "    try:\n"
        "        cmd = (p / 'cmdline').read_bytes().replace(b'\\x00', b' ').decode()\n"
        "        if 'run_prepare.py' in cmd and 'python' in cmd and '/proc/' not in cmd:\n"
        "            running.append((p.name, cmd[:120]))\n"
        "    except Exception: pass\n"
        "if running:\n"
        "    print('ALREADY_RUNNING', running)\n"
        "else:\n"
        "    env = dict(os.environ, PYTHONUNBUFFERED='1', PATH='/home/ider/.local/share/fnm/node-versions/v25.5.0/installation/bin:' + os.environ.get('PATH', '/usr/bin:/bin'))\n"
        "    with log_path.open('ab', buffering=0) as lf:\n"
        "        proc = subprocess.Popen(['/usr/bin/python3', '-u', str(rdir / 'run_prepare.py')], stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, start_new_session=True, env=env)\n"
        "    print('STARTED pid=', proc.pid)\n"
        "print('log', str(log_path))\n"
    )
    return _ssh_python(host, remote)


def runner_progress(host="229", tail_lines=6):
    remote = (
        "import json, pathlib\n"
        f"sp = pathlib.Path({PREPARE_STATUS_PATH!r})\n"
        f"lp = pathlib.Path({RUNNER_DIR + '/prepare.log'!r})\n"
        "status = json.loads(sp.read_text()) if sp.is_file() else {}\n"
        "lines = lp.read_text(encoding='utf-8', errors='replace').splitlines()[-" + str(int(tail_lines)) + ":] if lp.is_file() else []\n"
        "print(json.dumps(dict(status=status, tail=lines), ensure_ascii=False))\n"
    )
    return json.loads(_ssh_python(host, remote).strip().splitlines()[-1])


# ---------------------------------------------------------------------------
# Publisher orchestration (runs on 229, or from an operator host via SSH)
# ---------------------------------------------------------------------------

def _ssh_python(host, script, timeout=180):
    full = [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
            f"ider@192.168.1.{host}", "python3 -"]
    proc = subprocess.run(full, input=script.encode("utf-8"), capture_output=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError(f"{host} ssh python failed rc={proc.returncode}: {proc.stderr.decode('utf-8', 'replace')[-1200:]}")
    return proc.stdout.decode("utf-8", "replace")


def read_union_ledger(host="229"):
    out = _ssh_python(host, (
        "import json, pathlib\n"
        f"p = pathlib.Path({LEDGER_PATH!r})\n"
        "print(json.dumps(json.loads(p.read_text(encoding='utf-8')) if p.is_file() else {}))\n"
    ))
    return json.loads(out.strip().splitlines()[-1])


def update_union_ledger(updates, host="229"):
    """updates: {school_qid: (data_version, state, extra_dict)}"""
    import base64
    import inspect
    payload = {q: [dv, st, ex] for q, (dv, st, ex) in updates.items()}
    enc = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode()
    merge_src = inspect.getsource(merge_ledger_entry)
    remote = (
        "import base64, fcntl, json, os, pathlib, time\n"
        + merge_src + "\n"
        "updates = json.loads(base64.b64decode(" + repr(enc) + ").decode('utf-8'))\n"
        f"lp = pathlib.Path({LEDGER_PATH!r})\n"
        f"lockp = pathlib.Path({LEDGER_LOCK_PATH!r})\n"
        "with lockp.open('a+b') as lock:\n"
        "    fcntl.flock(lock, fcntl.LOCK_EX)\n"
        "    cur = json.loads(lp.read_text(encoding='utf-8')) if lp.is_file() else {}\n"
        "    now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())\n"
        "    for q, (dv, st, ex) in updates.items():\n"
        "        cur = merge_ledger_entry(cur, q, dv, st, now, ex)\n"
        "    tmp = lp.with_suffix('.json.pubtmp')\n"
        "    tmp.write_text(json.dumps(cur, ensure_ascii=False), encoding='utf-8')\n"
        "    os.replace(tmp, lp)\n"
        "print('ok', len(updates))\n"
    )
    return _ssh_python(host, remote)


def fetch_prepared_bundle(schools, data_version, host="229"):
    bundle = {}
    for i in range(0, len(schools), 20):
        chunk = schools[i:i + 20]
        remote = (
            "import base64, json, pathlib\n"
            f"out_dir = pathlib.Path({PHOTO_OUT_DIR!r})\n"
            f"dv = {data_version!r}\n"
            "out = {}\n"
            f"for q in {chunk!r}:\n"
            "    jf = out_dir / 'prepared' / f'{q}@{dv}.json'\n"
            "    wf = out_dir / 'prepared' / f'{q}@{dv}.webp'\n"
            "    if jf.is_file() and wf.is_file():\n"
            "        out[q] = dict(prepared=json.loads(jf.read_text(encoding='utf-8')), webpHex=wf.read_bytes().hex())\n"
            "print(json.dumps(out))\n"
        )
        got = json.loads(_ssh_python(host, remote, timeout=240).strip().splitlines()[-1])
        bundle.update(got)
    return bundle


def _filter_publishable(rows, data_version):
    try:
        publish_photo_batch(rows, data_version, apply=False)
        return list(rows), {}
    except Exception as exc:
        if len(rows) == 1:
            q = rows[0]["agent"]["schoolQid"]
            return [], {q: str(exc)[-800:]}
        mid = len(rows) // 2
        left_ok, left_bad = _filter_publishable(rows[:mid], data_version)
        right_ok, right_bad = _filter_publishable(rows[mid:], data_version)
        bad = dict(left_bad)
        bad.update(right_bad)
        return left_ok + right_ok, bad


def publish_next_wave(batch_size=50, data_version=None, upload_workers=3, upload_chunk=25,
                      only_qids=None, review_policy=REVIEW_POLICY):
    ledger = read_union_ledger()
    if data_version is None:
        dv_counts = {}
        for v in ledger.values():
            if isinstance(v, dict) and v.get("state") == "prepared":
                dv = v["dataVersion"]
                dv_counts[dv] = dv_counts.get(dv, 0) + 1
        if not dv_counts:
            return {"published": 0, "preparedRemaining": 0, "message": "no prepared rows waiting"}
        data_version = max(dv_counts.items(), key=lambda kv: kv[1])[0]
    only_set = set(only_qids) if only_qids is not None else None
    prepared_qs = sorted({
        v["schoolQid"] for v in ledger.values()
        if isinstance(v, dict) and v.get("state") == "prepared"
        and v.get("dataVersion") == data_version and v.get("schoolQid")
        and (review_policy is None or v.get("reviewPolicy") == review_policy)
        and (only_set is None or v["schoolQid"] in only_set)
    })[:batch_size]
    if not prepared_qs:
        return {"published": 0, "attempted": 0, "preparedRemaining": 0, "dataVersion": data_version}

    bundle = fetch_prepared_bundle(prepared_qs, data_version)
    valid_qs = [q for q in prepared_qs if q in bundle]
    readbacks = {}
    upload_errors = {}
    for i in range(0, len(valid_qs), upload_chunk):
        chunk_qs = valid_qs[i:i + upload_chunk]
        items = {q: (bundle[q]["prepared"]["sprite"], bytes.fromhex(bundle[q]["webpHex"])) for q in chunk_qs}
        last_err = None
        for attempt in range(1, 4):
            try:
                got = upload_sprites_batch_227(items, timeout=600)
                for q, rb in got.items():
                    if rb != items[q][0]:
                        raise RuntimeError(f"sprite readback mismatch for {q}")
                    readbacks[q] = rb
                last_err = None
                break
            except Exception as exc:
                last_err = str(exc)[-600:]
                time.sleep(4 * attempt)
        if last_err:
            for q in chunk_qs:
                if q not in readbacks:
                    upload_errors[q] = last_err

    rows = []
    for q in sorted(readbacks):
        p = bundle[q]["prepared"]
        row = sanitize_row_text(row_from_prepared(p, readbacks[q]))
        rows.append(row)

    clean, blocked = _filter_publishable(rows, data_version) if rows else ([], {})
    res = None
    if clean:
        res = publish_photo_batch(clean, data_version, apply=True)

    ledger_updates = {}
    if clean and res:
        for r in clean:
            q = r["agent"]["schoolQid"]
            ledger_updates[q] = (data_version, "published",
                                 dict(siteVersion=res["version"], commit=res.get("commit"),
                                      reviewPolicy=review_policy,
                                      alreadyLive=bool(res.get("noChange"))))
    for q, err in blocked.items():
        ledger_updates[q] = (data_version, "blocked", dict(reason=err[-700:], reviewPolicy=review_policy))
    if ledger_updates:
        update_union_ledger(ledger_updates)

    after_ledger = read_union_ledger()
    rem = sum(1 for v in after_ledger.values()
              if isinstance(v, dict) and v.get("dataVersion") == data_version and v.get("state") == "prepared"
              and (review_policy is None or v.get("reviewPolicy") == review_policy))
    return {
        "dataVersion": data_version, "attempted": len(valid_qs),
        "published": len(clean) if res else 0, "blocked": len(blocked),
        "deferredUploadErrors": upload_errors, "blockedSchools": blocked,
        "siteVersion": res["version"] if res else None,
        "commit": res.get("commit") if res else None, "preparedRemaining": rem,
    }
