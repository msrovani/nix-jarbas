#!/usr/bin/env bash
echo "=== todos os processos jarvis ==="
ps -ef | grep -E "jarvis|uvicorn" | grep -v grep
echo "=== ss -tlnp completo ==="
ss -tlnp | head -12
echo "=== journal erro de bind? ==="
journalctl -u jarvis-backend --since '10 minutes ago' --no-pager 2>/dev/null | grep -iE "bind|address|use|error" | head -5
