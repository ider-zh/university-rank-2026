"""Small standard-library reader shared by Research and the legacy scan.

Pin one release and one Beijing day per invocation. Never infer the roster from
the schools that happened to return data. The approved input and revisions keep
their original identity even if the eligibility stamp changes.
"""
import gzip
import os
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

SHANGHAI = timezone(timedelta(hours=8))
ROOT = Path(os.environ.get("UNIRANK_ROSTER_ROOT", Path.home() / ".local/share/unirank/rosters"))
QID = re.compile(r"Q[1-9][0-9]*")


def require(value, reason):
    if not value:
        raise ValueError("unirank roster: " + reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def membership(ids):
    return digest("\n".join(sorted(ids)).encode("ascii"))


def day_now():
    return datetime.now(SHANGHAI).date().isoformat()


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "duplicate key")
    return obj


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda x: require(False, "non-finite value"))


def read_bundle(root=ROOT, day=None):
    parent = (root / "releases").resolve(strict=True)
    base = (root / "current").resolve(strict=True)
    require(base.parent == parent, "foreign release")
    return _read_release(base, day)


def _read_release(base, day):
    raw = (base / "manifest.json").read_bytes()
    require(base.name == digest(raw), "manifest digest")
    doc = decode(raw)
    require(doc["schema"] == "unirank-rosters-v1", "unsupported format")
    return base, doc, effective_period(doc, day if day is not None else day_now())


def read_seed_bundle(rosters=None, day=None):
    """Only pool consumers opt into the dedicated release or roster root."""
    dedicated = rosters is None and "UNIRANK_SEED_BUNDLE" in os.environ
    if dedicated:
        rosters = os.environ["UNIRANK_SEED_BUNDLE"]
    elif rosters is None:
        rosters = os.environ.get("UNIRANK_ROSTER_ROOT", ROOT)
    require(rosters, "empty seed bundle path")
    path = Path(rosters).expanduser()
    if (path / "manifest.json").is_file():
        bundle = _read_release(path.resolve(strict=True), day)
    else:
        bundle = read_bundle(path, day)
    if dedicated:
        require(bundle[1].get("scope") == "university_seeds", "seed-only release required")
    return bundle


def effective_period(doc, day):
    periods = doc["university_seeds"]
    available = [stamp for stamp in periods if stamp <= day]
    require(available, "no effective revision")
    return periods[max(available)]


def verified(bundle, name):
    base, manifest, _ = bundle
    path = base / name
    require(path.resolve(strict=True).is_relative_to(base) and not path.is_symlink(), "invalid path")
    raw = path.read_bytes()
    require(digest(raw) == manifest["files"][name], "changed input " + name)
    return raw


def seed_records(bundle):
    period = bundle[2]
    selected = {}
    for line in gzip.decompress(verified(bundle, period["file"])).splitlines():
        row = decode(line)
        q = row["qid"]
        require(QID.fullmatch(q) and q not in selected, "duplicate or invalid QID")
        names = row["aliases"]
        require(names and all(isinstance(t, str) and t.strip() == t and t for t in names), "bad aliases")
        selected[q] = row
    require(len(selected) == period["count"] and membership(selected) == period["qidDigest"], "seed set")
    return selected


def seed_catalog(bundle):
    return {q: set(row["aliases"]) for q, row in seed_records(bundle).items()}


def research_catalog(root=None):
    return seed_catalog(read_seed_bundle(root))


def eligible_refresh(items, ranking, root=ROOT):
    """Only the intersection may be refreshed. Never expand this fixed queue."""
    bundle = read_bundle(root)
    period = bundle[2]
    require(digest(Path(ranking).read_bytes()) == bundle[1]["files"]["inputs/approved.json"], "unapproved refresh file")
    wanted = decode(verified(bundle, period["refreshFile"]))
    allowed = set(wanted)
    require(len(wanted) == len(allowed) == period["refreshCount"], "duplicate refresh ID")
    ids = [x.qid for x in items]
    require(len(ids) == len(set(ids)) and membership(ids) == bundle[1]["approvedDigest"], "wrong refresh scope")
    require(allowed == set(ids).intersection(seed_catalog(bundle))
            and membership(allowed) == period["refreshDigest"], "invalid refresh scope")
    return [item for item in items if item.qid in allowed]
