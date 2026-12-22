"""Build from the same screened ranking input, validate offline, install privately."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = ROOT / "backend/news/data"


def read(path):
    return json.loads(path.read_bytes())


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def digest(ids):
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()


def build(root, news):
    release = read(root / "src/data/catalog.json")["release"]
    if not re.fullmatch(r"catalog-\d{8}T\d{6}Z", release):
        raise ValueError("Invalid release")
    folder = root / "public/data" / release
    manifest = read(folder / "manifest.json")
    ranking = read(folder / "ranking.json")
    audit = read(root / "reports" / release / "quality.json")
    selection = manifest["selection"]
    if (any(data["release"] != release for data in [manifest, ranking, audit])
            or audit["selection"] != selection or news["ruleVersion"] != selection["ruleVersion"]
            or news["sourceSnapshot"] != manifest["sourceSnapshot"] or news["sourceSnapshot"] != audit["sourceSnapshot"]):
        raise ValueError("Mismatched release, snapshot or admission policy")
    passed = {r["id"] for r in audit["admissionDecisions"] if r["status"] == "eligible"}
    passed.difference_update(r["id"] for r in audit["qualityFailures"])
    rows = news["universities"]
    ids = [r["id"] for r in rows]
    top = [r["id"] for r in ranking["universities"]]
    if (not top or len(top) != manifest["universityCount"] or len(top) != min(len(rows), selection["limit"])
            or top != audit["selectedIds"] or ids[:len(top)] != top or set(ids) != passed
            or len(ids) != len(passed) or len(ids) != selection["qualityPassedCount"]):
        raise ValueError("Incomplete or inconsistent news roster")
    for row in rows:
        url = urlsplit(row["website"])
        if (not re.fullmatch(r"Q[1-9]\d*", row["id"]) or not re.fullmatch(r"[A-Z]{2}", row["countryCode"])
                or not all(row["names"][lang].strip() for lang in ["en", "zh"])
                or url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password):
            raise ValueError("Invalid identity " + row["id"])
    # Preserve the published display names after staging normalization.
    for private, public in zip(rows, ranking["universities"]):
        private["names"] = public["names"]
    payload = {**news, "release":release, "schemaVersion":1, "qualityPassedCount":len(ids),
               "topCount":len(top), "topDigest":digest(top), "qidDigest":digest(sorted(ids))}
    return {**payload, "sha256": hashlib.sha256(encode(payload)).hexdigest()}


def install(root, data):
    # Validate the bytes received over SSH again before touching either live file.
    payload = dict(data)
    checksum = payload.pop("sha256")
    ids = [r["id"] for r in payload["universities"]]
    if (not ids or len(set(ids)) != len(ids) or len(ids) != payload["qualityPassedCount"]
            or not 0 < payload["topCount"] <= len(ids) or not re.fullmatch(r"catalog-\d{8}T\d{6}Z", payload["release"])
            or digest(sorted(ids)) != payload["qidDigest"] or digest(ids[:payload["topCount"]]) != payload["topDigest"]
            or payload["ruleVersion"] != "higher-education-v2" or payload["schemaVersion"] != 1
            or checksum != hashlib.sha256(encode(payload)).hexdigest()):
        raise ValueError("Invalid roster payload")
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (root / ".roster.lock").open("a") as lock:
        if os.name == "posix":
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        replace_roster(root, data)


def replace_roster(root, data):
    path = root / "roster.json"
    backup = root / "roster.previous.json"
    def atomic(target, raw):
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
            tmp.write(raw)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, target)
    for prior_path in (path, backup):
        if not prior_path.exists():
            continue
        old = prior_path.read_bytes()
        try:
            prior = json.loads(old)
            checksum = prior.pop("sha256")
            valid = checksum == hashlib.sha256(encode(prior)).hexdigest()
        except (ValueError, KeyError, TypeError, AttributeError):
            valid = False
        if valid:
            if old == encode(data):
                if prior_path == path:
                    return
                break
            if prior["release"] >= data["release"]:
                raise ValueError("Older or conflicting roster")
            if prior_path == path:
                atomic(backup, old)
            break
    if not backup.exists():
        atomic(backup, encode(data))
    atomic(path, encode(data))


def publish(data, directory=DEFAULT_DIR, sync=False):
    install(directory, data)
    if sync:
        subprocess.run(["ssh", "-oBatchMode=yes", "192.168.1.227",
                        "cd ~/project/unirank-news && python3 scripts/news/publish_roster.py --receive"],
                       input=encode(data), check=True, timeout=60)
    print(data["release"], data["qualityPassedCount"], data["qidDigest"], "synced" if sync else "local")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sync-227", action="store_true")
    parser.add_argument("--receive", action="store_true")
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()
    if args.receive:
        install(args.directory, json.load(sys.stdin.buffer))
        return
    source = b"\n".join((ROOT / "scripts" / name).read_bytes() for name in [
        "infobox_normalize.py", "institution_eligibility.py", "remote_catalog.py"])
    result = subprocess.run(["ssh", "-oBatchMode=yes", "192.168.1.229",
        "cd ~/workspace/UniDataPipeline && .venv/bin/python - --news-only"],
        input=source, stdout=subprocess.PIPE, check=True, timeout=600)
    publish(build(ROOT, json.loads(result.stdout)), args.directory, args.sync_227)


if __name__ == "__main__":
    main()
