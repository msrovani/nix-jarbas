#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

cd "$JARBAS_ROOT/OpenJarvis"
echo "=== .so no venv (top12 por tamanho) ==="
find .venv -name '*.so' -printf '%s %p\n' 2>/dev/null | sort -rn | head -12 | awk '{printf "%8.1f MB  %s\n", $1/1048576, $2}'
echo "=== total ==="
find .venv -name '*.so' -printf '%s\n' 2>/dev/null | awk '{s+=$1} END {printf "%.1f MB\n", s/1048576}'
echo "=== openjarvis_rust: debug? ==="
ls -la .venv/lib/python3.12/site-packages/ | grep -i rust
