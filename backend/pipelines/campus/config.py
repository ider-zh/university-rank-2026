"""Configuration for the campus gallery DB workflow.

Secrets are read from environment variables / a local gitignored `.env`; no
password, token or access key is stored in this repository.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_ROOT = Path(os.environ.get("UNIRANK_DATA_ROOT", REPO_ROOT))
WORK_DIR = Path(os.environ.get("CAMPUS_WORK_DIR", DATA_ROOT / "campus"))
POLICY_DIR = Path(os.environ.get("CAMPUS_POLICY_DIR", WORK_DIR / "policy"))
RELEASE = os.getenv("CAMPUS_RELEASE", "catalog-20260913T072051Z")

PUBLIC_MEDIA = DATA_ROOT / "public" / "media" / RELEASE / "campus"
ARCHIVE_RELEASE = DATA_ROOT / "archives" / "campus-release"
REPORTS = DATA_ROOT / "reports"

# PostgreSQL (independent `campus` schema on the university_rank database).
DB_HOST = os.getenv("CAMPUS_DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("CAMPUS_DB_PORT", "5432"))
DB_NAME = os.getenv("CAMPUS_DB_NAME", "university_rank")
DB_RW_USER = os.getenv("CAMPUS_RW_USER", "campus_rw")
DB_RO_USER = os.getenv("CAMPUS_RO_USER", "campus_ro")
DB_RW_PASSWORD = os.getenv("CAMPUS_RW_PASSWORD", "")
DB_RO_PASSWORD = os.getenv("CAMPUS_RO_PASSWORD", "")

# SSH used only by the provisioning step to apply migrations inside the
# postgres container (local trust); not used by the worker at runtime.
SSH_HOST = os.getenv("CAMPUS_SSH_HOST", "")

HTTP_UA = os.getenv(
    "CAMPUS_HTTP_UA",
    "UniRank/1.0 (https://www.unirank.net; campus gallery contact: site owner)",
)
HTTP_TIMEOUT = int(os.getenv("CAMPUS_HTTP_TIMEOUT", "45"))
HTTP_RETRIES = int(os.getenv("CAMPUS_HTTP_RETRIES", "3"))
HTTP_MAX_BYTES = 64 * 1024 * 1024

# Loopback-only read-only API.
API_HOST = os.getenv("CAMPUS_API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("CAMPUS_API_PORT", "18790"))

CORS_ORIGIN = os.getenv("CAMPUS_CORS_ORIGIN", "https://www.unirank.net")


def load_dotenv() -> None:
    """Load variables from the repo-root `.env` (gitignored) without override."""
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)
    # Refresh module globals so credentials picked up after import are visible.
    global DB_HOST, DB_PORT, DB_NAME, DB_RW_USER, DB_RO_USER, DB_RW_PASSWORD, DB_RO_PASSWORD
    DB_HOST = os.getenv("CAMPUS_DB_HOST", DB_HOST)
    DB_PORT = int(os.getenv("CAMPUS_DB_PORT", str(DB_PORT)))
    DB_NAME = os.getenv("CAMPUS_DB_NAME", DB_NAME)
    DB_RW_USER = os.getenv("CAMPUS_RW_USER", DB_RW_USER)
    DB_RO_USER = os.getenv("CAMPUS_RO_USER", DB_RO_USER)
    DB_RW_PASSWORD = os.getenv("CAMPUS_RW_PASSWORD", DB_RW_PASSWORD)
    DB_RO_PASSWORD = os.getenv("CAMPUS_RO_PASSWORD", DB_RO_PASSWORD)
