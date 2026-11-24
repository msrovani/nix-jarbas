#!/usr/bin/env bash
# Fase 3 — rebuild com debug do memory expert + query isolada
set -u
systemctl stop aether-api
su nixos -c 'cd /mnt/c/Users/msrov/Documents/JARBAS && nix develop --command bash -c "cd /mnt/c/Users/msrov/Documents/AETHER && cargo build --release --bin aether-api --features api 2>&1 | tail -2"'
systemctl start aether-api
sleep 3
echo "=== query ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}' | head -c 250; echo
echo "=== log do debug ==="
journalctl -u aether-api --since '30 seconds ago' --no-pager 2>/dev/null | grep -E "memory-expert|Sgdb open|docs reindex" | head -8
