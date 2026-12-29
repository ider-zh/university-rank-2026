"""Run as python -m backend.pipelines.education.pipeline.programs. Local evidence only."""
import argparse
import os
import tempfile
import time
from pathlib import Path

from backend.pipelines.education.pipeline.runner import Runner, Task, status

from .build import publish, validate, write_batch
from .sources import BASE


def batch_id(base):
    return "us-edu-us-program:" + base.name


def execute(base, reporter):
    batch = batch_id(base)
    errors, outputs = [], []
    with tempfile.TemporaryDirectory(dir=base) as scratch:
        stage = Path(scratch) / "generated"
        stage.mkdir()
        result = []

        def guarded(fn):
            def run():
                if errors:
                    return False
                try:
                    fn()
                    return True
                except Exception as exc:
                    errors.append(exc)
                    return False
            return run

        def extract():
            result.extend(write_batch(base, stage))

        def check():
            validate(stage, *result)
            if publish(stage, base / "generated"):
                commit_s = int(time.time())
                for metric, stats in result[2]["metrics"].items():
                    if stats["rows"]:
                        outputs.append(status.aggregated_output(
                            batch, metric, "added", stats["rows"], commit_s))

        tasks = [Task("import", batch, func=guarded(extract)),
                 Task("validate", batch, func=guarded(check))]
        Runner(reporter).run(tasks, outputs_for=lambda task: outputs if task.name == "validate" else [])
        reporter.wait_idle(timeout=30)
        if errors:
            raise errors[0]
        return result[2]["total"], bool(outputs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run-log", type=Path)
    args = parser.parse_args()
    # Do not inherit production shipping configuration on developer machines.
    os.environ["STATUS_ENABLED"] = "0"
    count, added = execute(BASE, status.Reporter(dry_run_path=args.dry_run_log, min_interval=1))
    print(count, "new" if added else "unchanged")
