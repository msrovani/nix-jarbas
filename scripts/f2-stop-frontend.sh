#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

systemctl stop jarvis-frontend
sleep 3
pkill -9 -f 'vite --host' 2>/dev/null
pkill -9 -f 'npm run dev' 2>/dev/null
sleep 3
echo "=== processos node restantes ==="
ps -ef | grep -E "vite|npm" | grep -v grep | wc -l
echo "=== import bench apos parar frontend ==="
cd "$JARBAS_ROOT"
nix develop --command bash -c '
cd OpenJarvis
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
' 2>&1 | grep real
echo "=== D-state? ==="
ps -ef | awk '$8 ~ /jarvis/ {print $8, $9, $10}' | head -4
