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
    return assemble(release, manifest, ranking, audit, news)


def assemble(release, manifest, ranking, audit, news):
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
    # Preserve the published display names after staging normalization.
    for private, public in zip(rows, ranking["universities"]):
        private["names"] = public["names"]
    payload = {**news, "release":release, "schemaVersion":1, "qualityPassedCount":len(ids),
               "topCount":len(top), "topDigest":digest(top), "qidDigest":digest(sorted(ids))}
    data = {**payload, "sha256": hashlib.sha256(encode(payload)).hexdigest()}
    validate(data)
    return data


def validate(data):
    payload = dict(data)
    checksum = payload.pop("sha256")
    ids = [r["id"] for r in payload["universities"]]
    if (not ids or len(set(ids)) != len(ids) or len(ids) != payload["qualityPassedCount"]
            or not 0 < payload["topCount"] <= len(ids) or not re.fullmatch(r"catalog-\d{8}T\d{6}Z", payload["release"])
            or digest(sorted(ids)) != payload["qidDigest"] or digest(ids[:payload["topCount"]]) != payload["topDigest"]
            or not re.fullmatch(r"[0-9]{8}",payload["sourceSnapshot"])
            or payload["ruleVersion"] != "higher-education-v2" or payload["schemaVersion"] != 1
            or checksum != hashlib.sha256(encode(payload)).hexdigest()):
        raise ValueError("Invalid roster payload")
    for row in payload["universities"]:
        url = urlsplit(row["website"])
        if (not re.fullmatch(r"Q[1-9][0-9]*", row["id"]) or not re.fullmatch(r"[A-Z]{2}", row["countryCode"])
                or not all(row["names"][lang].strip() for lang in ["en", "zh"])
                or url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password):
            raise ValueError("Invalid identity")


def install(root, data):
    # Validate the bytes received over SSH again before touching either live file.
    validate(data)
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
            validate(prior)
            valid = True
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


def publish(data, directory=DEFAULT_DIR):
    install(directory, data)
    print(data["release"], data["qualityPassedCount"], data["qidDigest"], "local")


def screen(snapshot):
    if not re.fullmatch(r"[0-9]{8}", snapshot):
        raise ValueError("Invalid source snapshot")
    source = b"\n".join((ROOT / "scripts" / name).read_bytes() for name in [
        "infobox_normalize.py", "institution_eligibility.py", "remote_catalog.py"])
    result = subprocess.run(["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oUpdateHostKeys=no",
        "-oConnectTimeout=10", "192.168.1.229",
        "cd ~/workspace/UniDataPipeline && .venv/bin/python -B - --news-only " + snapshot],
        input=source, stdout=subprocess.PIPE, check=True, timeout=600)
    return json.loads(result.stdout)


def receipt(directory):
    path = directory / "roster.json"
    if not path.exists():
        return None
    try:
        data = read(path)
        validate(data)
    except (ValueError, KeyError, TypeError, AttributeError):
        print("Invalid current roster, requesting a verified replacement",file=sys.stderr)
        return None
    return {k:data[k] for k in ("release","sha256","qualityPassedCount","qidDigest")}


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--receive", action="store_true")
    mode.add_argument("--current", action="store_true")
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()
    if args.receive or args.current:
        if args.receive:
            install(args.directory, json.load(sys.stdin.buffer))
        print(json.dumps(receipt(args.directory)))
        return
    release = read(ROOT / "src/data/catalog.json")["release"]
    if not re.fullmatch(r"catalog-\d{8}T\d{6}Z", release):
        raise ValueError("Invalid release")
    manifest = read(ROOT / "public/data" / release / "manifest.json")
    publish(build(ROOT, screen(manifest["sourceSnapshot"])["news"]), args.directory)


if __name__ == "__main__":
    main()
