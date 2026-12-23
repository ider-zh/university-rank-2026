"""Exercise the exact receiver CLI in an isolated HOME, with no production calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from backend.status import metrics
from pilot.status import wire


def test():
    receiver = Path(metrics.__file__).resolve()
    module = json.loads(receiver.with_name('modules.json').read_text())['wiki']
    assert [module["path"], *module["aliases"]] == ["scripts/wiki", "wiki-extract"]
    with tempfile.TemporaryDirectory() as home:
        (Path(home)/".local/share/unirank-status").mkdir(parents=True)
        for path, result in zip([module["path"], *module["aliases"]], ["accepted", "duplicate"]):
            item = metrics.event("wiki", "task", "isolated/one", at=100, ok=True)
            for flags, expected in [([],result), (["--verify"], "verified")]:
                resp = subprocess.run([sys.executable,str(receiver),*flags], input=wire(item,100),
                                      capture_output=True, env=dict(os.environ, HOME=home, USERPROFILE=home, PYTHONUTF8="1"))
                assert resp.returncode == 0 and resp.stdout.strip().decode() == expected
                print(path, expected)


if __name__ == "__main__":
    test()
