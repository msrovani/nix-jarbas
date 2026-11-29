#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

cd "$JARBAS_ROOT/OpenJarvis"
echo "=== pyproject 85-115 ==="
sed -n '85,115p' pyproject.toml
echo "=== fastapi import ==="
cd "$JARBAS_ROOT"
nix develop --command bash -c 'cd OpenJarvis && uv run python -c "import fastapi; print(fastapi.__version__)" 2>&1 | tail -3'
echo "=== pip list grep ==="
cd "$JARBAS_ROOT"
nix develop --command bash -c 'cd OpenJarvis && uv pip list 2>/dev/null | grep -iE "fastapi|uvicorn|pydantic" | head'
