"""Task registry and aggregated output derivation for the gaokao module.

Maps the existing gaokao build/audit scripts to named tasks so the runner can
execute them and emit ``task`` events. Batch output is derived in aggregated
form (one event per Beijing day / batch / partition / action with a ``count``),
never row-by-row. The reporting channel itself never sends anything unless
explicitly enabled (see ``status.shipping_enabled``).
"""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
for p in (str(ROOT), str(ROOT / "backend/pipelines/admissions")):
    if p not in sys.path:
        sys.path.insert(0, p)

# Immutable import batch id from backend/pipelines/admissions/gaokao/build-2025.mjs.
BATCH = "gaokao-cn-20261219"

# name, batch, script (relative to repo root). `layer-coverage` is a read-only
# audit of the published 2025/2026 datasets and is safe to run in place.
GAOKAO_TASKS = [
    ("layer-coverage", BATCH, "backend/pipelines/admissions/gaokao/layer-coverage.mjs"),
    ("build-2025", BATCH, "backend/pipelines/admissions/gaokao/build-2025.mjs"),
    ("build-lines", BATCH, "backend/pipelines/admissions/gaokao/build-lines.mjs"),
    ("group-audit", BATCH, "backend/pipelines/admissions/gaokao/group-audit.mjs"),
    ("verify-lines", BATCH, "backend/pipelines/admissions/gaokao/verify-lines.mjs"),
]


def task_command(script):
    """Subprocess argv for a registry script, using the running interpreter."""
    return ["node", str(ROOT / script)]


def build_tasks(specs=None):
    """Build ``runner.Task`` objects from ``GAOKAO_TASKS`` (or a subset)."""
    from gaokao import runner

    specs = specs or GAOKAO_TASKS
    return [runner.Task(name, batch, command=task_command(script))
            for name, batch, script in specs]


def real_task():
    """The single read-only task used for the production real-event test."""
    from gaokao import runner

    return runner.Task("layer-coverage", BATCH,
                       command=task_command("backend/pipelines/admissions/gaokao/layer-coverage.mjs"))


def bulk_changes(count, commit_s, action="added", prefix="gaokao-row"):
    """Deterministic synthetic change rows for offline aggregation demos.

    Each row has a stable record id, a change version, an action and a commit
    second. Production callers substitute real records; this helper only feeds
    ``aggregate_outputs`` so the aggregation contract can be exercised offline.
    """
    return [{"record_id": f"{prefix}-{i}", "version": 1, "action": action,
             "at": commit_s} for i in range(count)]


def mixed_changes(commit_s):
    """A partition with both added and updated rows for offline demos."""
    rows = bulk_changes(3, commit_s, action="added", prefix="gaokao-add")
    rows += bulk_changes(2, commit_s, action="updated", prefix="gaokao-upd")
    # a replayed row (same record id + version) must not be counted twice
    rows.append(dict(rows[0]))
    return rows


def bulk_outputs(commit_s=None, count=17496, batch=BATCH, partition="all"):
    """A single-day single-partition all-added import collapses to one event."""
    from gaokao import status

    commit_s = int(time.time()) if commit_s is None else int(commit_s)
    return status.aggregate_outputs(bulk_changes(count, commit_s), batch,
                                   partition, commit_s=commit_s)


def mixed_outputs(commit_s=None, batch=BATCH, partition="all"):
    """A mixed added/updated partition emits one added and one updated event."""
    from gaokao import status

    commit_s = int(time.time()) if commit_s is None else int(commit_s)
    return status.aggregate_outputs(mixed_changes(commit_s), batch,
                                   partition, commit_s=commit_s)


def main(argv=None):
    """Offline dry-run demonstration; never runs real tasks or sends events.

    Usage: python backend/pipelines/admissions/gaokao/tasks.py [--dry-run-path FILE]
    """
    import argparse

    from gaokao import runner, status

    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run-path", default=None,
                    help="write dry-run JSON lines here instead of stdout")
    args = ap.parse_args(argv)

    reporter = status.Reporter(dry_run_path=args.dry_run_path, min_interval=0.0)
    r = runner.Runner(reporter, heartbeat_interval=1)

    def fake_coverage():
        time.sleep(1.2)  # long enough for one heartbeat to fire
        return True

    def fake_verify():
        return False  # demonstrate a failing task event

    tasks = [
        runner.Task("layer-coverage", BATCH, func=fake_coverage),
        runner.Task("verify-lines", BATCH, func=fake_verify),
    ]

    def outputs_for(task):
        if task.name == "layer-coverage":
            # bulk import (partition "all") and incremental updates use
            # mutually exclusive partitions, hence distinct stable ids.
            return bulk_outputs() + mixed_outputs(partition="incremental")
        return []

    r.run(tasks, outputs_for=outputs_for)
    reporter.wait_idle()
    return 0


if __name__ == "__main__":
    sys.exit(main())
