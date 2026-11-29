#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 1 — .venv -> ext4 (stat de ~1500 modulos a 8ms/9p = 13s de import).
# Fonte continua em /mnt/c (editavel pelo Windows); so o venv muda.
set -euo pipefail
cd "$JARBAS_ROOT/OpenJarvis"
export UV_PROJECT_ENVIRONMENT=/home/nixos/jarbas-venv

echo "=== 1. sync venv em ext4 ==="
uv sync --extra dev --extra framework-comparison --extra server 2>&1 | tail -3

echo "=== 2. maturin develop (incremental no target/) ==="
uv run maturin develop -m rust/crates/openjarvis-python/Cargo.toml 2>&1 | tail -3

echo "=== 3. .venv vira symlink p/ ext4 ==="
rm -rf .venv
ln -s /home/nixos/jarbas-venv .venv
ls -la .venv

echo "=== 4. bench import (2x) ==="
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"

echo "=== 5. smoke: uv run + pytest quick ==="
uv run python -c "import openjarvis, fastapi; print('imports OK')"
