"""Provision the independent campus schema and minimal-privilege roles.

- Applies the idempotent migration under `db/migrations/` through SSH into the
  postgres container (local trust inside the container; no production schema is
  touched).
- Generates strong passwords for `campus_rw` / `campus_ro` and writes them to
  the local gitignored `.env` and to 227 `~/.config/unirank-campus/env` (600).
  Passwords are never printed to stdout or committed.

Usage:
    python -m backend.pipelines.campus.provision_db                 # migrate + ensure creds
    python -m backend.pipelines.campus.provision_db --rotate        # rotate role passwords
"""
from __future__ import annotations

import base64
import os
import secrets
import subprocess
import sys
from pathlib import Path

from . import config

MIGRATION = config.REPO_ROOT / "db" / "migrations" / "20261219_campus_init.sql"
REMOTE_ENV_DIR = ".config/unirank-campus"
REMOTE_ENV_FILE = f"{REMOTE_ENV_DIR}/env"


def run_psql_stdin(sql: str) -> str:
    cmd = [
        "ssh", "-o", "BatchMode=yes", config.SSH_HOST,
        "docker exec -i postgres-db-1 psql -U postgres -d university_rank "
        "-v ON_ERROR_STOP=1 -f -",
    ]
    proc = subprocess.run(cmd, input=sql, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"psql failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


def apply_migration() -> str:
    sql = MIGRATION.read_text(encoding="utf-8")
    return run_psql_stdin(sql)


def _sql_quote(value: str) -> str:
    return value.replace("'", "''")


def set_passwords(rw_password: str, ro_password: str) -> None:
    sql = (
        f"ALTER ROLE campus_rw WITH PASSWORD '{_sql_quote(rw_password)}';\n"
        f"ALTER ROLE campus_ro WITH PASSWORD '{_sql_quote(ro_password)}';\n"
    )
    run_psql_stdin(sql)


def write_local_env(rw_password: str, ro_password: str) -> None:
    env_file = config.REPO_ROOT / ".env"
    existing: dict[str, str] = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, _, v = line.partition("=")
                existing[k.strip()] = v.strip().strip('"').strip("'")
    existing.setdefault("CAMPUS_DB_HOST", config.DB_HOST)
    existing.setdefault("CAMPUS_DB_PORT", str(config.DB_PORT))
    existing.setdefault("CAMPUS_DB_NAME", config.DB_NAME)
    existing["CAMPUS_RW_PASSWORD"] = rw_password
    existing["CAMPUS_RO_PASSWORD"] = ro_password
    lines = [f"{k}={v}" for k, v in existing.items()]
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env_file.chmod(0o600)


def write_remote_env(rw_password: str, ro_password: str) -> None:
    body = "\n".join([
        f"CAMPUS_DB_HOST={config.DB_HOST}",
        f"CAMPUS_DB_PORT={config.DB_PORT}",
        f"CAMPUS_DB_NAME={config.DB_NAME}",
        f"CAMPUS_RW_USER={config.DB_RW_USER}",
        f"CAMPUS_RO_USER={config.DB_RO_USER}",
        f"CAMPUS_RW_PASSWORD={rw_password}",
        f"CAMPUS_RO_PASSWORD={ro_password}",
    ]) + "\n"
    b64 = base64.b64encode(body.encode("utf-8")).decode("ascii")
    remote = (
        f"mkdir -p {REMOTE_ENV_DIR} && echo {b64} | base64 -d > {REMOTE_ENV_FILE} "
        f"&& chmod 600 {REMOTE_ENV_FILE} && chmod 700 {REMOTE_ENV_DIR}"
    )
    subprocess.run(["ssh", "-o", "BatchMode=yes", config.SSH_HOST, remote], check=True)


def main(argv: list[str]) -> int:
    rotate = "--rotate" in argv
    print("Applying campus migration (idempotent)...")
    out = apply_migration()
    print(out.strip().splitlines()[-1] if out.strip() else "migration ok")

    if rotate or not config.DB_RW_PASSWORD or not config.DB_RO_PASSWORD:
        rw_password = secrets.token_urlsafe(24)
        ro_password = secrets.token_urlsafe(24)
        print("Generating campus role passwords...")
        set_passwords(rw_password, ro_password)
        write_local_env(rw_password, ro_password)
        write_remote_env(rw_password, ro_password)
        print("Credentials written to local .env and 227 env (600).")
    else:
        print("Existing passwords retained (pass --rotate to rotate).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
