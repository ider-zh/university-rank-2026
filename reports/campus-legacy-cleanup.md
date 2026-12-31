# Campus legacy history cleanup

## Review on 229

The tested module on 229 is ready to preview in Bash. Verify its digest against the reviewed script. Keep the tool outside release `df8cb8f9`.

```bash
cd /data/unirank/state/legacy-cleanup-verify/jack-13410f9c || exit 1
echo '462db239bf3da0bdaae9765bcbd0d4679eeceaaccd875d7cd683ef5074378fb8  infra/unirank_migration/campus_legacy_cleanup.py' | sha256sum -c - || exit 1
A="$HOME/.local/share/unirank/agent-250"
PYTHONPATH="$A/campus" STATUS_ENABLED=0 "$A/venv/bin/python" -B -m infra.unirank_migration.campus_legacy_cleanup \
  --calls-jsonl "$HOME/.local/share/unirank-campus/discovery-20261221-blind/stage/plans/calls.jsonl" \
  --ledger-root "$A/runtime/harness/campus" --model-index "$A/runtime/index/model-index.sqlite" --dry-run
```

For standalone use on either host, copy the reviewed script from the repository root in PowerShell. Use `227` in place of `229` for the optional second host. Check the exact file before transferring it.

```powershell
$target = 'ider@192.168.1.229'
if ((Get-FileHash .\infra\unirank_migration\campus_legacy_cleanup.py).Hash -ne '14498cb459dc932fcc517aef8ebfdc08e2929008eafd28731fc3678fbd0316c5') { throw 'Review the script version before copying' }
& C:\Windows\System32\OpenSSH\scp.exe -o BatchMode=yes .\infra\unirank_migration\campus_legacy_cleanup.py "${target}:campus_legacy_cleanup.py"
& C:\Windows\System32\OpenSSH\ssh.exe -o BatchMode=yes $target
```

Run as `ider` in Bash. On 229 you can use the tested module directly without copying. Keep Campus discovery idle from the final preview through verification or rollback. Check the timer and active jobs before proceeding. If a run can start during that window, defer the change. Other domains can keep running.

```bash
cd "$HOME" || exit 1
umask 077
A="$HOME/.local/share/unirank/agent-250"
export PYTHONPATH="$A/campus" STATUS_ENABLED=0 XDG_RUNTIME_DIR=/run/user/1001
systemctl --user list-timers --all unirank-campus-discovery.timer
systemctl --user is-active unirank-campus-discovery.service
cd /data/unirank/state/legacy-cleanup-verify/ava-jack-e391/tools || exit 1
tool=("$A/venv/bin/python" -B -m infra.unirank_migration.campus_legacy_cleanup)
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

After copying the standalone script, run the Bash review block on 227 using its local files before any sync from 229. Omit the change to the verification directory and set `tool=("$A/venv/bin/python" -B "$HOME/campus_legacy_cleanup.py")`. Verify the expected 53 lines, 11 turns and 22 claims. Save an additional standalone ledger backup, check it contains 11 rows, then use a separate 227 cleanup backup.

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

The final rehearsal under `/data/unirank/state/legacy-cleanup-verify/jack-13410f9c` on 229 used online SQLite backups of both databases and copies of the log and 945 plans. The copy used `--claim-owner-root /home/ider/.local/share/unirank/agent-250/runtime/harness/campus` solely to verify the original owners. Omit this flag on production. `Claim.reserve("history")` reserves both the task key and the original line hash. A pre-cleanup live reservation on a disposable index raised an accounting conflict. All 29,181 unrelated executions survived the rehearsal.

The tool preserves successful calls even when their cache is missing. It requires a failed legacy attempt with a verified prompt hash, no result and no cache file. It rejects a ledger missing the `spec` column and requires both original Campus reservations to have matching owners and no requests, conflicts, proofs or outcomes.

After cleanup, release `lookup` returned no receipt for all 42 keys. All 42 prompts reproduced their hashes and task keys. Release `text_history` returned `(None, None)` for all 53 quarantined prompts including the 31 failed QIDs. The 42 empty-ID pending markers did not trigger the missing-ID check. All 945 caches replayed through `invoke`. Their sorted SHA-256 listing, with two spaces before each basename and LF line endings, hashed to `2bffbfd030715084aa18fa970a4a340039c5a3ee54e79b2353f23bd21fbfe813` before and after.

All 42 fresh reservations succeeded on the isolated index. A separate copy reached the mocked transport through `plan_text` and `run_model`. No model request was sent. A second apply removed zero rows. Rollback restored all 42 turns, 84 claims and the original log SHA-256 `7574c0b6c880308137ef47adb2a70af0e5b910e4acd10afd9272d5b7c3763d38`.
