#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Onde vao os segundos do import? (importtime + pyc reuse + startup)
cd "$JARBAS_ROOT/OpenJarvis"
export PYTHONPYCACHEPREFIX="${XDG_CACHE_HOME:-$HOME/.cache}/jarbas/pycache"

echo "== pycs no prefix: $(find "$PYTHONPYCACHEPREFIX" -name '*.pyc' 2>/dev/null | wc -l)"
echo "== startup (python -c pass):"
time .venv/bin/python -c "pass"
echo "== top15 modulos por tempo acumulado:"
.venv/bin/python -X importtime -c "import openjarvis.learning.routing.complexity" 2>&1 \
  | awk -F'|' 'NR>1 {gsub(/ /,"",$2); print $2"\t"$3}' | sort -rn | head -15
echo "== total importtime:"
.venv/bin/python -X importtime -c "import openjarvis.learning.routing.complexity" 2>&1 | tail -1
