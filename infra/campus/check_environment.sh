#!/usr/bin/env bash
# Read-only environment check for the campus worker/API deployment.
set -eu
echo "== python =="
python3 --version
python3 - <<'PY'
mods = ["psycopg", "PIL", "requests"]
for m in mods:
    try:
        mod = __import__(m)
        print(f"  {m}: ok {getattr(mod, '__version__', '?')}")
    except ImportError:
        raise SystemExit(f"{m} missing")
PY

echo "== campus API and worker =="
python3 -B -c 'from backend.api.campus import api_server; from backend.pipelines.campus import worker'
