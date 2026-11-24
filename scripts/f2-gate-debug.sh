#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
export OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server
uv run pytest "tests/memory/test_nsgdb_adapter.py::test_fact_duplicate_superseded_not_duplicated" "tests/memory/test_nsgdb_adapter.py::test_fact_supersede_marks_old_state_and_recall_sees_it" -q --tb=long 2>&1 | grep -E "^E |assert|FAILED|passed|failed" | head -25
' 2>&1 | grep -v "^┌\|^│\|^└"
