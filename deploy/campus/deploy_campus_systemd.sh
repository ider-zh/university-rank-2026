#!/usr/bin/env bash
# Idempotent deployment of the campus worker timer and read-only API on 227.
#
# Prerequisites (checked, not assumed):
#   - repo origin carries the backend/campus code (this branch merged/pushed)
#   - Python 3.11+ with venv; psycopg/Pillow/requests installed into a venv
#   - ~/.config/unirank-campus/env exists, mode 600, with DB credentials
#
# Env overrides:
#   CAMPUS_REPO_URL   repo clone URL
#   CAMPUS_REPO_DIR   checkout path (default ~/workspace/university-rank-2026)
#   CAMPUS_VENV_DIR   venv path (default ~/.venvs/unirank-campus)
#   CAMPUS_DRY_RUN=1  render units and report; do not enable/start services
set -euo pipefail

REPO_URL="${CAMPUS_REPO_URL:-https://github.com/ider-zh/university-rank-2026.git}"
REPO_DIR="${CAMPUS_REPO_DIR:-$HOME/workspace/university-rank-2026}"
VENV_DIR="${CAMPUS_VENV_DIR:-$HOME/.venvs/unirank-campus}"
UNIT_DIR="$HOME/.config/systemd/user"
DRY_RUN="${CAMPUS_DRY_RUN:-0}"

log() { printf '%s\n' "$*"; }

log "== repo checkout: $REPO_DIR =="
if [ ! -d "$REPO_DIR/.git" ]; then
  git clone "$REPO_URL" "$REPO_DIR"
else
  git -C "$REPO_DIR" pull --ff-only
fi

if [ ! -f "$REPO_DIR/backend/campus/worker.py" ]; then
  echo "FATAL: backend/campus/worker.py absent in $REPO_DIR; origin does not carry the campus code." >&2
  exit 1
fi

log "== python venv: $VENV_DIR =="
if [ ! -x "$VENV_DIR/bin/python" ]; then
  python3 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install -r "$REPO_DIR/backend/campus/requirements.txt"

log "== systemd units: $UNIT_DIR =="
mkdir -p "$UNIT_DIR"
for unit in unirank-campus-discovery.service unirank-campus-discovery.timer unirank-campus-api.service; do
  install -m 600 "$REPO_DIR/deploy/campus/$unit" "$UNIT_DIR/$unit"
done

if [ "$DRY_RUN" = "1" ]; then
  log "DRY_RUN=1: units staged under $UNIT_DIR; services not enabled."
  exit 0
fi

systemctl --user daemon-reload
systemctl --user enable --now unirank-campus-api.service
systemctl --user enable --now unirank-campus-discovery.timer

# linger lets user services survive logout; may require sudo on some hosts.
if ! loginctl enable-linger "$USER" 2>/dev/null; then
  log "WARN: loginctl enable-linger failed; timer may not run while the user is logged out."
fi

log "== timers =="
systemctl --user list-timers unirank-campus-discovery.timer
log "== api service =="
systemctl --user --no-pager status unirank-campus-api.service || true
