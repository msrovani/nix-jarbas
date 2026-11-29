#!/usr/bin/env bash
systemctl is-active jarvis-backend
journalctl -u jarvis-backend --since '5 minutes ago' --no-pager 2>/dev/null | grep -vE "^--" | tail -15
echo "=== curl de novo ==="
curl -s -m 10 http://127.0.0.1:8000/health; echo
