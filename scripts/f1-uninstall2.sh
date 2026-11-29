#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 1 — uninstall restante + medição do import (9p latency)
cd "$JARBAS_ROOT"
nix develop --command bash -c '
cd OpenJarvis
echo "########## UNINSTALL: detalhes ##########"
uv run pytest tests/install/test_uninstall.py -q --tb=short 2>&1 | grep -E "^E |FAILED|passed|failed" | head -30
echo ""
echo "########## TEMPO DE IMPORT (9p) ##########"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity" 2>&1 | tail -3
echo "########## pycache existe? ##########"
find src/openjarvis -name "__pycache__" -type d | wc -l
' 2>&1 | grep -v "^┌\|^│\|^└"
