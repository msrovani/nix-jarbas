#!/usr/bin/env bash
systemctl status jarvis-backend --no-pager -l 2>/dev/null | head -15
echo "=== journal completo do ciclo ==="
journalctl -u jarvis-backend --since '3 minutes ago' --no-pager 2>/dev/null | grep -vE "GET /health|GET /v1/models" | tail -25
