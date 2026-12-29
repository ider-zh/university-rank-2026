"""Domain events for the shared local status spool."""

import datetime
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.status.metrics import event  # noqa: E402  (shared v1 adapter)

MODULE = "pipeline"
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

class Reporter(reporter.Reporter):
    def __init__(self, module=MODULE, **kwargs):
        super().__init__(module, **kwargs)
