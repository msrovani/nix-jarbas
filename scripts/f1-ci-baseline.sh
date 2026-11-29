#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 1 — baseline CI-equivalente: mesmos filtros do ci.yml linha 97
cd "$JARBAS_ROOT"
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/ -n auto -q --tb=short -m "not live and not cloud and not hub" 2>&1 | tail -40
' 2>&1 | grep -v "^┌\|^│\|^└"
