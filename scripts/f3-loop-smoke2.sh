#!/usr/bin/env bash
# Fase 3 — seed como nixos (o git do repo reclama de ownership quando root)
set -u
systemctl stop aether-api 2>/dev/null || true
sleep 2
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c 'cd OpenJarvis && OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server uv run python ../scripts/f3-seed-aether.py' 2>&1 | tail -2
systemctl start aether-api
sleep 3
echo "=== AETHER direto: query livre (esperado act + Brasília) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}'; echo
echo "=== VIA ORGANISMO: model=aether-local (zero LLM esperado) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 800; echo
