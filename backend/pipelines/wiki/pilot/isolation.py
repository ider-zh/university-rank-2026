"""Exercise the exact receiver CLI in an isolated HOME, with no production calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from backend.status import metrics
from backend.pipelines.wiki.pilot.status import wire


def test():
    receiver = Path(metrics.__file__).resolve()
    module = json.loads(receiver.with_name('modules.json').read_text())['wiki']
    assert module["mode"] == "events"
    with tempfile.TemporaryDirectory() as home:
        for result in ("accepted", "duplicate"):
            item = metrics.event("wiki", "task", "isolated/one", at=100, ok=True)
            for flags, expected in [([],result), (["--verify"], "verified")]:
                resp = subprocess.run([sys.executable,str(receiver),*flags], input=wire(item,100),
                                      capture_output=True, env=dict(os.environ, STATUS_DB=str(Path(home)/"events.db"), HOME=home, USERPROFILE=home, PYTHONUTF8="1"))
                assert resp.returncode == 0 and resp.stdout.strip().decode() == expected
                print(module["path"], expected)


if __name__ == "__main__":
    test()
