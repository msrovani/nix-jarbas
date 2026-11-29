#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 1 — verificação: uninstall(PATH) + import time com pycache em ext4
cd "$JARBAS_ROOT"
nix develop --command bash -c '
cd OpenJarvis
echo "########## 1. UNINSTALL ##########"
uv run pytest tests/install/test_uninstall.py -q --tb=line 2>&1 | tail -3
echo "########## 2. PYCACHE PREFIX ##########"
echo "PYTHONPYCACHEPREFIX=$PYTHONPYCACHEPREFIX"
echo "primeira execucao (compila pyc em ext4):"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
echo "segunda execucao (quente):"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
' 2>&1 | grep -v "^┌\|^│\|^└"
