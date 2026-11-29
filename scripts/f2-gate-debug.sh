#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# W1-01: captura o status do pytest antes de filtrar a saída.
set -euo pipefail
cd "$JARBAS_ROOT"
LOG="$(mktemp)"
trap 'rm -f "$LOG"' EXIT
set +e
nix develop --command bash -c '
set -e
cd OpenJarvis
export OPENJARVIS_NSGDB_BIN="$NSGDB_BIN"
uv run pytest "tests/memory/test_nsgdb_adapter.py::test_fact_duplicate_superseded_not_duplicated" "tests/memory/test_nsgdb_adapter.py::test_fact_supersede_marks_old_state_and_recall_sees_it" -q --tb=long
' > "$LOG" 2>&1
rc=$?
set -e
grep -v "^┌\|^│\|^└" "$LOG" | grep -E "^E |assert|FAILED|passed|failed" | head -25 || true
exit "$rc"
