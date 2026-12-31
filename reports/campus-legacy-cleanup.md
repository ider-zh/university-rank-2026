# Campus legacy history cleanup

## Review on 229

Copy the reviewed script from the repository root in PowerShell. Use `227` in place of `229` for the optional second host. Keep it outside release `df8cb8f9`.

```powershell
$target = 'ider@192.168.1.229'
& C:\Windows\System32\OpenSSH\scp.exe -o BatchMode=yes .\infra\unirank_migration\campus_legacy_cleanup.py "${target}:campus_legacy_cleanup.py"
& C:\Windows\System32\OpenSSH\ssh.exe -o BatchMode=yes $target
```

Run as `ider` in Bash. Keep Campus discovery idle from the final preview through verification or rollback. Check the timer and active jobs before proceeding. If a run can start during that window, defer the change. Other domains can keep running.

```bash
cd "$HOME" || exit 1
umask 077
A="$HOME/.local/share/unirank/agent-250"
export PYTHONPATH="$A/campus" STATUS_ENABLED=0 XDG_RUNTIME_DIR=/run/user/1001
systemctl --user list-timers --all unirank-campus-discovery.timer
systemctl --user is-active unirank-campus-discovery.service
tool=("$A/venv/bin/python" -B "$HOME/campus_legacy_cleanup.py")
targets=(--calls-jsonl "$HOME/.local/share/unirank-campus/discovery-20261221-blind/stage/plans/calls.jsonl"
         --ledger-root "$A/runtime/harness/campus" --model-index "$A/runtime/index/model-index.sqlite")
"${tool[@]}" "${targets[@]}" --dry-run
```

Expect 53 failed lines quarantined from 1,048, 995 kept, 42 turns and 84 claims removed, and zero remaining pending. The 952 retained legacy lines include 945 successes and seven failures whose prompts now have valid caches. All 43 plan lines stay byte-for-byte intact. Check the affected QIDs, keys and cache digest before applying. Investigate any unexpected counts first.

## Apply and verify on 229

In the same shell, choose a new backup directory outside the plans and ledger directories. Keep the printed absolute path. The tool saves the original log, an online SQLite backup of the Campus ledger and a checksummed manifest including both original claim rows per key before mutating any target. Keep a private copy on durable storage. The index is shared with other services. Restoring a whole index snapshot could lose unrelated work.

```bash
B="/data/unirank/state/campus-legacy-backups/229-$(date -u +%Y%m%dT%H%M%SZ)"
printf '%s\n' "$B"
"${tool[@]}" "${targets[@]}" --apply --backup-dir "$B" &&
  "${tool[@]}" "${targets[@]}" --dry-run
```

Expect zero further removals, zero remaining pending and the same cache count and digest. The log replacement is atomic. Ledger and claim changes commit together with SQLite rollback journals. A crash between replacement and commit can leave the cleaned log with both original databases. Keep discovery idle and run rollback using the original backup before retrying.

## Roll back before any new Campus work

```bash
"${tool[@]}" rollback --from-backup "$B" &&
  "${tool[@]}" "${targets[@]}" --dry-run
```

Use the recorded path for `B` if reconnecting. Rollback checks the original files, cache digest, index identity, Campus rows, affected keys and claim evidence. It restores only the archived rows and the exact original log. If checks fail, preserve the backup and inspect the new activity before reconciling. Avoid overwriting the shared index.

## Optional 227 readiness

Run the review block on 227 using its local files before any sync from 229. Verify the expected 53 lines, 11 turns and 22 claims. Save an additional standalone ledger backup, check it contains 11 rows, then use a separate 227 cleanup backup.

```bash
B="$HOME/.local/share/campus-legacy-backups/227-$(date -u +%Y%m%dT%H%M%SZ)"
printf '%s\n' "$B"
mkdir -p "$(dirname "$B")"
"$A/venv/bin/python" -B - "$A/runtime/harness/campus/turns.sqlite" "$B.pre.sqlite" <<'PY' || exit 1
from pathlib import Path
import sqlite3, sys
src, dst = map(Path, sys.argv[1:])
dst.touch(mode=0o600, exist_ok=False)
with sqlite3.connect(src.as_uri() + "?mode=ro", uri=True) as reader, sqlite3.connect(dst) as writer:
    reader.backup(writer)
    assert writer.execute("SELECT count(*) FROM turns").fetchone() == (11,)
PY
"${tool[@]}" "${targets[@]}" --apply --backup-dir "$B" &&
  "${tool[@]}" "${targets[@]}" --dry-run
```

The same rollback command applies on 227 with its own backup.

## Isolated verification

The rehearsal under `/data/unirank/state/legacy-cleanup-verify/jack-13410f9c` on 229 used online SQLite backups of the Campus ledger and shared index, plus copies of the log and 945 plans. The copy used `--claim-owner-root /home/ider/.local/share/unirank/agent-250/runtime/harness/campus` solely to verify owner hashes. Omit this option on production. `Claim.reserve("history")` reserves both the task key and the original line hash. A pre-cleanup live reservation on a disposable index raised an accounting conflict. The rehearsal preserved all 29,181 unrelated execution rows.

After cleanup, release `lookup` returned no receipt for all 42 keys. All 42 prompts reproduced their hashes and task keys. Release `text_history` returned `(None, None)` for all 53 quarantined prompts including the 31 failed QIDs. The 42 empty-ID pending markers did not trigger the missing-ID check. All 945 caches replayed through `invoke`. Their sorted SHA-256 listing, with two spaces before each basename and LF line endings, hashed to `2bffbfd030715084aa18fa970a4a340039c5a3ee54e79b2353f23bd21fbfe813` before and after.

All 42 fresh reservations succeeded on the isolated index. A separate copy reached the mocked transport through `plan_text` and `run_model`. No model request was sent. A second apply removed zero rows. Rollback restored all 42 turns, 84 claims and the original log SHA-256 `7574c0b6c880308137ef47adb2a70af0e5b910e4acd10afd9272d5b7c3763d38`.
