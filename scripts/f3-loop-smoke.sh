#!/usr/bin/env bash
# Fase 3 — loop I3 completo: seed → query via OJ (aether-local) → sem LLM → trace
set -u
echo "=== 1. parar aether-api (soltar o arquivo sgdb p/ seed) ==="
systemctl stop aether-api
sleep 2
echo "=== 2. seed de fatos textuais na visão sgdb do AETHER ==="
cd /mnt/c/Users/msrov/Documents/JARBAS && nix develop --command bash -c 'cd OpenJarvis && OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server uv run python ../scripts/f3-seed-aether.py' 2>&1 | tail -2
echo "=== 3. subir aether-api ==="
systemctl start aether-api
sleep 3
echo "=== 4. AETHER direto: query livre -> Task::Memory (esperado act) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}'; echo
echo "=== 5. VIA ORGANISMO: chat OJ com model=aether-local (zero LLM) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 700; echo
echo "=== 6. VIA ORGANISMO: query fora do conhecimento do AETHER (fallback) ==="
curl -s -m 30 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Escreva um haiku sobre o mar."}]}' | head -c 700; echo
