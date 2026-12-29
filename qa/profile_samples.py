"""Read the frozen school-profile QA inputs without depending on another checkout."""
import hashlib
import json
import os
from pathlib import Path

RELEASE = "catalog-20260913T072051Z"


def profile_directories():
    root = Path(os.environ.get("UNIRANK_QA_ROOT", ""))
    if not root.is_absolute():
        raise ValueError("Set UNIRANK_QA_ROOT to the absolute directory of the frozen QA samples")
    return root / "public/school-profiles/v1" / RELEASE, root / "evidence" / RELEASE


def read_pair(qid):
    profiles, evidence = profile_directories()
    raw = (profiles / f"{qid}.json").read_bytes()
    profile = json.loads(raw)
    record = json.loads((evidence / f"{qid}.json").read_bytes())
    if any(item["qid"] != qid or item["release"] != RELEASE for item in (profile, record)):
        raise ValueError(f"Unexpected QA sample version or school: {qid}")
    if record["public_sha256"] != hashlib.sha256(raw).hexdigest():
        raise ValueError(f"Profile differs from frozen evidence: {qid}")
    return profile, record
