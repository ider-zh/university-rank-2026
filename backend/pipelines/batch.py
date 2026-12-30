"""Run one offline job. A batch key names one immutable input partition and attempt."""
import argparse
from pathlib import Path
import subprocess
import sys
import threading
import time

from backend.pipelines.outbox import enqueue
from backend.status.metrics import event

JOBS = {
    "download": ("wikidata", "backend.pipelines.wikidata.download"),
    "taxonomy": ("graph", "backend.pipelines.graph.prepare_seed_graph"),
    "names": ("graph", "backend.pipelines.graph.prepare_seed_names"),
    "master": ("graph", "backend.pipelines.graph.master"),
    "project": ("graph", "backend.pipelines.graph.project"),
    "pool": ("graph", "backend.pipelines.graph.pool"),
    "rerank": ("ranking", "backend.ranking.rerank"),
    "universe": ("graph", "backend.pipelines.graph.universe"),
    "scores": ("ranking", "backend.ranking.scoring"),
    "replay": ("ranking", "backend.ranking.rosters.replay"),
    "rosters": ("ranking", "backend.ranking.rosters.build"),
    "university-seeds": ("ranking", "backend.ranking.rosters.wikidata"),
    "catalog": ("publication", "backend.pipelines.publication.export_catalog"),
    "site": ("publication", "backend.pipelines.publication.site"),
    "assets": ("publication", "publication/stage-assets.mjs"),
}


def run(job, batch, args):
    module, target = JOBS[job]
    command = (["node", str(Path(__file__).parent / target)] if target.endswith(".mjs")
               else [sys.executable, "-B", "-m", target])
    if "-h" in args or "--help" in args:
        return subprocess.call(command + args)
    key = f"{job}:{batch}"
    done = threading.Event()

    def beat(active):
        now = int(time.time())
        enqueue(event(module, "heartbeat", f"{key}:{now // 30}:{active}",
                      at=now, active=active, backlog=0))

    def heartbeat():
        while not done.wait(30):
            beat(1)

    beat(1)
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    ok = False
    try:
        code = subprocess.call(command + args)
        ok = code == 0
        if ok and job in {"project", "pool", "rerank", "universe", "rosters", "university-seeds",
                          "catalog", "assets", "site"}:
            enqueue(event(module, "output", key, action="added", count=1))
        return code
    finally:
        done.set()
        thread.join()
        enqueue(event(module, "task", key, ok=ok))
        beat(0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=JOBS)
    parser.add_argument("batch")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    sys.exit(run(**vars(parser.parse_args())))
