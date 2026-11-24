#!/usr/bin/env bash
sleep 5
curl -s -m 10 http://127.0.0.1:8100/health | head -c 400
echo
echo "=== aether-sgdb dir ==="
ls -la /var/lib/jarbas/aether-sgdb/ 2>/dev/null | tail -2
echo "=== backend ==="
curl -s -m 10 http://127.0.0.1:8000/health
echo
echo "=== frontend ==="
curl -s -m 10 -o /dev/null -w 'HTTP %{http_code}\n' http://127.0.0.1:5173/
echo "=== aether-api log ==="
journalctl -u aether-api -n 8 --no-pager 2>/dev/null | tail -8
