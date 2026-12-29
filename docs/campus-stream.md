# Incremental campus photos on 227

The scheduled discovery cycle and the one-time fill run share stage/accepted.
One accepted image can advance without waiting for its school, batch or round.
The publisher takes a nonblocking single-writer lock and processes newest first.
A closed partial cycle with selected photos keeps its partial result and returns
success. An incomplete cursor, failed cycle or partial cycle without photos fails.

## Installation

The base is ~/.local/share/unirank-campus/discovery-20261221-blind.
Install backend/pipelines/campus/stream.py beside db.py in ~/project/unirank-campus,
with the existing campus virtualenv, private environment file, sign-token,
reviewed signing catalog and upload.py. The two user units in backend/pipelines/campus
run up to 24 photos per pass, 15 seconds after the preceding pass completes.
Run python -B -m backend.pipelines.campus.stream without a limit for a read-only check.
Do not launch a second publisher. Keep the original baseline fixed.

Use backend/api/path-gateway.mjs on the existing API gateway. Bind only
the base directory's stream/public subdirectory at /campus read-only.
GET /api/campus/v1/updates/Q1422903 returns additions for that school.
The frontend merges by content hash, checks the release and keeps static images.
Test with /zh/university/?id=Q1422903 and the en and ja equivalents.

## Diagnostics and rollback

Each successful CDN readback precedes the PostgreSQL commit. The public
projection is regenerated from published stream rows after each write and
on the next pass. A crash after PUT reuses the content-addressed object.
Failures back off for 15 minutes. stream/stats.json gives counts and
stream/retry.json lists hashes with retry deadlines. No credentials are public.
The operations API exposes workflows.campus. Target completion and yield use
finished schools including individually finished items in the active batch.
Publication uses all staged candidates from both workflows as denominator.

To pause only publication stop the stream timer and wait for the current pass.
To withdraw a streamed photo mark its database row draft after verifying its
run and hash. The next pass rebuilds the affected projection and keeps its hash
reserved. CDN bytes are retained. For service rollback use stream/backup for
gateway compose and script, status scripts and cycle.py, recreating the gateway
and restarting the status reader after restoring file mounts. Static galleries
remain independent. Never roll back the queue or erase the accepted directory.
