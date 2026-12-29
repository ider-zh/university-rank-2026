"""Store status-v1 events locally until the exchange receiver acknowledges their bytes."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from backend.status.metrics import validate


def enabled() -> bool:
    return os.getenv("STATUS_ENABLED") == "1" and bool(os.getenv("STATUS_OUTBOX"))


def matches(path: Path, item: dict) -> bool:
    previous = json.loads(path.read_bytes())
    return isinstance(previous, dict) and previous == {**item, "at": previous.get("at")}


def reconcile(root: Path, pending: Path) -> bool:
    receipt = root / "ack" / pending.name
    if not receipt.is_file():
        return False
    ack = json.loads(receipt.read_bytes())
    if (receipt.is_symlink() or pending.is_symlink()
            or ack["status"] not in ("accepted", "duplicate")
            or ack["sha256"] != hashlib.sha256(pending.read_bytes()).hexdigest()):
        raise ValueError("Invalid status receipt")
    (root / "sent").mkdir(mode=0o700, exist_ok=True)
    sent = root / "sent" / pending.name
    try:
        os.link(pending, sent)
    except FileExistsError:
        if sent.read_bytes() != pending.read_bytes():
            raise ValueError("Conflicting archived metric")
    pending.unlink()
    return True


def enqueue(item: dict) -> bool:
    if not enabled():
        return False
    try:
        validate(item, int(time.time()))
        raw = (json.dumps(item, separators=(",", ":")) + "\n").encode()
        if len(raw) > 1024:
            raise ValueError("Oversized metric")
        root = Path(os.environ["STATUS_OUTBOX"])
        folder = root / "pending"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = "{module}.{kind}.{id}.json".format(**item)
        path = folder / name
        sent = root / "sent" / name
        if sent.exists():
            return matches(sent, item)
        if not path.exists():
            tmp = tempfile.NamedTemporaryFile(dir=root, delete=False)
            try:
                with tmp:
                    tmp.write(raw)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                try:
                    os.link(tmp.name, path)
                except FileExistsError:
                    pass
            finally:
                Path(tmp.name).unlink()
        if not matches(path, item):
            return False
        reconcile(root, path)
        return True
    except (OSError, KeyError, ValueError, TypeError):
        return False


if __name__ == "__main__":
    directory = Path(os.environ["STATUS_OUTBOX"])
    for file in (directory / "pending").glob("*.json"):
        if (directory / "ack" / file.name).exists():
            reconcile(directory, file)
