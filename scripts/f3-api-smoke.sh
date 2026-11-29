#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 3 — smoke do aether-api: /health + POST /v1/aether/agent (Memory)
set -u
AETHER_API="$AETHER_API_BIN"
SMOKE_DB=/tmp/aether-smoke/memory.db
mkdir -p /tmp/aether-smoke

$AETHER_API 127.0.0.1:8119 --ledger /tmp/aether-smoke/ledger.jsonl \
  > /tmp/aether-smoke/api.log 2>&1 &
API_PID=$!
sleep 2

echo "=== /health ==="
curl -s -m 5 http://127.0.0.1:8119/health; echo
echo "=== /v1/models ==="
curl -s -m 5 http://127.0.0.1:8119/v1/models | head -c 200; echo
echo "=== POST /v1/aether/agent (Fact) ==="
curl -s -m 15 -X POST http://127.0.0.1:8119/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"subject":"aether-agent","relation":"usa"}' | head -c 600; echo
echo "=== POST /v1/aether/agent (Memory query) ==="
curl -s -m 15 -X POST http://127.0.0.1:8119/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"quem escreveu o plano jarbas"}' | head -c 600; echo
echo "=== POST /v1/aether/decision ==="
curl -s -m 15 -X POST http://127.0.0.1:8119/v1/aether/decision \
  -H 'Content-Type: application/json' \
  -d '{"query":"teste"}' | head -c 400; echo

kill $API_PID 2>/dev/null
echo "=== log do api ==="
tail -5 /tmp/aether-smoke/api.log
