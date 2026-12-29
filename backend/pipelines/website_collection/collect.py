"""Bounded offline run of the website collection workflow. No remote writes."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
ROOT = Path(os.getenv("UNIRANK_DATA_ROOT", PROJECT))
SPEC = json.loads((PROJECT / "contracts/website-collection-fields-v1.json").read_bytes())[
    "fields"
]["social_accounts"]["platforms"]
PROPS = {v["wikidata"]: k for k, v in SPEC.items()}
UA = "UniRankResearch/1.0 (https://unirank.net)"
FIRST = ["Q13371", "Q16952", "Q581046"]


def catalog():
    release = json.loads((ROOT / "src/data/catalog.json").read_bytes())["release"]
    if not release.startswith("catalog-") or Path(release).name != release:
        raise ValueError("Invalid release")
    return ROOT / "public/data" / release


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def put(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def encode(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":")).encode()


def roster():
    rows = json.loads((catalog() / "ranking.json").read_bytes())["universities"]
    result = {r["id"]: r for r in rows}
    if len(result) != len(rows) or len(rows) != 1000:
        raise ValueError("Check catalog before changing cohort")
    return result
