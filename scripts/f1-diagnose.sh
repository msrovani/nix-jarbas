#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 1 — diagnostico de falhas do pytest (baseline)
set -u
cd "$JARBAS_ROOT"

# entra no devshell e roda tudo dentro dele
nix develop --command bash -c '
set -u
cd OpenJarvis

echo "===== 1. ERROS DE IMPORT ====="
uv run pytest tests/analytics/test_opt_in.py tests/cli/test_preset_bind.py tests/server/test_daemon_lifecycle.py tests/server/test_research_planner.py tests/server/test_timezone_middleware.py tests/analytics/test_preferences.py -q 2>&1 | tail -40
'
