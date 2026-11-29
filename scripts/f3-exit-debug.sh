#!/usr/bin/env bash
systemctl show jarvis-backend -p ExecMainStatus -p ExecMainExitTimestamp -p NRestarts -p Result -p ExecMainStartTimestamp
echo "=== linhas de exit no journal ==="
journalctl -u jarvis-backend --since '10 minutes ago' --no-pager 2>/dev/null | grep -iE "exited|restart|oom|signal|killed|failed" | head -10
