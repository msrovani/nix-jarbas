#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 3 — gate I3: AetherEngine (roteamento, fallback, breaker)
# W1-01: status do pytest propagado (antes: `| tail` engolia a falha).
set -euo pipefail
cd "$JARBAS_ROOT"
LOG="$(mktemp)"
trap 'rm -f "$LOG"' EXIT
set +e
nix develop --command bash -c '
set -e
cd OpenJarvis
uv run pytest tests/engine/test_aether_engine.py -q
' > "$LOG" 2>&1
rc=$?
set -e
grep -v "^┌\|^│\|^└" "$LOG" || true
exit "$rc"
