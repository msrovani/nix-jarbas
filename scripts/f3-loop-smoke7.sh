#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 3 — re-seed com run:0 + smoke do loop (sem rebuild, binário já tem debug)
set -u
systemctl stop aether-api
sleep 2
su nixos -c "cd '$JARBAS_ROOT' && OPENJARVIS_NSGDB_BIN='$NSGDB_BIN' nix develop --command bash -c \"cd OpenJarvis && uv run python ../scripts/f3-seed-aether.py\"" 2>&1 | tail -2
systemctl start aether-api
sleep 3
echo "=== AETHER direto (esperado act + Brasília) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}'; echo
echo "=== VIA ORGANISMO (esperado zero tokens) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 900; echo
echo "=== fora do escopo (esperado abstain -> fallback) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual a previsão do tempo amanhã?"}' | head -c 220; echo
echo "=== debug ==="
journalctl -u aether-api --since '30 seconds ago' --no-pager 2>/dev/null | grep "memory-expert" | head -4
