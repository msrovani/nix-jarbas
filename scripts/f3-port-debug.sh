#!/usr/bin/env bash
echo "=== ss 8000 ==="
ss -tln | grep 8000
echo "=== curl -v ==="
curl -sv -m 10 http://127.0.0.1:8000/health 2>&1 | tail -12
echo "=== journal ultimas 3 ==="
journalctl -u jarvis-backend -n 3 --no-pager 2>/dev/null | tail -3
