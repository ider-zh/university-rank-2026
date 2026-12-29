"""Task registry and aggregated output derivation for the pipeline module.

Maps the existing batch scripts (item 105 IPEDS, and item 98 update) to named
tasks so the unified runner can execute them and emit ``task``/``output``
events.  Output is reported in aggregated form (one event per
day/batch/partition/action with a ``count``), never row-by-row.

Downloads hit the public NCES endpoint, so ``download`` is excluded from any
offline demo run; the runner itself never sends anything unless explicitly
enabled (see status.py).
"""

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
for p in (str(ROOT), str(ROOT / "backend/pipelines/education")):
    if p not in sys.path:
        sys.path.insert(0, p)

IPEDS = "us-edu-item105-ipeds"
UPDATE = "us-edu-20261102"
ADMISSIONS = "us-edu-admissions-20261102"

# name, batch, script (relative to repo root). Order matters for a real run.
PIPELINE_TASKS = [
    ("download", IPEDS, "backend/pipelines/education/us_edu_ipeds_download.py"),
    ("import", IPEDS, "backend/pipelines/education/us_edu_ipeds_import.py"),
    ("reconcile", IPEDS, "backend/pipelines/education/us_edu_ipeds_reconcile.py"),
    ("validate", IPEDS, "backend/pipelines/education/us_edu_ipeds_validate.py"),
    ("import", UPDATE, "backend/pipelines/education/us_edu_update_import.py"),
    ("validate", UPDATE, "backend/pipelines/education/us_edu_update_validate.py"),
    ("download", ADMISSIONS, "backend/pipelines/education/us_edu_admissions_download.py"),
    ("import", ADMISSIONS, "backend/pipelines/education/us_edu_admissions_import.py"),
    ("reconcile", ADMISSIONS, "backend/pipelines/education/us_edu_admissions_reconcile.py"),
    ("validate", ADMISSIONS, "backend/pipelines/education/us_edu_admissions_validate.py"),
]


def task_command(script):
    """Subprocess argv for a registry script, using the running interpreter."""
    return [sys.executable, str(ROOT / script)]


def build_tasks(specs=None):
    """Build ``runner.Task`` objects from ``PIPELINE_TASKS`` (or a subset)."""
    from pipeline import runner

    specs = specs or PIPELINE_TASKS
    return [runner.Task(name, batch, command=task_command(script))
            for name, batch, script in specs]


def _generated_outputs(task, batch, commit_s):
    from pipeline import status

    if task.name != "import" or task.batch != batch:
        return []
    root = Path(os.getenv("UNIRANK_DATA_ROOT", ROOT))
    generated = root / "data/updates" / batch / "generated/us-data"
    count = sum(p.is_file() for p in generated.glob("Q*.json"))
    if not count:
        return []
    return [status.aggregated_output(batch, "all", "added", count, commit_s)]


def ipeds_outputs(task, commit_s=None):
    return _generated_outputs(task, IPEDS, commit_s)


def admissions_outputs(task, commit_s=None):
    return _generated_outputs(task, ADMISSIONS, commit_s)


def main(argv=None):
    """Offline dry-run demonstration; never runs the real tasks or sends events.

    Usage: python backend/pipelines/education/pipeline/tasks.py [--dry-run-path FILE]
    """
    import argparse

    from pipeline import runner, status

    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run-path", default=None,
                    help="write dry-run JSON lines here instead of stdout")
    args = ap.parse_args(argv)

    reporter = status.Reporter(dry_run_path=args.dry_run_path, min_interval=0.0)
    r = runner.Runner(reporter, heartbeat_interval=1)

    def fake_import():
        time.sleep(1.2)  # long enough for one heartbeat to fire
        return True

    def fake_validate():
        return False  # demonstrate a failing task event

    tasks = [
        runner.Task("import", IPEDS, func=fake_import),
        runner.Task("validate", IPEDS, func=fake_validate),
    ]
    r.run(tasks, outputs_for=ipeds_outputs)
    reporter.wait_idle()
    return 0


if __name__ == "__main__":
    sys.exit(main())
