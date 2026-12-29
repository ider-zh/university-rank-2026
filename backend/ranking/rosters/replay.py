"""Replay membership from independently pinned archives without activating a release."""
import argparse
from datetime import date
import gzip
import io
import json
from pathlib import Path

from .build import board_inputs, read_pin, schedule
from .roster_client import QID, decode, digest, membership, require


def replay(source: Path, universe: Path, plan: Path, catalog: Path, as_of: date):
    lineage = decode(read_pin(source, "source"))
    raw = read_pin(universe, "input")
    rules = decode(read_pin(plan, "plan"))
    require(lineage["input"] == rules["input"] == digest(raw), "mixed lineage")
    ids = set()
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        for line in stream:
            q = json.loads(line)["qid"]
            require(QID.fullmatch(q) and q not in ids, "invalid universe")
            ids.add(q)
    require(len(ids) == lineage["main"] + lineage["medical"], "universe size")
    history = [entry for entry in schedule(rules, ids) if entry[0] <= as_of.isoformat()]
    require(history, "date predates lifecycle plan")
    effective, seeds, blocked = history[-1]
    board, ranked, _ = board_inputs(catalog, lambda *_: None)
    decisions = {q: (stamp, action, reason) for q, stamp, action, reason in
                 sorted(rules["rows"], key=lambda row: row[1]) if stamp <= effective}
    return dict(asOf=as_of.isoformat(), universe=dict(count=len(ids), qidDigest=membership(ids)),
                seeds=dict(count=len(seeds), effective=effective, qidDigest=membership(seeds), blocked=blocked),
                ranked=board, intersection=len(seeds & ranked),
                rankedOutsideSeeds={q: decisions.get(q) for q in sorted(ranked - seeds)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "universe", "plan", "catalog"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    print(json.dumps(replay(**vars(parser.parse_args())), sort_keys=True))
