"""Local status reporter for priority-ordered dry runs and durable event delivery."""
import heapq
import json
import os
import threading
import time

from backend.pipelines import outbox

MAX_BYTES = 1024


class Reporter:
    def __init__(self, module, dry_run_path=None, min_interval=None,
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
        if len(data.encode("utf-8")) + 1 > MAX_BYTES:
            raise ValueError("event exceeds 1024 bytes")
        return data

    def send(self, item, priority=1):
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
                if outbox.enabled():
                    try:
                        self.shipped_data.append(data)
                        if not outbox.enqueue(json.loads(data)):
                            raise ValueError("Status enqueue failed")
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
