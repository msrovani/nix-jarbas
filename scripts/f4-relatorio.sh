#!/usr/bin/env bash
# Fase 4 — relatório completo dos 13 anticorpos (todas as suites de gate)
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
export OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server
uv run pytest tests/gates/test_anticorpos_jarbas.py tests/memory/test_nsgdb_adapter.py tests/tools/test_shell_exec.py tests/engine/test_aether_engine.py -q 2>&1 | tail -4
' 2>&1 | grep -v "^┌\|^│\|^└"
