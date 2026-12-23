"""Pipeline module status reporting (v1).

Wraps the shared adapter ``backend/status/metrics.py`` (3402663) for the
pipeline module (registered in ``backend/status/modules.json`` as
``scripts/pipeline``, mode ``events``, label ``院校数据处理``).

The reporting channel is disabled by default: events go to a local dry-run file
(JSON lines) or stdout.  Shipping to the collector is enabled only when
``STATUS_ENABLED=1`` and ``STATUS_SSH=<trusted alias>`` are both set.  The
sender is serial per module, rate limited to at most one send per second with
exponential backoff on failure, and heartbeats are prioritised over other
events.  ``at`` is checked against the local clock before sending so clock skew
is never shipped to the collector.

Credentials and connection parameters never appear in code, logs, events, test
fixtures or reports.  A failed ship keeps the original event (``at``/``id``)
unchanged so the collector can retry the exact same event.
"""

import datetime
import heapq
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.status.metrics import event  # noqa: E402  (shared v1 adapter)

MODULE = "pipeline"
MAX_BYTES = 1024

_UTC8 = datetime.timezone(datetime.timedelta(hours=8))

# send priority (lower goes first); heartbeat is time-sensitive (120s expiry).
PRIO_HEARTBEAT = 0
PRIO_NORMAL = 1


def _env_flag(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def shipping_enabled():
    """True only when the channel is explicitly turned on and an SSH alias set."""
    return _env_flag("STATUS_ENABLED") and bool(os.environ.get("STATUS_SSH", "").strip())


def beijing_day(at):
    """Beijing (UTC+8) calendar day for a Unix second, as ``YYYY-MM-DD``."""
    return datetime.datetime.fromtimestamp(int(at), tz=_UTC8).date().isoformat()


def at_not_future(at, now=None):
    """True when ``at`` is an integer second in [1, now] (local clock)."""
    now = int(time.time()) if now is None else int(now)
    return isinstance(at, int) and 1 <= at <= now


# -- event builders ---------------------------------------------------------
# ``id`` is computed by the shared adapter as the lowercase SHA-256 of the
# stable id; ``at`` defaults to the current Unix second.

def heartbeat_event(active=0, backlog=0, now=None):
    """Heartbeat: stable id is the sampled second."""
    now = int(time.time()) if now is None else int(now)
    return event(MODULE, "heartbeat", now, at=now, active=active, backlog=backlog)


def task_event(batch, name, ok, at=None):
    """Task final result: stable id is the batch + task combination."""
    return event(MODULE, "task", f"{batch}:{name}", at=at, ok=ok)


def output_event(change_id, action, at=None, count=None):
    """One aggregated output write: stable id is the full change id.

    Aggregated form uses ``day:batch:partition:action`` and always carries an
    explicit ``count`` (deduped changed rows in the partition, 1..1000000).
    """
    values = {"action": action}
    if count is not None:
        values["count"] = count
    return event(MODULE, "output", change_id, at=at, **values)


def aggregated_output(batch, partition, action, count, commit_s=None):
    """Aggregated output event for one batch partition.

    stable id = ``<beijing-day>:<batch>:<partition>:<action>``; ``at`` is the
    commit second so day and at can never disagree on a cross-day split.
    """
    commit_s = int(time.time()) if commit_s is None else int(commit_s)
    day = beijing_day(commit_s)
    return output_event(f"{day}:{batch}:{partition}:{action}", action,
                        at=commit_s, count=count)


def usage_event(call_id, tokens, at=None):
    """Metered model call only; tokens = input + output.

    The pipeline makes no metered model calls, so it never emits usage events.
    """
    return event(MODULE, "usage", call_id, at=at, tokens=tokens)


class Reporter:
    """Serial, rate-limited, priority-ordered event shipper.

    Dry-run (default) appends JSON lines to ``dry_run_path`` when given, else
    prints to stdout.  Shipping uses the trusted SSH stdin channel from the
    contract; heartbeats are dequeued before other events and each send is at
    least ``min_interval`` apart.  Failures double the backoff (up to
    ``max_backoff``) and are reset on the next success.
    """

    def __init__(self, module=MODULE, dry_run_path=None, min_interval=None,
                 max_backoff=60.0):
        self.module = module
        self.dry_run_path = dry_run_path
        if min_interval is None:
            min_interval = float(os.environ.get("STATUS_MIN_INTERVAL", "1.0"))
        self.min_interval = max(0.0, min_interval)
        self.max_backoff = max_backoff
        self._cond = threading.Condition()
        self._queue = []  # (priority, seq, data)
        self._seq = 0
        self._last = 0.0
        self._backoff = 0.0
        self.sent = 0
        self.shipped = 0
        self.errors = 0
        self.shipped_data = []  # exact JSON lines actually shipped (audit)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    @staticmethod
    def _encode(item):
        data = json.dumps(item, separators=(",", ":"), ensure_ascii=True)
        if len(data.encode("utf-8")) > MAX_BYTES:
            raise ValueError("event exceeds 1024 bytes")
        return data

    def send(self, item, priority=PRIO_NORMAL):
        """Enqueue one event.  Raises only for an over-1024-byte event."""
        data = self._encode(item)
        with self._cond:
            self._seq += 1
            heapq.heappush(self._queue, (priority, self._seq, data))
            self._cond.notify()

    def wait_idle(self, timeout=10.0):
        """Block until the queue is drained (used by tests)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._cond:
                if not self._queue:
                    return True
            time.sleep(0.005)
        return False

    def _dry(self, data):
        if self.dry_run_path:
            with open(self.dry_run_path, "a", encoding="utf-8") as fh:
                fh.write(data + "\n")
        else:
            print(data, flush=True)

    def _ssh_command(self, verify=False):
        cmd = ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
               os.environ["STATUS_SSH"],
               "python3 ~/project/unirank-status/metrics.py"]
        if verify:
            cmd[-1] += " --verify"
        return cmd

    def _ship(self, data):
        item = json.loads(data)
        if not at_not_future(item["at"]):
            raise ValueError("event at is in the future")
        subprocess.run(self._ssh_command(), input=data, text=True,
                       timeout=8, check=True)

    def verify(self, item):
        """Send the same JSON with ``--verify`` and return the receiver output.

        Raises if the receiver does not answer ``verified``.
        """
        data = self._encode(item)
        if not at_not_future(item["at"]):
            raise ValueError("event at is in the future")
        proc = subprocess.run(self._ssh_command(verify=True), input=data,
                              text=True, timeout=8, capture_output=True, check=True)
        return proc.stdout.strip()

    def _loop(self):
        while True:
            with self._cond:
                while not self._queue:
                    self._cond.wait()
                interval = self.min_interval + self._backoff
                wait = self._last + interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            with self._cond:
                if not self._queue:
                    continue
                _, _, data = heapq.heappop(self._queue)
                self._last = time.monotonic()
                if shipping_enabled():
                    try:
                        self.shipped_data.append(data)
                        self._ship(data)
                        self.shipped += 1
                        self._backoff = 0.0
                    except Exception:
                        # best-effort: never change a pipeline result; the same
                        # event keeps its original at/id for a collector retry.
                        self.errors += 1
                        self._backoff = min(self.max_backoff,
                                            max(1.0, self._backoff * 2 or 1.0))
                else:
                    self._dry(data)
                self.sent += 1
