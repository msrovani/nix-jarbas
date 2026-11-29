#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# PyC thrash? (.so custoso?) — marca o prefixo, importa, ve o que regravou
cd "$JARBAS_ROOT/OpenJarvis"
export PYTHONPYCACHEPREFIX="${XDG_CACHE_HOME:-$HOME/.cache}/jarbas/pycache"

find "$PYTHONPYCACHEPREFIX" -name '*.pyc' -mmin -1 | wc -l > /tmp/changed_before.txt
echo "pycs alterados nos ultimos 1min ANTES: $(cat /tmp/changed_before.txt)"

echo "== import 1 (depois da marca):"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"

echo "pycs regravados durante import1: $(find "$PYTHONPYCACHEPREFIX" -name '*.pyc' -mmin -1 | wc -l)"

echo "== import 2:"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"

echo "== pydantic sozinho:"
time .venv/bin/python -c "import pydantic"
echo "== openai sozinho:"
time .venv/bin/python -c "import openai"
echo "== openjarvis top sozinho:"
time .venv/bin/python -c "import openjarvis"
