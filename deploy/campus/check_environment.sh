#!/usr/bin/env bash
# Read-only environment check for the campus worker/API deployment on 227.
set -u
echo "== python =="
python3 --version
python3 - <<'PY'
mods = ["psycopg", "PIL", "requests"]
for m in mods:
    try:
        mod = __import__(m)
        print(f"  {m}: ok {getattr(mod, '__version__', '?')}")
    except ImportError as exc:
        print(f"  {m}: MISSING ({exc})")
PY

echo "== docker postgres =="
docker ps --format '{{.Names}}\t{{.Ports}}' 2>/dev/null | grep -i postgres || echo "  (no postgres container visible to ider)"

echo "== campus schema via docker exec =="
docker exec postgres-db-1 psql -U postgres -d university_rank -c '\dn campus' 2>&1 | head

echo "== listening 5432 =="
(ss -ltnp 2>/dev/null || netstat -ltnp 2>/dev/null) | grep 5432 || echo "  no 5432 listener"

echo "== existing campus config =="
ls -la ~/.config/unirank-campus/ 2>/dev/null
