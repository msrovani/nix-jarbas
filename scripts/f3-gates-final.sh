#!/usr/bin/env bash
# Fase 3 — gates finais: engine aether + adapter nsgdb + shell_exec (#1332)
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
export OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server
uv run pytest tests/engine/test_aether_engine.py tests/memory/test_nsgdb_adapter.py tests/tools/test_shell_exec.py -q 2>&1 | tail -5
' 2>&1 | grep -v "^┌\|^│\|^└"
