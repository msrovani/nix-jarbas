#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 1 — verificação pós-fix: quickstart(LF+PATH), uninstall(LF), openai_compat(OLLAMA_HOST), complexity(solo)
cd "$JARBAS_ROOT"
nix develop --command bash -c '
cd OpenJarvis
echo "########## 1. QUICKSTART ##########"
uv run pytest tests/install/test_quickstart_prerequisites.py -q --tb=line 2>&1 | tail -4
echo "########## 2. UNINSTALL ##########"
uv run pytest tests/install/test_uninstall.py -q --tb=line 2>&1 | tail -4
echo "########## 3. OPENAI_COMPAT_TOOLS ##########"
uv run pytest tests/engine/test_openai_compat_tools.py -q --tb=line 2>&1 | tail -4
echo "########## 4. COMPLEXITY (solo) ##########"
uv run pytest "tests/learning/routing/test_complexity.py::TestScoreComplexity::test_repeated_opening_word_does_not_block_scoring" -q --tb=line 2>&1 | tail -4
' 2>&1 | grep -v "^┌\|^│\|^└"
