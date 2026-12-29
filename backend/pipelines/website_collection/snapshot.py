"""Project only roster properties from the local, pinned Wikidata dump."""

import gzip
import os
import subprocess
import sys

from collect import PROJECT, PROPS, ROOT, UA, Path, encode, json, put, roster, utc

DIGEST = "c76f881c07bfdfc964e8cc259fa9a420753a6866e7220d30feecf866995f1777"
def entities(index, wanted, props):
    import polars as pl

    status = json.loads((index / "status.json").read_bytes())
    if not status["scan_complete"] or status["status"] != "complete":
        raise ValueError("Incomplete snapshot")
    files = sorted(index.glob("batches/part-*/entities/*.parquet"))
    if len(files) < status["completed_batches"]:
        raise ValueError("Missing entity partitions")
    for file in files:
        frame = pl.scan_parquet(file).filter(pl.col("entity_id").is_in(sorted(wanted))).collect()
        for row in frame.iter_rows(named=True):
            entity = json.loads(row["raw_json"])
            if entity["id"] != row["entity_id"]:
                raise ValueError("Mismatched entity")
            yield dict(id=entity["id"], lastrevid=row["lastrevid"], modified=row["modified"],
                       entity_sha256=row["entity_sha256"], part=file.parent.parent.name,
                       claims={k: v for k, v in entity.get("claims", {}).items() if k in props},
                       redirect=entity.get("redirect"))


def universe(cache):
    sys.path.insert(0, str(PROJECT / "backend/pipelines/news/discovery"))
    import publish_roster

    path = cache / "roster.json"
    if not path.exists():
        obj = publish_roster.build(ROOT, publish_roster.screen("20251201")["news"])
        put(path, publish_roster.encode(obj))
    data = json.loads(path.read_bytes())
    publish_roster.validate(data)
    ids = [r["id"] for r in data["universities"]]
    if ids[:1000] != list(roster()) or publish_roster.digest(sorted(ids)) != DIGEST:
        raise ValueError("Unexpected cohort")
    return data["universities"]


def snapshot(cache):
    ids = [r["id"] for r in universe(cache)]
    seen = {}
    props = set(PROPS) | {"P856", "P31", "P576", "P1366"}
    for row in entities(Path(os.environ["UNIRANK_WIKIDATA"]), set(ids), props):
        q = row["id"]
        if q in seen:
            raise ValueError("Duplicate entity")
        seen[q] = dict(entity=row, captured_at=utc(), snapshot="20261207")
    put(cache / "wd.json.gz", gzip.compress(encode(seen), 1))
    missing = sorted(set(ids) - set(seen))
    print(len(seen), "entities. Missing", missing)
    if missing:
        if len(missing) > 50:
            raise ValueError("Unexpected gap in pinned index")
        response = subprocess.run(
            [
                "curl",
                "-q",
                "--fail",
                "--max-time",
                "35",
                "-sS",
                "-G",
                "https://www.wikidata.org/w/api.php",
                "-A",
                UA,
                "--data-urlencode",
                "action=wbgetentities",
                "--data-urlencode",
                "ids=" + "|".join(missing),
                "--data-urlencode",
                "props=claims|info",
                "--data-urlencode",
                "format=json",
            ],
            check=True,
            stdout=subprocess.PIPE,
        )
        if set(json.loads(response.stdout)["entities"]) != set(missing):
            raise ValueError("Incomplete redirect response")
        put(cache / "missing.json", response.stdout)


if __name__ == "__main__":
    snapshot(Path(sys.argv[1]))
