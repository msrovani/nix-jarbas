#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

echo "=== throughput leitura (10MB do .venv) ==="
time dd if="$JARBAS_ROOT/OpenJarvis/.venv/lib/python3.12/site-packages/openjarvis_rust/openjarvis_rust.cpython-312-x86_64-linux-gnu.so" of=/dev/null bs=1M count=10 2>&1 | tail -1
echo "=== stat latency: 200 stats de arquivos ==="
time (for f in $(find "$JARBAS_ROOT/OpenJarvis/src/openjarvis/core" -name "*.py" | head -100; find "$JARBAS_ROOT/OpenJarvis/src/openjarvis/agents" -name "*.py" | head -100); do stat -c %s "$f" > /dev/null; done)
echo "=== stat via ext4 (controle) ==="
time (for f in $(find /nix/store -maxdepth 2 -name "*.so" 2>/dev/null | head -200); do stat -c %s "$f" > /dev/null 2>/dev/null; done)
