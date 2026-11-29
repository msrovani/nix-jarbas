#!/usr/bin/env bash
sleep 80
echo "=== uptime (deve ser > 80s) ==="
uptime
echo "=== units ==="
systemctl is-active aether-api jarvis-backend jarvis-frontend
echo "=== portas ==="
ss -tln | grep -E '8000|8100|5173' | awk '{print $4}'
echo "=== healths ==="
curl -s -m 5 http://127.0.0.1:8100/health | head -c 80; echo
curl -s -m 5 http://127.0.0.1:8000/health; echo
curl -s -m 5 -o /dev/null -w 'frontend HTTP %{http_code}\n' http://127.0.0.1:5173/
