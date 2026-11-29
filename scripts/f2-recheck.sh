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
uv run pytest "tests/learning/routing/test_complexity.py::TestScoreComplexity::test_repeated_opening_word_does_not_block_scoring" tests/tools/test_tool_timeout.py -q 2>&1 | tail -5
' 2>&1 | grep -v "^┌\|^│\|^└"
