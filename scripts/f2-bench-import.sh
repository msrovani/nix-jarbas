#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

free -m | head -3
cd "$JARBAS_ROOT"
nix develop --command bash -c '
cd OpenJarvis
echo "import bench 1:"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
echo "import bench 2:"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
echo "ps top memoria:"
ps aux --sort=-%mem | head -6
' 2>&1 | grep -E "^import|^real|^user|^sys|MiB Mem|^[A-Za-z].*  [0-9.]+%?" | head -14
