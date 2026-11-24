#!/usr/bin/env bash
set -u
chown nixos:users /var/lib/jarbas/config.toml
chmod 600 /var/lib/jarbas/config.toml
ls -la /var/lib/jarbas/config.toml
systemctl restart jarvis-backend jarvis-frontend
sleep 12
echo "=== units ==="
systemctl is-active jarvis-backend jarvis-frontend
echo "=== health ==="
curl -s -m 10 http://127.0.0.1:8000/health
echo
echo "=== frontend ==="
curl -s -m 10 -o /dev/null -w 'HTTP %{http_code}\n' http://127.0.0.1:5173/
echo "=== backend log (erros?) ==="
journalctl -u jarvis-backend -n 20 --no-pager 2>/dev/null | grep -iE "error|permission|traceback" | head -5
echo "=== DB nsgdb ==="
ls -la /var/lib/jarbas/nsgdb/
