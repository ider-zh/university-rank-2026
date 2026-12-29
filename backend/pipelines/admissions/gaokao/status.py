"""Domain events for the shared local status spool."""

import datetime
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.status.metrics import event  # noqa: E402  (shared v1 adapter)

MODULE = "gaokao"
MAX_BYTES = 1024

_UTC8 = datetime.timezone(datetime.timedelta(hours=8))

# send priority (lower goes first); heartbeat is time-sensitive (120s expiry).
PRIO_HEARTBEAT = 0
PRIO_NORMAL = 1


from backend.pipelines.outbox import enabled as shipping_enabled
from backend.pipelines import reporter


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
    """Heartbeat: stable id is the sampled second (expires after 120s)."""
    now = int(time.time()) if now is None else int(now)
    return event(MODULE, "heartbeat", now, at=now, active=active, backlog=backlog)


def task_event(batch, name, ok, at=None):
    """Task final result: stable id is the batch + task combination."""
    return event(MODULE, "task", f"{batch}:{name}", at=at, ok=ok)


def output_event(change_id, action, at=None, count=None):
    """One output write. ``change_id`` is already the stable id.

    Aggregated form uses ``day:batch:partition:action`` and carries an explicit
    ``count`` (deduped changed rows in the partition, 1..1000000). Per-record
    form uses ``record_id:version`` and omits ``count`` (defaults to one row).
    """
    values = {"action": action}
    if count is not None:
        values["count"] = count
    return event(MODULE, "output", change_id, at=at, **values)


def record_output(record_id, version, action, at=None):
    """Per-record output: stable id is stable record id + change version."""
    return output_event(f"{record_id}:{version}", action, at=at)


def aggregated_output(batch, partition, action, count, commit_s=None):
    """Aggregated output event for one batch partition.

    stable id = ``<beijing-day>:<batch>:<partition>:<action>``; ``at`` is the
    commit second so day and at can never disagree on a cross-day split.
    """
    commit_s = int(time.time()) if commit_s is None else int(commit_s)
    day = beijing_day(commit_s)
    return output_event(f"{day}:{batch}:{partition}:{action}", action,
                        at=commit_s, count=count)


def aggregate_outputs(changes, batch, partition, commit_s=None):
    """Derive aggregated output events from a batch of logical changes.

    ``changes`` is an iterable of mappings: ``record_id`` (stable business key),
    ``version`` (change version), ``action`` (``added``/``updated``) and ``at``
    (commit Unix second). Rows are deduplicated by ``(record_id, version)`` and
    grouped by ``(Beijing day, action)``. One event is emitted per group with
    ``count`` equal to the number of deduplicated changed rows. Empty input
    yields no event; a cross-day batch is split into separate stable ids;
    replaying the same batch reuses the same ids without double counting.
    """
    seen = set()
    groups = {}
    for ch in changes:
        action = ch.get("action")
        if action not in ("added", "updated"):
            continue
        rid, ver, at = ch.get("record_id"), ch.get("version"), ch.get("at")
        if rid is None or ver is None:
            continue
        commit = at if at is not None else commit_s
        if commit is None:
            continue
        key = (rid, ver)
        if key in seen:
            continue
        seen.add(key)
        commit = int(commit)
        groups.setdefault((beijing_day(commit), action), []).append(commit)
    events = []
    for (day, action), commits in sorted(groups.items()):
        # at is the commit second of the group (latest commit in the partition).
        events.append(aggregated_output(batch, partition, action, len(commits),
                                        commit_s=max(commits)))
    return events


def usage_event(call_id, tokens, at=None):
    """Metered model call only; tokens = input + output.

    Gaokao build/audit tasks make no metered model calls, so no caller emits
    this event; it is retained only for a future metered source.
    """
    return event(MODULE, "usage", call_id, at=at, tokens=tokens)

class Reporter(reporter.Reporter):
    def __init__(self, module=MODULE, **kwargs):
        super().__init__(module, **kwargs)
