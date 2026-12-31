"""Publish alumni photo wall (early standard: WebP sprite + credits) end-to-end.

Flow:
1. Media preparation runs on 229 via alumni_photo_media (Wikidata P18 entry images,
   face-focused 120x150 WebP crops, 4-column sprite, once-per-data-version ledger).
2. Sprite upload runs on 227 via pinned put_sprite (conditional create + readback)
   to the private SeaweedFS writer socket; API reader socket serves the bytes.
3. Site decision / exchange / switch / ack / commit run through the pinned
   rolling.py + frozen 0c297f30 publisher (issue on 229, install/switch on 227,
   public HTTPS verification on 229, loopback JSON+binary verification on 227).
"""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import time

from infra.unirank_migration.alumni_photo_media import canonical_bytes
from infra.unirank_migration import alumni_photo_media as media_mod
from infra.unirank_migration.alumni_text_publish import (
    LOCAL_ROLLING, ROUTES_SHA256, TOOL_DIR_NAME, rolling_source,
)

SSH = r"C:\Windows\System32\OpenSSH\ssh.exe"
STORAGE_PY_PATH = "/home/ider/project/unirank-alumni/253/transport/adb8283c/backend/pipelines/alumni/storage.py"
STORAGE_PY_SHA256 = "d2f3dc4bb54b0fa25d42545edc24422d99f9cc38f84c2b782267c9080bc826e2"
STORAGE_CODE_ROOT = "/home/ider/project/unirank-alumni/253/transport/adb8283c"
WRITER_SOCK = "/home/ider/project/unirank-alumni/253/storage/live/writer/client/s3.sock"


# ---------------------------------------------------------------------------
# Pure helpers shared with remote runner
# ---------------------------------------------------------------------------

def image_provenance_record(school, row, data_version, policy_pin, run):
    """Deterministic provenance record for an entry-image alumni row."""
    people = []
    credits = {c["creditId"]: c for c in row["media"]["credits"]}
    for item in row["agent"]["people"]:
        c = credits[item["creditId"]]
        people.append({"id": item["id"], "rank": item["rank"],
                       "originalSha256": item["originalSha256"],
                       "cropSha256": item["cropSha256"],
                       "creditId": item["creditId"], "sourceUrl": c["sourceUrl"]})
    return {
        "schema": 1, "kind": "alumni-entry-image", "run": run,
        "policy": policy_pin, "school": school, "dataVersion": data_version,
        "spriteSha256": row["media"]["sprite"]["sha256"], "people": people,
    }


def build_result(prior_now, after, bid, ack_sha, proj_sha, sprite, schools_changed, all_people):
    return {
        "schema": 1, "schools": list(schools_changed),
        "siteVersion": after["version"],
        "baseVersion": prior_now["alumni"]["baseVersion"],
        "siteBatch": bid, "approvalSha256": after["approval"],
        "ackSha256": ack_sha, "projectionSha256": proj_sha,
        "webpSha256": sprite["sha256"],
        "floor": after["floor"], "sequence": after["seq"], "revision": after["revision"],
        "people": all_people,
        "sprite": {"sha256": sprite["sha256"], "width": sprite["width"], "height": sprite["height"]},
    }


PUBLISH_PURE = (image_provenance_record, build_result)


def publish_pure_source():
    import inspect
    return "\n\n".join(inspect.getsource(fn) for fn in PUBLISH_PURE)


# ---------------------------------------------------------------------------
# Sprite upload on 227 (standalone python3 + PIL via pinned storage.py)
# ---------------------------------------------------------------------------

UPLOAD_SCRIPT = r'''
import hashlib, importlib.util, json, sys
from pathlib import Path
from contextlib import closing

ctx = json.loads(sys.argv[1])
storage_path = Path(ctx["storagePy"])
assert hashlib.sha256(storage_path.read_bytes()).hexdigest() == ctx["storageSha"], "storage.py pin mismatch"
spec = importlib.util.spec_from_file_location("pinned_alumni_storage", str(storage_path))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
data = bytes.fromhex(ctx["webpHex"])
readback = mod.put_sprite(Path(ctx["writerSock"]), ctx["school"], ctx["sprite"], data)
assert dict(readback) == ctx["sprite"], (readback, ctx["sprite"])
print(json.dumps({"readback": dict(readback)}, sort_keys=True))
'''


