#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

cd "$JARBAS_ROOT"
nix develop --command bash -c '
cd OpenJarvis
uv run python ../scripts/jarbas-intelligence.py \
  --run "Escreva uma funcao python fizzbuzz(n) que retorna uma lista de 1 a n seguindo as regras do fizzbuzz. Responda apenas o codigo." \
  --purpose codigo --show 2>&1 | tail -16
echo "=== STATUS ==="
uv run python ../scripts/jarbas-intelligence.py --status 2>&1 | tail -7
' 2>&1 | grep -v "^┌\|^│\|^└"
