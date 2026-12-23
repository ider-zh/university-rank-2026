#!/usr/bin/env bash
# Run as the same user on 227 during an idle window. Retain all staged photos.
set -euo pipefail
service=unirank-campus-discovery.service
timer=unirank-campus-discovery.timer
backup="$HOME/.local/share/unirank-campus/discovery-20261221-blind/rollback"
units="$HOME/.config/systemd/user"
drop="$units/$service.d/50-offline-cycle.conf"
case "$(systemctl --user show -p ActiveState --value "$service")" in
  inactive|failed) ;;
  *) echo "Wait for the active collection to finish." >&2; exit 1 ;;
esac
cmp "$backup/$service" "$units/$service"
cmp "$backup/$timer" "$units/$timer"
test "$(systemctl --user show -p DropInPaths --value "$service")" = "$drop"
test "$(sha256sum "$drop" | cut -d' ' -f1)" = "$(cat "$backup/override.sha256")"
test ! -e "$backup/retired.conf"
mv -n -- "$drop" "$backup/retired.conf"
systemctl --user daemon-reload
systemctl --user show "$service" -p DropInPaths -p ExecStart
systemctl --user show "$timer" -p ActiveState -p NextElapseUSecRealtime
