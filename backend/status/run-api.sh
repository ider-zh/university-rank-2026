#!/bin/sh
set -eu
cd "$(dirname "$0")"
docker run -d --name unirank-status-v1 --restart unless-stopped \
  --env STATUS_HOST=0.0.0.0 --network "$TUNNEL_NETWORK" --read-only --user "$(id -u):$(id -g)" \
  --cap-drop ALL --security-opt no-new-privileges --memory 64m --cpus 0.5 --pids-limit 64 \
  --mount "type=bind,source=$HOME/.local/share/unirank-status/public,target=/snapshot,readonly" \
  --mount "type=bind,source=$PWD/serve.py,target=/app/serve.py,readonly" \
  --mount "type=bind,source=$PWD/modules.json,target=/app/modules.json,readonly" \
  python:3.12-slim python -IB /app/serve.py
