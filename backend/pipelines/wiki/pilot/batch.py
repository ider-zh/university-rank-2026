"""Fresh authorized pilot on 227. Monitoring failures never stop extraction."""
import os
from pathlib import Path
import subprocess
import sys


def run(stage, required=True):
    try:
        result = subprocess.run([sys.executable, "-B", "-m", "backend.pipelines.wiki.pilot." + stage], check=True)
        return result.returncode
    except (OSError, subprocess.CalledProcessError):
        if required:
            raise
        print("Monitoring pending", file=sys.stderr)


def main():
    os.umask(0o077)
    if Path("status-outbox.jsonl").exists():
        raise SystemExit("sealed batch, use pilot.recheck")
    run("fetch")
    monitor = os.getenv("STATUS_ENABLED") == "1"
    sampler = None
    if monitor:
        try:
            sampler = subprocess.Popen([sys.executable, "-B", "-m", "backend.pipelines.wiki.pilot.heartbeat"])
        except OSError:
            print("Heartbeat unavailable", file=sys.stderr)
    try:
        run("extract")
        run("verify")
    finally:
        if sampler and sampler.poll() is None:
            sampler.terminate()
            sampler.wait(timeout=5)
    if monitor:
        run("outbox", required=False)


if __name__ == "__main__":
    main()
