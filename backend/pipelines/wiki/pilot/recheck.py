"""Read-only recheck, excluding status emission. Outputs go to a temporary directory."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from backend.pipelines.wiki.live.verify import no_network
from backend.pipelines.wiki.pilot.audit import audit, require, read
from backend.pipelines.wiki.pilot.verify import tags
from backend.pipelines.wiki.cli import snapshot
from backend.pipelines.wiki.validate import read_jsonl, validate_output


def recheck():
    sys.addaudithook(no_network)
    require(validate_output("run")["ok"], "invalid business output")
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        replay = stage/"replay"
        # Run on a read-only cache, never alter the sealed source manifest.
        from backend.pipelines.wiki.adapters import Replay220Adapter, ModelExtractionAdapter
        from backend.pipelines.wiki.pipeline import run_pipeline
        import shutil
        source = Path("run/cache")
        shutil.copytree(source, replay/"cache")
        batch = json.loads(read("input.json"))
        result = run_pipeline(batch, Replay220Adapter(source), ModelExtractionAdapter(source, replay=True),
                              replay, replay=True, resume=False)
        require(result["validation_ok"] and snapshot(replay) == snapshot("run"), "business replay")
        tags(replay, stage)
        for name in ("tag-records.jsonl", "tag-report.json", "tag-query.json"):
            require(read(stage/name) == read(Path("result")/name), "tag replay")
        audit(batch, replay, read_jsonl(stage/"tag-records.jsonl"), stage)
        require(read(stage/"bindings.json") == read("result/bindings.json"), "binding replay")
        previous = Path("../five-v1")
        if previous.exists():
            require(validate_output(previous/"accept")["ok"], "invalid five-school baseline")
            audit(json.loads(read(previous/"live/input.json")), previous/"accept",
                  read_jsonl(previous/"labels/tag-records.jsonl"), stage/"five", historical=True)
            require(read(stage/"five/bindings.json") == read("result/five/bindings.json"), "historical bindings")
    print("OK: offline replay, record and evidence bindings")


if __name__ == "__main__":
    recheck()
