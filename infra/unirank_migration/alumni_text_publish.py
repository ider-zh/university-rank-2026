"""Harvest verified alumni attendance passes and publish multi-school text rosters.

Architecture roles:
- Development and orchestration run on 230 (Windows driver, this module's CLI).
- Harvest and site batch preparation run on 229 (runtime/inference side, holds
  ``turns.sqlite``, ``model-index.sqlite`` and pinned ``inputs/source`` files).
- Exchange receive, activation (``SiteReceiver.switch``), ``current.json`` pointer,
  public API and ``publish.jsonl`` status log stay on 227.

The publisher uses only settled ``attendance`` turns whose independent receipts
and model-index bindings pass full verification and whose quote appears verbatim
in the pinned school ``sources`` evidence. Skipped seats (``missing_photo`` in
``partial/<QID>.json`` with no receipts) plus verified passes must cover every rank
from 1 through ``reviewedThrough`` without gaps. No media/photo field is published.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import inspect
import json
from pathlib import Path
import subprocess

LANGUAGES = ("en", "zh", "ja")
DEFAULT_SCHOOLS = ("Q13371", "Q16952", "Q16955", "Q34433", "Q41506", "Q738236")
ROUTES_SHA256 = "9e2cef8129a30c3947e1acd505055c5302da70eea33a44918fbe3b38514ccd7d"
TOOL_DIR_NAME = "9bf25e4976fbe25cc09b76128730fb2717fbb6becdef7dc8430aafc0a70497bd"
LOCAL_ROLLING = Path(r"G:\Users\ider\UniRank-253\publish\rolling-02\rolling.py")
SSH = r"C:\Windows\System32\OpenSSH\ssh.exe"


# ---------------------------------------------------------------------------
# Pure helpers (shared verbatim with the remote runner via inspect.getsource).
# ---------------------------------------------------------------------------

def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode()


def hash_bytes(raw):
    import hashlib as _h
    return _h.sha256(raw).hexdigest()


def task_hash(value):
    return hash_bytes(canonical_bytes(value))


def local_names(raw_names, languages=LANGUAGES):
    if not isinstance(raw_names, dict):
        return {}
    return {k: raw_names[k] for k in languages
            if isinstance(raw_names.get(k), str)
            and raw_names[k].strip() == raw_names[k] and raw_names[k]}


def compute_reviewed_through(people, partial_rows):
    """Highest reviewed rank; every rank 1..end must be a pass or a photo-skip."""
    skipped = set()
    for item in partial_rows or ():
        if item.get("reason") == "missing_photo" and not item.get("receipts"):
            rank = item.get("rank")
            if type(rank) is not int or rank < 1:
                raise ValueError("invalid missing_photo rank in partial")
            skipped.add(rank)
    passed = set()
    for item in people:
        rank = item.get("rank")
        if type(rank) is not int or rank < 1:
            raise ValueError("invalid person rank")
        passed.add(rank)
    covered = skipped | passed
    if not passed:
        raise ValueError("no verified attendance people")
    end = max(covered)
    if end > 100 or covered != set(range(1, end + 1)):
        raise ValueError(f"reviewedThrough gap: covered={sorted(covered)}")
    return end


def build_school_row(school_qid, verified_people, partial_rows):
    """Build a pure-text alumni row {agent:{schoolQid,people,reviewedThrough}}.

    Later entries for the same personQid win (caller orders by turn rowid).
    """
    by_person = {}
    for item in verified_people:
        by_person[item["id"]] = item
    ordered = sorted(by_person.values(), key=lambda x: x["rank"])
    ranks = [p["rank"] for p in ordered]
    if len(ranks) != len(set(ranks)):
        raise ValueError("duplicate rank within school")
    end = compute_reviewed_through(ordered, partial_rows)
    return dict(agent=dict(
        schoolQid=school_qid,
        people=[dict(id=p["id"], names=p["names"], rank=p["rank"], relationshipVerified=True)
                for p in ordered if p["rank"] <= end],
        reviewedThrough=end,
    ))


def merge_school_rows(prior_rows, new_rows):
    """Merge new text rows over prior alumni schools without dropping others.

    Returns (merged_sorted_rows, changed_school_qids). Refuses to overwrite an
    existing image/media school row or duplicate school QIDs.
    """
    def index(rows):
        out = {}
        for row in rows:
            q = row["agent"]["schoolQid"]
            if q in out:
                raise ValueError(f"duplicate school row: {q}")
            out[q] = row
        return out

    old = index(prior_rows)
    new = index(new_rows)
    merged = dict(old)
    changed = []
    for q in sorted(new):
        row = new[q]
        if not row["agent"]["people"]:
            raise ValueError(f"empty new school row: {q}")
        if q in merged and "media" in merged[q]:
            raise ValueError(f"withdraw old media school first: {q}")
        if merged.get(q) != row:
            merged[q] = row
            changed.append(q)
    return [merged[q] for q in sorted(merged)], changed


def verify_attendance_turn(key, spec_raw, rec_raw, rid, bill_raw, index_row, root_str,
                           school_src, seat, batch_pin_ok=True):
    """Independently verify one settled attendance turn; return person record or None.

    Returns None for non-pass receipts. Raises ValueError for a receipt claiming
    ``pass`` that fails binding, hash, name or verbatim-quote checks.
    """
    spec = json.loads(spec_raw)
    receipt = json.loads(rec_raw)
    task = spec.get("task") or {}
    if task.get("kind") != "attendance":
        return None
    result = receipt.get("result") or {}
    if result.get("decision") != "pass":
        return None
    subject = task.get("subject", "")
    if "/" not in subject:
        raise ValueError("malformed attendance subject")
    school, person = subject.split("/", 1)
    if not batch_pin_ok or index_row is None or not bill_raw or not rid:
        raise ValueError("attendance pass lacks bill or index binding")
    owner, origin, domain, proof, outcome, seq, req_id = index_row
    if owner != task_hash([str(root_str), key]) or origin != "live" or domain != "alumni":
        raise ValueError("model-index owner/domain mismatch")
    if not proof or json.loads(outcome).get("digest") != task_hash(receipt) or req_id != rid:
        raise ValueError("model-index outcome/request mismatch")
    if receipt.get("state") != "completed" or result.get("reason") != "supported":
        raise ValueError("pass receipt state/reason mismatch")
    quote = result.get("quote", "")
    if not isinstance(quote, str) or len(quote.strip()) < 4:
        raise ValueError("pass quote too short")
    prompt = json.loads(spec["prompt"])
    if prompt.get("school") != school or prompt.get("person") != person or school_src["personQid"] != person:
        raise ValueError("prompt subject mismatch")
    names = local_names(seat.get("names"))
    prompt_names = local_names(prompt.get("names"))
    if not names or names != prompt_names:
        raise ValueError("names mismatch between seat and verified prompt")
    source_id = result.get("source")
    if not any(e.get("id") == source_id and quote in e.get("text", "")
               for e in school_src.get("attendance", ())):
        raise ValueError("quote not found verbatim in pinned source evidence")
    rank = seat.get("rank")
    if type(rank) is not int or rank < 1:
        raise ValueError("seat has invalid rank")
    return dict(id=person, rank=rank, names=names, turnKey=key,
                receiptSha256=hash_bytes(rec_raw if isinstance(rec_raw, bytes) else rec_raw.encode()),
                requestId=rid, sourceId=source_id)


PURE_FUNCS = (
    canonical_bytes, hash_bytes, task_hash, local_names,
    compute_reviewed_through, build_school_row, merge_school_rows,
    verify_attendance_turn,
)


def pure_source():
    parts = ["import json, hashlib", f"LANGUAGES = {LANGUAGES!r}"]
    for fn in PURE_FUNCS:
        parts.append(inspect.getsource(fn))
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Remote runner template (executed on 229 or 227 via `python3 -IBS -`).
# Runs inside the global namespace of pinned rolling.py after setup().
# ---------------------------------------------------------------------------

REMOTE_TEMPLATE = r'''
import os, json, time, runpy, hashlib, urllib.request
from pathlib import Path
from contextlib import closing

__PURE_SOURCE__

__HARVEST_LOGIC__

def harvest_attendance(src_root, root, index_path, schools, partials, run):
    import sqlite3
    src_root, root = Path(src_root), Path(root)
    batch = json.loads((src_root / "batch.json").read_bytes())
    verified = {q: [] for q in schools}
    audit = {q: [] for q in schools}
    with closing(sqlite3.connect(f"file:{root}/turns.sqlite?mode=ro", uri=True)) as db, \
         closing(sqlite3.connect(f"file:{Path(index_path)}?mode=ro", uri=True)) as idx:
        rows = db.execute(
            "SELECT t.key,t.spec,t.receipt,t.request_id,t.bill FROM turns t "
            "JOIN alumni_calls a USING(key) WHERE a.batch=? AND t.bill IS NOT NULL ORDER BY t.rowid",
            (run,)).fetchall()
        for key, spec_raw, rec_raw, rid, bill_raw in rows:
            spec = json.loads(spec_raw)
            task = spec.get("task") or {}
            if task.get("kind") != "attendance":
                continue
            school = task.get("subject", "").split("/", 1)[0]
            if school not in verified:
                continue
            if school not in batch.get("schools", {}):
                raise ValueError("school outside pinned batch")
            pin = batch["schools"][school]
            seat_file = src_root / "schools" / (school + ".jsonl")
            src_file = src_root / "sources" / (school + ".jsonl")
            pin_ok = (hash_bytes(seat_file.read_bytes()) == pin["candidates"]
                      and hash_bytes(src_file.read_bytes()) == pin["sources"])
            person = task["subject"].split("/", 1)[1]
            seats = [json.loads(line) for line in seat_file.read_bytes().splitlines()]
            srcs = [json.loads(line) for line in src_file.read_bytes().splitlines()]
            seat = next((x for x in seats if x["personQid"] == person), None)
            school_src = next((x for x in srcs if x["personQid"] == person), None)
            if seat is None or school_src is None:
                raise ValueError("pass person missing from pinned seat or sources")
            irow = idx.execute(
                "SELECT owner,origin,domain,proof,outcome,seq,id FROM executions "
                "JOIN requests USING(business) WHERE business=? AND NOT EXISTS "
                "(SELECT 1 FROM conflicts WHERE business=?)", (key, key)).fetchone()
            req_count = idx.execute("SELECT count(*) FROM requests WHERE business=?", (key,)).fetchone()[0]
            if req_count != 1:
                raise ValueError("unexpected request count for pass")
            rec = verify_attendance_turn(key, spec_raw, rec_raw, rid, bill_raw, irow, str(root),
                                         school_src, seat, pin_ok)
            if rec is not None:
                verified[school].append(rec)
                audit[school].append({k: rec[k] for k in ("id", "rank", "turnKey", "receiptSha256", "sourceId")})
    rows_out = {}
    for q in schools:
        if verified[q]:
            rows_out[q] = build_school_row(q, verified[q], partials.get(q, []))
    record = dict(schema=1, run=run, schools={q: rows_out[q]["agent"] for q in rows_out}, audit=audit)
    return rows_out, record, audit


setup()
assert not site.isolated()
ex = Path.home() / ".unirank-exchange-238"
srcroot = S / "site" if receiving else S / "sender"
policy_pin = INITIAL_POLICY
cfg = CTX["params"]
op = CTX["op"]

def build_decision(prior, folder, files, proposal, base_approval, changed, attendance_record):
    attendance_raw = canonical_bytes(attendance_record)
    attendance_sha = digest(attendance_raw)
    acc_raw = canonical_bytes(dict(schema=1, run=RUN, policy=policy_pin, attendanceSha256=attendance_sha))
    acc_sha = digest(acc_raw)
    data = {k: prior[k] for k in SITE_KEYS}
    data.update(alumni=proposal, review="approved", rights="approved")
    alumni.check_base(folder, P / "approvals" / (prior["siteVersion"] + ".json"), data, files,
                      upstream=base_approval)
    projection_raw = alumni.project(folder, data)
    projected = digest(projection_raw)
    data.update(verification=dict(attendanceSha256=attendance_sha, acceptanceSha256=acc_sha,
                                  policy=policy_pin, baseVersion=prior["siteVersion"],
                                  changed=list(changed), projectionSha256=projected),
                version=1, scope=prior["scope"])
    member = lib.File(alumni.INDEX, len(projection_raw), projected)
    non_alumni = [f for f in files if f.name != alumni.INDEX]
    members = sorted([*non_alumni, member], key=lambda f: f.name)
    assert alumni.unchanged(members, prior["sample"]) == alumni.unchanged(files, prior["sample"])
    version = digest(site.manifest(data, members, inspect=True))
    data["siteVersion"] = version
    up = digest(encode(data))
    return data, version, up, projected, acc_raw, attendance_raw

def read_ack_with_retry(path, tries=15, delay=1.0):
    for i in range(tries):
        try:
            return read(path)
        except ValueError:
            if i == tries - 1:
                raise
            time.sleep(delay)


def expected_map(rows):
    return {r["agent"]["schoolQid"]: alumni.school_record(r) for r in rows}

if op == "snapshot":
    assert receiving
    anchor = active()
    prior, folder, files = inspect_base(anchor, policy_pin)
    print(encode(dict(anchor=anchor, files=len(files),
                      schools=[r["agent"]["schoolQid"] for r in prior.get("alumni", {}).get("schools", [])])).hex())
    raise SystemExit

if op == "partials":
    assert receiving
    out = {}
    for q in cfg["schools"]:
        f = W / "partial" / (q + ".json")
        out[q] = json.loads(f.read_bytes()) if f.is_file() else []
    print(encode(out).hex())
    raise SystemExit

if op == "harvest":
    assert not receiving
    anchor = CTX["anchor"]
    prior, folder, files = inspect_base(anchor, policy_pin)
    rows_by_school, record, audit = harvest_attendance(
        W / "inputs/source", Path.home() / ".local/share/unirank/agent-250/runtime/harness/alumni",
        Path.home() / ".local/share/unirank/agent-250/runtime/index/model-index.sqlite",
        cfg["schools"], cfg["partials"], RUN)
    prior_rows = prior.get("alumni", {}).get("schools", [])
    merged, changed = merge_school_rows(prior_rows, list(rows_by_school.values()))
    print(encode(dict(rowsBySchool=rows_by_school, mergedSchools=merged, changed=changed,
                      attendanceRecord=record)).hex())
    raise SystemExit

anchor = CTX["anchor"]
policy_pin_local = policy_pin

def build_for_anchor(prior, folder, files):
    proposal = dict(baseVersion=prior["siteVersion"], schools=CTX["mergedSchools"])
    return proposal, build_decision(prior, folder, files, proposal, anchor["approval"],
                                   CTX["changed"], CTX["attendanceRecord"])

if op == "check":
    prior, folder, files = inspect_base(anchor, policy_pin)
    proposal, (data, version, up, projected, acc_raw, attendance_raw) = build_for_anchor(prior, folder, files)
    os.environ["UNIRANK_SITE_APPROVAL"] = up
    expected = expected_map(proposal["schools"])
    print(encode(dict(version=version, approval=up, changed=CTX["changed"],
                      projectionSha256=projected,
                      people={q: len(rec["people"]) for q, rec in expected.items()})).hex())
    raise SystemExit

if op == "issue":
    assert not receiving
    prior, folder, files = inspect_base(anchor, policy_pin)
    proposal, (data, version, up, projected, acc_raw, attendance_raw) = build_for_anchor(prior, folder, files)
    os.environ["UNIRANK_SITE_APPROVAL"] = up
    assert CTX["version"] == version and CTX["approval"] == up
    save(P / "acceptance", acc_raw)
    save(P / "attendance", attendance_raw)
    for r in proposal["schools"]:
        if r["agent"]["schoolQid"] in CTX["changed"]:
            save(P / "packs", encode(r))
    approval = save(P / "approvals", encode(data), version)
    assert site.prepare(folder, P / "staging", approval) == version
    seq = anchor["seq"] + 1
    timing = P / "timing" / (version + ".json")
    if timing.exists():
        stored = json.loads(read(timing))
        assert stored["approval"] == up and stored["anchor"] == anchor
        created = stored["created"]
    else:
        created = cfg["created"]
        save(P / "timing", encode(dict(created=created, approval=up, anchor=anchor)), version)
    batch = site.prepare(folder, srcroot, approval, seq, CODE, created)
    assert (batch.version, batch.upstream, batch.commit, batch.first, batch.last) == (version, up, CODE, seq, seq)
    out = dict(ctx=CTX, version=version, approval=up, batch=batch.id, decision=data, sequence=seq)
    save(P / "text-issued", encode(out), version)
    print(encode(out).hex())
    raise SystemExit

ctx = CTX["issued"]
version, up, bid = sha(ctx["version"]), sha(ctx["approval"]), sha(ctx["batch"])
seq = ctx["sequence"]

if op == "ship":
    assert not receiving
    proposal = dict(baseVersion=anchor["siteVersion"] if "siteVersion" in anchor else anchor["version"],
                    schools=CTX["mergedSchools"])
    batch = lib.Batch.read(srcroot / "exchange/outgoing" / bid, bid)
    assert (batch.version, batch.upstream, batch.commit, batch.first, batch.last) == (version, up, CODE, seq, seq)
    lib.transfer(srcroot, lib.Peer(ex / "ssh_config"), bid)
    print("sent", bid)
    raise SystemExit

if op == "install":
    assert receiving
    os.environ["UNIRANK_SITE_APPROVAL"] = up
    approval_file = P / "approvals" / (version + ".json")
    if not approval_file.is_file():
        save(P / "approvals", encode(ctx["decision"]), version)
    assert read(approval_file, up) == encode(ctx["decision"])
    for r in ctx["decision"]["alumni"]["schools"]:
        if r["agent"]["schoolQid"] in CTX["changed"]:
            save(P / "packs", encode(r))
    packet = ex / "exchange/incoming" / bid
    batch = lib.Batch.read(packet, bid)
    assert (batch.version, batch.upstream, batch.commit, batch.first, batch.last, batch.withdrawal) == \
           (version, up, CODE, seq, seq, anchor["floor"])
    batch.check(packet / "payload")
    receiver = site.SiteReceiver(ex, srcroot, approval_file)
    assert receiver.verify(packet / "payload", batch).rows == batch.rows
    if active()["version"] != version:
        assert active() == anchor, "concurrent site change before switch"
        receiver.switch(bid, anchor["epoch"], anchor["version"])
    after = active()
    assert after["version"] == version and after["batch"] == bid and after["approval"] == up and after["floor"] == anchor["floor"]
    lib.Peer(ex / "ssh_config").send_ack(ex, bid)
    print(encode(after).hex())
    raise SystemExit

after = CTX["after"]
assert after["version"] == version and after["batch"] == bid and after["approval"] == up

if op in ("finish", "publish"):
    if op == "finish":
        assert not receiving
        batch = lib.Batch.read(srcroot / "exchange/outgoing" / bid, bid)
        ack = read_ack_with_retry(ex / "exchange/incoming" / (bid + ".json"))
        assert ack == receipt(batch)
        from infra.exchange.receiver import acknowledge
        if not (srcroot / "exchange/outgoing" / (bid + ".ack.json")).is_file():
            acknowledge(srcroot, bid, ack)
    else:
        assert receiving and active() == after
        with closing(ledger(srcroot)) as db:
            batch = site.SiteReceiver._stored(db, version)
        ack = read_ack_with_retry(ex / "exchange/ack" / (bid + ".json"))
        assert ack == receipt(batch)
    os.environ["UNIRANK_SITE_APPROVAL"] = up
    prior_now, folder_now, files_now = inspect_base(after, policy_pin)
    all_rows = expected_map(prior_now["alumni"]["schools"])
    schools_changed = sorted(CTX["changed"])
    assert all(q in all_rows for q in schools_changed)
    proj_sha = digest(alumni.project(folder_now, prior_now))
    assert proj_sha == prior_now["verification"]["projectionSha256"]
    if op == "finish":
        tool = next(p for p in (P / "tools").glob("*/routes.py") if digest(p.read_bytes()) == ROUTES_PIN)
        request = runpy.run_path(str(tool))["request"]
        info = request("")
        assert info["version"] == version and set(info["alumniIds"]) == set(all_rows) and info["universityCount"] == 1000
        for q, rec in all_rows.items():
            tail = "/universities/" + q + "/alumni"
            live = request("/" + version + tail)
            assert live == dict(release=prior_now["catalog"], universityId=q, sprite=None, people=rec["people"]), (q, live)
            request("/" + prior_now["alumni"]["baseVersion"] + tail, 409)
    result = dict(schema=1, schools=schools_changed, siteVersion=version,
                  baseVersion=prior_now["alumni"]["baseVersion"], siteBatch=bid, approvalSha256=up,
                  ackSha256=digest(ack), projectionSha256=proj_sha, webpSha256=None,
                  floor=after["floor"], sequence=after["seq"], revision=after["revision"],
                  people={q: len(all_rows[q]["people"]) for q in schools_changed},
                  reviewedThrough={q: [r for r in prior_now["alumni"]["schools"] if r["agent"]["schoolQid"] == q][0]["agent"]["reviewedThrough"] for q in schools_changed})
    if op == "finish":
        print(encode(dict(result=result, commit=digest(encode(result)))).hex())
        raise SystemExit
    assert result == CTX["result"] and digest(encode(result)) == CTX["commit"]
    save(P / "commits", encode(result), version)
    for q in schools_changed:
        url = f"http://127.0.0.1:18788/api/v1/site/{version}/universities/{q}/alumni"
        with urllib.request.urlopen(url, timeout=15) as resp:
            assert resp.status == 200
            live = json.loads(resp.read())
        assert live == dict(release=prior_now["catalog"], universityId=q, sprite=None,
                            people=all_rows[q]["people"]), (q, live)
    import fcntl
    import tempfile as _tf
    log = W / "publish.jsonl"
    with (P / "publish.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        raw = read(log) if log.exists() else b""
        assert not raw or raw.endswith(b"\n")
        events = [json.loads(line) for line in raw.splitlines()]
        if not events or events[-1]["version"] != version:
            line = alumni.progress(prior_now, version, run=RUN, start=1798600077, at=int(time.time()),
                                   target=max(6, len(prior_now["alumni"]["schools"])),
                                   first=events[-1]["seq"] + 1 if events else 1)
            with _tf.TemporaryDirectory(dir=W) as tmp:
                f = Path(tmp) / "event"
                with f.open("xb") as out:
                    out.write(raw + line)
                    out.flush()
                    os.fsync(out.fileno())
                assert active() == after
                os.replace(f, log)
            lib.sync(W)
    print(encode(dict(commit=digest(encode(result)), result=result)).hex())
    raise SystemExit

raise SystemExit("unknown op: " + op)
'''


def rolling_source():
    if LOCAL_ROLLING.is_file():
        raw = LOCAL_ROLLING.read_bytes()
        return raw, hashlib.sha256(raw).hexdigest()
    for sub in ("workspace", "project"):
        candidate = (Path.home() / sub / "unirank-alumni/253/publish/tools"
                     / TOOL_DIR_NAME / "rolling.py")
        if candidate.is_file():
            raw = candidate.read_bytes()
            return raw, hashlib.sha256(raw).hexdigest()
    raise FileNotFoundError("pinned rolling.py not found on this host")


def build_remote_script(rolling_raw, body_params):
    """Assemble a self-contained script run via `python3 -IBS -` on 229/227."""
    rolling_sha = hashlib.sha256(rolling_raw).hexdigest()
    body = (REMOTE_TEMPLATE
            .replace("__PURE_SOURCE__", pure_source())
            .replace("__HARVEST_LOGIC__", "")
            .replace("ROUTES_PIN", repr(ROUTES_SHA256)))
    ctx_json = json.dumps(body_params, ensure_ascii=False, sort_keys=True)
    header = (
        "import hashlib as _h, json as _j\n"
        "from pathlib import Path as _P\n"
        f"_candidates = [_P.home() / 'project/unirank-alumni/253/publish/tools/{TOOL_DIR_NAME}/rolling.py',"
        f" _P.home() / 'workspace/unirank-alumni/253/publish/tools/{TOOL_DIR_NAME}/rolling.py']\n"
        "_p = next(p for p in _candidates if p.is_file())\n"
        "_raw = _p.read_bytes()\n"
        f"assert _h.sha256(_raw).hexdigest() == {rolling_sha!r}, 'rolling.py pin mismatch'\n"
        "g = {'__name__': 'pinned_rolling', '__file__': str(_p)}\n"
        "exec(compile(_raw, str(_p), 'exec'), g)\n"
        f"g['CTX'] = _j.loads({ctx_json!r})\n"
    )
    footer = f"exec(compile({body!r}, 'alumni_text_publish_remote', 'exec'), g)\n"
    return header + footer


class RemoteError(RuntimeError):
    pass


def ssh_call(host, script, timeout=360):
    full = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no",
            "-o", "ConnectTimeout=10", f"ider@192.168.1.{host}", "python3 -IBS -"]
    if Path(SSH).is_file():
        full[0] = SSH
    proc = subprocess.run(full, input=script.encode("utf-8"), capture_output=True, timeout=timeout)
    if proc.returncode:
        tail = proc.stderr.decode("utf-8", errors="replace").splitlines()[-4:]
        raise RemoteError(f"{host} failed rc={proc.returncode}: {tail}")
    return proc.stdout.decode("utf-8").strip()


def call_op(op, host, params, **extra):
    rolling_raw, _ = rolling_source()
    payload = dict(op=op, params=params, **extra)
    out = ssh_call(host, build_remote_script(rolling_raw, payload))
    if op in ("ship",):
        return out
    return json.loads(bytes.fromhex(out))


def publish_flow(apply=False, schools=DEFAULT_SCHOOLS, hosts=("229", "227"), ssh_checker=None):
    """Run dry-run or full multi-school verified-attendance text publication.

    Steps: snapshot (227) -> partials (227) -> harvest (229, read-only) ->
    check on 229 and 227 -> [apply only] issue (229) -> ship (229) ->
    install (227) -> finish (229) -> publish (227).
    """
    params = {
        "schools": list(schools),
        "created": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    snap = call_op("snapshot", hosts[1], params)
    anchor = snap["anchor"]
    params["partials"] = call_op("partials", hosts[1], params)
    harv = call_op("harvest", hosts[0], params, anchor=anchor)
    summary = dict(baseVersion=anchor["version"], baseSeq=anchor["seq"],
                   changed=harv["changed"], people={q: len(r["agent"]["people"]) for q, r in harv["rowsBySchool"].items()},
                   reviewedThrough={q: r["agent"]["reviewedThrough"] for q, r in harv["rowsBySchool"].items()})
    if not harv["changed"]:
        return dict(applied=False, reason="no new verified school rows", summary=summary)
    plan_ctx = dict(anchor=anchor, params=params, mergedSchools=harv["mergedSchools"],
                    changed=harv["changed"], attendanceRecord=harv["attendanceRecord"])
    c229 = call_op("check", hosts[0], params, **{k: v for k, v in plan_ctx.items() if k != "params"})
    c227 = call_op("check", hosts[1], params, **{k: v for k, v in plan_ctx.items() if k != "params"})
    if c229 != c227:
        raise RemoteError(f"229/227 decision mismatch: {c229} vs {c227}")
    summary["version"] = c229["version"]
    summary["people"] = c229["people"]
    summary["projectionSha256"] = c229["projectionSha256"]
    if not apply:
        return dict(applied=False, dryRun=True, summary=summary)

    issue_in = dict(plan_ctx, version=c229["version"], approval=c229["approval"])
    issued = call_op("issue", hosts[0], params, **{k: v for k, v in issue_in.items() if k != "params"})
    call_op("ship", hosts[0], params, issued=issued, **{k: v for k, v in plan_ctx.items() if k != "params"})
    after = call_op("install", hosts[1], params, issued=issued, **{k: v for k, v in plan_ctx.items() if k != "params"})
    fin = call_op("finish", hosts[0], params, issued=issued, after=after,
                  projectionSha256=c229["projectionSha256"], **{k: v for k, v in plan_ctx.items() if k != "params"})
    pub = call_op("publish", hosts[1], params, issued=issued, after=after, result=fin["result"], commit=fin["commit"],
                  projectionSha256=c229["projectionSha256"], **{k: v for k, v in plan_ctx.items() if k != "params"})
    summary["activeAfter"] = after
    summary["commit"] = pub["commit"]
    return dict(applied=True, summary=summary)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="publish after dry-run checks pass")
    parser.add_argument("--schools", default=",".join(DEFAULT_SCHOOLS), help="comma-separated pilot QIDs")
    args = parser.parse_args(argv)
    schools = [q.strip() for q in args.schools.split(",") if q.strip()]
    out = publish_flow(apply=args.apply, schools=schools)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
