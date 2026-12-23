"""Run the normal worker with a Python audit guard for the offline experiment."""

import sys
from pathlib import Path


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system") or (
        event == "import" and args[0] in ("backend.campus.journal", "psycopg", "psycopg2")
    ):
        print("FORBIDDEN", event, file=sys.stderr)
        raise SystemExit(92)


if __name__ == "__main__":
    if "--replay-cache" not in sys.argv or "--staging-dir" not in sys.argv:
        raise SystemExit("Provide --replay-cache and --staging-dir")
    sys.addaudithook(offline)
    sys.path.insert(0, str(Path.cwd()))
    from backend.campus.worker import main

    sys.exit(main(sys.argv[1:]))
