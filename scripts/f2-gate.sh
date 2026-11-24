#!/usr/bin/env bash
# Fase 2 — rodar os testes-gate do adapter nsgdb
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
export OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server
uv run pytest tests/memory/test_nsgdb_adapter.py -q --tb=short 2>&1 | tail -35
' 2>&1 | grep -v "^┌\|^│\|^└"
