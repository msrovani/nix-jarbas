#!/usr/bin/env bash
journalctl -u jarvis-backend --since '3 minutes ago' --no-pager 2>/dev/null | grep -vE "GET /health|GET /v1/models" | tail -25