def upload_sprite_227(school, sprite, webp_bytes, timeout=120):
    return upload_sprites_batch_227({school: (sprite, webp_bytes)}, timeout=timeout)[school]


BATCH_UPLOAD_SCRIPT = r'''
import hashlib, importlib.util, json, sys
from pathlib import Path

ctx = json.loads(sys.argv[1])
storage_path = Path(ctx["storagePy"])
assert hashlib.sha256(storage_path.read_bytes()).hexdigest() == ctx["storageSha"], "storage.py pin mismatch"
spec = importlib.util.spec_from_file_location("pinned_alumni_storage", str(storage_path))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
out = {}
for school, item in ctx["items"].items():
    data = bytes.fromhex(item["webpHex"])
    rb = mod.put_sprite(Path(ctx["writerSock"]), school, item["sprite"], data)
    assert dict(rb) == item["sprite"], (school, rb, item["sprite"])
    out[school] = dict(rb)
print(json.dumps(out, sort_keys=True))
'''


def upload_sprites_batch_227(school_items, timeout=600):
    """Upload multiple sprites over a single SSH session. school_items: {q: (sprite, webp_bytes)}."""
    if not school_items:
        return {}
    items = {q: {"sprite": sp, "webpHex": wb.hex()} for q, (sp, wb) in school_items.items()}
    params = {
        "items": items, "storagePy": STORAGE_PY_PATH, "storageSha": STORAGE_PY_SHA256,
        "writerSock": WRITER_SOCK,
    }
    cmd = f"import sys\nsys.argv = ['upload', {json.dumps(json.dumps(params))}]\n" + BATCH_UPLOAD_SCRIPT
    full = [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
            "ider@192.168.1.227", "python3 -I -B -"]
    proc = subprocess.run(full, input=cmd.encode("utf-8"), capture_output=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError(f"batch upload failed rc={proc.returncode}: {proc.stderr.decode('utf-8', 'replace')[-1500:]}")
    return json.loads(proc.stdout.decode("utf-8").strip().splitlines()[-1])


# ---------------------------------------------------------------------------
# Remote publish runner (runs inside pinned rolling.py globals on 229 / 227)
# ---------------------------------------------------------------------------

REMOTE_TEMPLATE = r'''
import os, json, time, runpy, http.client
from pathlib import Path
from contextlib import closing

__PURE_SOURCE__

__MEDIA_PURE_SOURCE__

__PUBLISH_PURE_SOURCE__

setup()
assert not site.isolated()
ex = Path.home() / ".unirank-exchange-238"
srcroot = S / "site" if receiving else S / "sender"
policy_pin = INITIAL_POLICY
cfg = CTX["params"]
op = CTX["op"]
school = cfg["school"]


def read_ack_with_retry(path, tries=20, delay=1.0):
    for i in range(tries):
        try:
            return read(path)
        except ValueError:
            if i == tries - 1:
                raise
            time.sleep(delay)


def proposal_for(prior):
    rows = cfg.get("rows") or [cfg["row"]]
    replace_qids = [r["agent"]["schoolQid"] for r in rows]
    for row, sq in zip(rows, replace_qids):
        assert row["agent"]["schoolQid"] == sq and row["readback"] == row["media"]["sprite"]
    merged, changed = merge_photo_school_rows(prior["alumni"]["schools"], rows, replace_qids)
    assert set(changed) <= set(replace_qids)
    return dict(baseVersion=prior["siteVersion"], schools=merged), changed


def provenance_bytes():
    rows = cfg.get("rows") or [cfg["row"]]
    if len(rows) == 1 and not cfg.get("rows"):
        prov = image_provenance_record(school, cfg["row"], cfg["dataVersion"], policy_pin, RUN)
    else:
        prov = dict(schema=1, kind="alumni-entry-image-batch", run=RUN, policy=policy_pin,
                    dataVersion=cfg["dataVersion"],
                    records=[image_provenance_record(r["agent"]["schoolQid"], r, cfg["dataVersion"], policy_pin, RUN)
                             for r in rows])
    raw = canonical_bytes(prov)
    acc = canonical_bytes(dict(schema=1, run=RUN, policy=policy_pin, attendanceSha256=digest(raw)))
    return raw, acc


def build_decision(prior, folder, files):
    proposal, changed = proposal_for(prior)
    att_raw, acc_raw = provenance_bytes()
    data = {k: prior[k] for k in SITE_KEYS}
    data.update(alumni=proposal, review="approved", rights="approved")
    alumni.check_base(folder, P / "approvals" / (prior["siteVersion"] + ".json"), data, files,
                      upstream=cfg["anchor"]["approval"])
    projection_raw = alumni.project(folder, data)
    projected = digest(projection_raw)
    data.update(verification=dict(attendanceSha256=digest(att_raw), acceptanceSha256=digest(acc_raw),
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
    return proposal, changed, data, version, up, projected, acc_raw, att_raw


def expected_map(rows):
    return {r["agent"]["schoolQid"]: alumni.school_record(r) for r in rows}


def expected_live(rec, version):
    if rec["sprite"] is None:
        return dict(sprite=None, people=rec["people"])
    sp = rec["sprite"]
    return dict(sprite=dict(url=f"/api/v1/site/{version}/media/alumni/{rec['universityId']}/{sp['sha256']}.webp",
                            width=sp["width"], height=sp["height"]),
                people=rec["people"])


if op == "snapshot":
    assert receiving
    anchor = active()
    prior, folder, files = inspect_base(anchor, policy_pin)
    print(encode(dict(anchor=anchor, baseSchools=[r["agent"]["schoolQid"] for r in prior["alumni"]["schools"]],
                      priorVersion=prior["siteVersion"])).hex())
    raise SystemExit

if op == "check":
    anchor = cfg["anchor"]
    prior, folder, files = inspect_base(anchor, policy_pin)
    proposal, changed, data, version, up, projected, _, _ = build_decision(prior, folder, files)
    os.environ["UNIRANK_SITE_APPROVAL"] = up
    expected = expected_map(proposal["schools"])
    rec = expected[school]
    assert rec["sprite"] is not None and len(rec["people"]) >= 1
    targets = sorted(set(changed) or {school})
    for q in targets:
        assert q in expected and expected[q]["sprite"] is not None and len(expected[q]["people"]) >= 1
    print(encode(dict(version=version, approval=up, changed=changed,
                      projectionSha256=projected, people=len(rec["people"]),
                      sprite=rec["sprite"],
                      sprites={q: expected[q]["sprite"] for q in targets})).hex())
    raise SystemExit

if op == "issue":
    assert not receiving
    anchor = cfg["anchor"]
    prior, folder, files = inspect_base(anchor, policy_pin)
    proposal, changed, data, version, up, projected, acc_raw, att_raw = build_decision(prior, folder, files)
    os.environ["UNIRANK_SITE_APPROVAL"] = up
    assert CTX["version"] == version and CTX["approval"] == up
    save(P / "acceptance", acc_raw)
    save(P / "attendance", att_raw)
    for r in proposal["schools"]:
        if r["agent"]["schoolQid"] in changed:
            save(P / "packs", encode(r))
    approval = save(P / "approvals", encode(data), version)
    assert site.prepare(folder, P / "staging", approval) == version
    seq = anchor["seq"] + 1
    timing = P / "timing" / (sha(version) + ".json")
    if timing.is_file():
        stored = json.loads(read(timing))
        assert isinstance(stored.get("created"), str) and stored["approval"] == up and stored["anchor"] == anchor
        created = stored["created"]
    else:
        created = cfg["created"]
        save(P / "timing", encode(dict(created=created, approval=up, anchor=anchor)), version)
    batch = site.prepare(folder, srcroot, approval, seq, CODE, created)
    assert (batch.version, batch.upstream, batch.commit, batch.first, batch.last) == (version, up, CODE, seq, seq)
    out = dict(version=version, approval=up, batch=batch.id, decision=data, sequence=seq)
    save(P / "photo-issued", encode(out), version)
    print(encode(out).hex())
    raise SystemExit

ctx = CTX["issued"]
version, up, bid = sha(ctx["version"]), sha(ctx["approval"]), sha(ctx["batch"])
seq = ctx["sequence"]

if op == "ship":
    assert not receiving
    batch = lib.Batch.read(srcroot / "exchange/outgoing" / bid, bid)
    assert (batch.version, batch.upstream, batch.commit, batch.first, batch.last) == (version, up, CODE, seq, seq)
    lib.transfer(srcroot, lib.Peer(ex / "ssh_config"), bid)
    print("sent", bid)
    raise SystemExit

if op == "install":
    assert receiving
    anchor = CTX["anchor"]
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
    targets = schools_changed or [school]
    for q in targets:
        assert q in all_rows and all_rows[q]["sprite"] is not None and len(all_rows[q]["people"]) >= 1
    proj_bytes = alumni.project(folder_now, prior_now)
    proj_sha = digest(proj_bytes)
    assert proj_sha == prior_now["verification"]["projectionSha256"]
    sprite_meta = all_rows[school]["sprite"] if school in all_rows else all_rows[targets[0]]["sprite"]
    base_v = prior_now["alumni"]["baseVersion"]

    if op == "finish":
        tool = next(p for p in (P / "tools").glob("*/routes.py") if digest(p.read_bytes()) == ROUTES_PIN)
        request = runpy.run_path(str(tool))["request"]
        info = request("")
        assert info["version"] == version and set(info["alumniIds"]) == set(all_rows) and info["universityCount"] == 1000
        proj_all = json.loads(proj_bytes)["schools"]
        credits_alumni = request(f"/{version}/credits")["alumni"]
        credits_by_q = {}
        for item in credits_alumni:
            credits_by_q.setdefault(item["universityId"], []).append(item)

        def _verify_target(q):
            rec = all_rows[q]
            exp_live = expected_live(rec, version)
            tail_bin = f"/media/alumni/{q}/{rec['sprite']['sha256']}.webp"
            proj_row = proj_all[q]
            exp_credits = [dict(universityId=q, personId=p["id"], names=p["names"], **c)
                           for p, c in zip(proj_row["people"], proj_row["credits"], strict=True)]
            last_exc = None
            for attempt in range(4):
                try:
                    live = request(f"/{version}/universities/{q}/alumni")
                    assert live == dict(release=prior_now["catalog"], universityId=q, **exp_live), (q, live)
                    assert request(f"/{version}{tail_bin}", binary=True) == (rec["sprite"]["sha256"], rec["sprite"]["bytes"])
                    request(f"/{base_v}{tail_bin}", 409)
                    assert credits_by_q.get(q, []) == exp_credits
                    return True
                except Exception as exc:
                    last_exc = exc
                    time.sleep(2 + attempt * 2)
            raise last_exc

        import concurrent.futures as _cf
        with _cf.ThreadPoolExecutor(max_workers=4) as _ex:
            assert all(list(_ex.map(_verify_target, targets)))
    else:
        conn = http.client.HTTPConnection("127.0.0.1", 18788, timeout=20)
        try:
            for q in targets:
                rec = all_rows[q]
                conn.request("GET", f"/api/v1/site/{version}/universities/{q}/alumni",
                             headers={"Cache-Control": "no-cache"})
                res = conn.getresponse()
                body = res.read()
                assert res.status == 200, (q, res.status)
                live = json.loads(body)
                assert live == dict(release=prior_now["catalog"], universityId=q,
                                    **expected_live(rec, version)), (q, live)
                tail_bin = f"/media/alumni/{q}/{rec['sprite']['sha256']}.webp"
                conn.request("GET", f"/api/v1/site/{version}{tail_bin}",
                             headers={"Cache-Control": "no-cache"})
                res = conn.getresponse()
                blob = res.read()
                assert res.status == 200 and hashlib.sha256(blob).hexdigest() == rec["sprite"]["sha256"]
                assert len(blob) == rec["sprite"]["bytes"]
        finally:
            conn.close()

    result = build_result(prior_now, after, bid, digest(ack), proj_sha, sprite_meta,
                          schools_changed, {q: len(all_rows[q]["people"]) for q in schools_changed})
    if op == "finish":
        print(encode(dict(result=result, commit=digest(encode(result)))).hex())
        raise SystemExit

    assert result == CTX["result"] and digest(encode(result)) == CTX["commit"]
    save(P / "commits", encode(result), version)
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


def build_remote_script(rolling_raw, body_params):
    rolling_sha = hashlib.sha256(rolling_raw).hexdigest()
    body = (REMOTE_TEMPLATE
            .replace("__PURE_SOURCE__", media_mod.pure_source())
            .replace("__MEDIA_PURE_SOURCE__", "")
            .replace("__PUBLISH_PURE_SOURCE__", publish_pure_source())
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
    footer = f"exec(compile({body!r}, 'alumni_photo_publish_remote', 'exec'), g)\n"
    return header + footer


class RemoteError(RuntimeError):
    pass


def ssh_call(host, script, timeout=360):
    full = [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
            f"ider@192.168.1.{host}", "python3 -IBS -"]
    proc = subprocess.run(full, input=script.encode("utf-8"), capture_output=True, timeout=timeout)
    if proc.returncode:
        tail = proc.stderr.decode("utf-8", errors="replace").splitlines()[-5:]
        raise RemoteError(f"{host} failed rc={proc.returncode}: {tail}")
    return proc.stdout.decode("utf-8").strip()


def call_op(op, host, params, **extra):
    rolling_raw, _ = rolling_source()
    payload = dict(op=op, params=params, **extra)
    out = ssh_call(host, build_remote_script(rolling_raw, payload), timeout=900)
    if op in ("ship",):
        return out
    return json.loads(bytes.fromhex(out))


def publish_photo_school(school, row, data_version, apply=False, hosts=("229", "227")):
    """Dry-run (check on both hosts) or full photo-row publication for one school."""
    out = publish_photo_batch([row], data_version, apply=apply, hosts=hosts)
    return out


def pub_verified_step(op, host, params, **extra):
    """Retry post-activation verification steps on transient network errors."""
    last = None
    for attempt in range(3):
        try:
            return call_op(op, host, params, **extra)
        except RemoteError as exc:
            last = exc
            msg = str(exc)
            if not any(k in msg for k in ("Timeout", "timeout", "ssl", "SSL", "EOF", "reset", "Broken pipe", "timed out")):
                raise
            time.sleep(5 * (attempt + 1))
    raise last


def publish_photo_batch(rows, data_version, apply=False, hosts=("229", "227")):
    """Dry-run or publish a batch of photo rows together (single site version switch)."""
    if not rows:
        raise ValueError("rows must not be empty")
    school = rows[0]["agent"]["schoolQid"]
    params = {
        "school": school, "row": rows[0], "rows": list(rows), "dataVersion": data_version,
        "replaceQids": [r["agent"]["schoolQid"] for r in rows],
        "created": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    snap = call_op("snapshot", hosts[1], params)
    params["anchor"] = snap["anchor"]
    ch229 = call_op("check", hosts[0], params)
    ch227 = call_op("check", hosts[1], params)
    assert ch229 == ch227, ("cross-host decision mismatch", ch229, ch227)
    if not apply:
        return {"applied": False, "check": ch229, "priorSchools": snap["baseSchools"],
                "noChange": not bool(ch229["changed"])}
    if not ch229["changed"]:
        # Projection already equals active site rows; do not re-issue same version seal.
        return {"applied": True, "noChange": True, "version": ch229["version"],
                "approval": ch229["approval"], "batch": None, "commit": None, "result": None}

    issued = call_op("issue", hosts[0], params, version=ch229["version"], approval=ch229["approval"])
    call_op("ship", hosts[0], params, issued=issued)
    after = call_op("install", hosts[1], params, anchor=params["anchor"], issued=issued, changed=ch229["changed"])
    fin = pub_verified_step("finish", hosts[0], params, issued=issued, after=after, changed=ch229["changed"])
    pub = pub_verified_step("publish", hosts[1], params, issued=issued, after=after, changed=ch229["changed"],
                            result=fin["result"], commit=fin["commit"])
    return {"applied": True, "version": issued["version"], "approval": issued["approval"],
            "batch": issued["batch"], "commit": fin["commit"], "result": fin["result"], "publish": pub}


def row_from_prepared(prepared_json_path, readback=None):
    """Load 229 prepared JSON (path or dict) into publication row {agent, media, readback}."""
    p = prepared_json_path if isinstance(prepared_json_path, dict) else (
        json.loads(Path(prepared_json_path).read_text(encoding="utf-8"))
        if Path(prepared_json_path).is_file() else prepared_json_path)
    rb = readback or p["sprite"]
    return media_mod.build_photo_row(
        p["schoolQid"], p["agentPeople"], p["media"], rb,
    )
