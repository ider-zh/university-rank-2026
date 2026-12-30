import os
from contextlib import contextmanager
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def direct(path):
    path = Path(path).absolute()
    require(path.resolve() == path, f"indirect path: {path}")
    return path


def mode(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true")
    group.add_argument("--dry-run", action="store_true")


@contextmanager
def environment(**values):
    old = {k: os.getenv(k) for k in values}
    try:
        os.environ.update({k: str(v) for k, v in values.items()})
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
