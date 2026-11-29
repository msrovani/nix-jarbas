#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 3 — rebuild (fix de grupo) + re-seed (authority 160) + smoke final
set -u
systemctl stop aether-api
sleep 2
echo "=== rebuild ==="
su nixos -c "cd $JARBAS_ROOT && nix develop --command bash -c \"cd $AETHER_DIR && cargo build --release --bin aether-api --features api 2>&1 | tail -2\""
echo "=== seed (com authority 160) ==="
su nixos -c "cd $JARBAS_ROOT && nix develop --command bash -c \"cd OpenJarvis && OPENJARVIS_NSGDB_BIN='$NSGDB_BIN' uv run python ../scripts/f3-seed-aether.py\"" 2>&1 | tail -6
systemctl start aether-api
sleep 3
echo "=== AETHER direto (esperado act + Brasília) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}'; echo
echo "=== VIA ORGANISMO: model=aether-local (esperado zero tokens) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 900; echo
echo "=== fora do escopo (esperado abstain -> fallback) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual a previsão do tempo amanhã?"}' | head -c 250; echo
