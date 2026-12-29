"""Unified runner for the gaokao module's batch tasks (v1).

Wraps logical gaokao tasks (build / audit / verify) so each completion emits
one ``task`` event and each batch output emits aggregated ``output`` events.
A background thread emits a ``heartbeat`` every 30 seconds with the current
active/backlog counts, independent of task completion.

Reporting is best-effort: a failed ship never changes a task's result. The
channel stays in dry-run until explicitly enabled (see ``status.shipping_enabled``).
"""

import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
for p in (str(ROOT), str(ROOT / "backend/pipelines/admissions")):
    if p not in sys.path:
        sys.path.insert(0, p)

from gaokao import status  # noqa: E402

MODULE = status.MODULE
HEARTBEAT_INTERVAL = 30  # seconds


class Task:
    """One gaokao step.

    Either ``command`` (list of argv run as a subprocess) or ``func`` (a
    callable run in-process, used by tests/demos) is required.
    """

    def __init__(self, name, batch, command=None, func=None):
        self.name = name
        self.batch = batch
        self.command = command
        self.func = func

    @property
    def stable_id(self):
        return f"{self.batch}:{self.name}"

    def run(self):
        if self.func is not None:
            return self.func()
        proc = subprocess.run(
            self.command, cwd=str(ROOT),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        print(proc.stdout.strip())  # command result is public aggregate data only
        return proc.returncode == 0


class Runner:
    """Runs tasks in order, emitting heartbeat/task/output events."""

    def __init__(self, reporter, heartbeat_interval=HEARTBEAT_INTERVAL):
        self.reporter = reporter
        self.interval = heartbeat_interval
        self._lock = threading.Lock()
        self._active = 0
        self._backlog = 0
        self._stop = threading.Event()
        self._thread = None
        self.results = []

    def _set(self, active, backlog):
        with self._lock:
            self._active = active
            self._backlog = backlog

    def _snapshot(self):
        with self._lock:
            return self._active, self._backlog

    def _safe_send(self, item, priority=status.PRIO_NORMAL):
        try:
            self.reporter.send(item, priority=priority)
        except Exception:
            # best-effort reporting; never changes a task's outcome
            pass

    def _heartbeat(self):
        while not self._stop.wait(self.interval):
            active, backlog = self._snapshot()
            self._safe_send(status.heartbeat_event(active=active, backlog=backlog),
                            priority=status.PRIO_HEARTBEAT)

    def start_heartbeat(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._heartbeat, daemon=True)
            self._thread.start()

    def stop_heartbeat(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.interval + 1)
            self._thread = None

    def run(self, tasks, outputs_for=None):
        """Run ``tasks`` in order.

        ``outputs_for(task)`` may return a list of ready-to-send output event
        dicts for the records that task produced (aggregated, one per
        day/batch/partition/action).
        """
        backlog = len(tasks)
        self._set(0, backlog)
        self.start_heartbeat()
        # one heartbeat at start so even a fast task reports its state
        self._safe_send(status.heartbeat_event(active=0, backlog=backlog),
                        priority=status.PRIO_HEARTBEAT)
        try:
            for task in tasks:
                backlog -= 1
                self._set(1, backlog)
                ok = bool(task.run())
                completed_s = int(time.time())
                self._safe_send(status.task_event(task.batch, task.name, ok, at=completed_s))
                if outputs_for:
                    for ev in outputs_for(task):
                        self._safe_send(ev)
                self.results.append({"task": task.stable_id, "ok": ok})
                self._set(0, backlog)
        finally:
            self.stop_heartbeat()
        return self.results
