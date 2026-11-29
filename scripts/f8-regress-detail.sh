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
uv run pytest tests/engine/test_cloud.py::TestOpenRouterToolForwarding tests/agents/test_loop_guard.py::TestLoopGuard::test_identical_calls_blocked tests/cli/test_skill_run_security.py::test_default_deny_blocks_real_shell_before_dispatch tests/engine/test_cloud_atlascloud.py::TestAtlasCloudGenerate::test_tool_calls_are_normalised -q --tb=short 2>&1 | grep -E "^E |FAILED|passed|failed" | head -30
' 2>&1 | grep -v "^┌\|^│\|^└"
