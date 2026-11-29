#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 3 — rebuild nsgdb (stop-words) + restart dos dois consumidores + smoke final
set -u
systemctl stop aether-api
systemctl stop jarvis-backend
sleep 2
echo "=== build nsgdb ==="
su nixos -c "cd $JARBAS_ROOT && nix develop --command bash -c \"cd $NSGDB_DIR && cargo build --release --example mcp_server --target-dir target/mcp-release 2>&1 | tail -2\""
systemctl start aether-api
systemctl start jarvis-backend
sleep 8
echo "=== 1. AETHER: relevante (act + Brasília) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}'; echo
echo "=== 2. AETHER: irrelevante (esperado abstain agora) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual a previsão do tempo amanhã?"}' | head -c 250; echo
echo "=== 3. ORGANISMO: relevante (zero tokens) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 600; echo
echo "=== 4. ORGANISMO: irrelevante (fallback LLM) ==="
curl -s -m 40 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Escreva um haiku sobre o mar."}]}' | head -c 400; echo
echo "=== 5. ORGANISMO: outro fato (França) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital da França?"}]}' | head -c 500; echo
