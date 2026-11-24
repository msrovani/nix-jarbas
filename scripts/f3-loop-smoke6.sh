#!/usr/bin/env bash
# Fase 3 — root orquestra: stop → seed (su nixos) → start → smoke
set -u
systemctl stop aether-api
sleep 2
su nixos -c 'cd /mnt/c/Users/msrov/Documents/JARBAS && nix develop --command bash -c "cd OpenJarvis && OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server uv run python ../scripts/f3-seed-aether.py"' 2>&1 | tail -2
systemctl start aether-api
sleep 3
systemctl is-active aether-api
echo "=== AETHER direto (esperado act + Brasília) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}'; echo
echo "=== VIA ORGANISMO (esperado zero tokens) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 900; echo
echo "=== AETHER: query fora do escopo (esperado abstain -> fallback) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual a previsão do tempo em São Paulo amanhã?"}' | head -c 200; echo
