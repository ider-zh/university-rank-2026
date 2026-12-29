#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
units="${1:?Specify a new staging directory for the reviewed units}"
umask 077
mkdir -- "$units"
for name in unirank-campus-api.service unirank-campus-discovery.{service,timer} unirank-campus-sign.service; do
  install -m 600 "$root/infra/campus/$name" "$units/$name"
done
for name in unirank-campus-stream.{service,timer}; do
  install -m 600 "$root/backend/pipelines/campus/$name" "$units/$name"
done
