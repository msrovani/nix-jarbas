#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 1 — triagem: falhas sao ambientais ou reais?
cd "$JARBAS_ROOT"
nix develop --command bash -c '
cd OpenJarvis
echo "===== A) install/quickstart (22) ====="
uv run pytest tests/install/test_quickstart_prerequisites.py -q -x 2>&1 | tail -20
echo ""
echo "===== B) memory/test_sqlite (14) ====="
uv run pytest tests/memory/test_sqlite.py -q -x 2>&1 | tail -15
echo ""
echo "===== C) evals/datasets (6) ====="
uv run pytest "tests/evals/datasets/test_external_agent_datasets.py::test_external_provider_loads_and_iterates" -q -x 2>&1 | tail -12
' 2>&1 | grep -v "^┌\|^│\|^└"
