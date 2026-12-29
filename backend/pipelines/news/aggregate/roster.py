"""Read the approved aggregate roster from one verified release."""
import os
from pathlib import Path
import sys

from backend.ranking.rosters.roster_client import read_bundle, verified


if __name__ == "__main__":
    bundle = read_bundle(Path(os.environ["UNIRANK_ROSTER_ROOT"]))
    sys.stdout.buffer.write(verified(bundle, "inputs/published.json"))
