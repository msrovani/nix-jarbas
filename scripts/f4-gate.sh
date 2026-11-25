#!/usr/bin/env bash
# Fase 4 — demo I2 COMPLETA: injeta a regra e RODA o gate correspondente
# uso: f4-gate.sh <arquivo> [arquivo2 ...]
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS
export F4_ARGS="$*"
nix develop --command bash -c '
cd OpenJarvis
export OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server
OUT=$(uv run python ../scripts/f4-gate.py $F4_ARGS)
echo "$OUT"
# extrai os nós de teste do bloco GATE e roda
NODES=$(echo "$OUT" | grep "^uv run pytest" | sed "s/^uv run pytest //" | sort -u)
if [ -n "$NODES" ]; then
  echo "── EXECUTANDO GATE ──"
  # shellcheck disable=SC2086
  uv run pytest $NODES -q 2>&1 | tail -3
fi
' 2>&1 | grep -v "^┌\|^│\|^└"
