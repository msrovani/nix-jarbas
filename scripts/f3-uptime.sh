#!/usr/bin/env bash
echo "=== uptime da distro ==="
uptime
echo "=== boots recentes (systemd) ==="
last -x 2>/dev/null | head -5 || journalctl --list-boots 2>/dev/null | tail -5
