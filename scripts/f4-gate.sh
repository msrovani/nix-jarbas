#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 4 — demo I2 COMPLETA: injeta a regra e RODA o gate correspondente
# uso: f4-gate.sh <arquivo> [arquivo2 ...]
# W1-01: o status do pytest é propagado explicitamente (pipefail + $?).
set -euo pipefail
cd "$JARBAS_ROOT"
export F4_ARGS="$*"
LOG="$(mktemp)"
trap 'rm -f "$LOG"' EXIT
set +e
nix develop --command bash -c '
set -e
cd OpenJarvis
export OPENJARVIS_NSGDB_BIN="$NSGDB_BIN"
OUT=$(uv run python ../scripts/f4-gate.py $F4_ARGS)
echo "$OUT"
# extrai os nós de teste do bloco GATE e roda
NODES=$(echo "$OUT" | grep "^uv run pytest" | sed "s/^uv run pytest //" | sort -u || true)
if [ -n "$NODES" ]; then
  echo "── EXECUTANDO GATE ──"
  # shellcheck disable=SC2086
  uv run pytest $NODES -q
else
  echo "[f4-gate] AVISO: nenhum nó de gate extraído — nada foi verificado" >&2
fi
' > "$LOG" 2>&1
rc=$?
set -e
grep -v "^┌\|^│\|^└" "$LOG" || true
exit "$rc"
