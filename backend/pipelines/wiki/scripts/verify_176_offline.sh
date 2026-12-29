#!/usr/bin/env bash
# Issue 176 isolated offline acceptance runner.
# Runs only synthetic queue/lock/status tests; no 220, model, systemd, scan,
# production queue mutation, redeploy or dead-letter replay is performed.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT/../../.."
export STATUS_ENABLED=0

PYTHON="${PYTHON:-python3}"
MODULES=(
  backend.pipelines.wiki.tests.test_176_lock_acceptance
  backend.pipelines.wiki.tests.test_queue_backoff
  backend.pipelines.wiki.tests.test_launch_blockers
  backend.pipelines.wiki.tests.test_round4_fixes
  backend.pipelines.wiki.tests.test_consumer
  backend.pipelines.wiki.tests.test_status_events
  backend.pipelines.wiki.tests.test_status_localprod
)

if [[ "${1:-}" == "--176-only" ]]; then
  MODULES=(backend.pipelines.wiki.tests.test_176_lock_acceptance)
  shift
fi

exec "$PYTHON" -X utf8 -B -m unittest "${MODULES[@]}" "$@"
