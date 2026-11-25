#!/usr/bin/env bash
# Fase 4 — registrar trigger rules (backend parado: o adapter segura o arquivo)
set -u
systemctl stop jarvis-backend
sleep 2
su nixos -c 'cd /mnt/c/Users/msrov/Documents/JARBAS && nix develop --command bash -c "cd OpenJarvis && OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server uv run python ../scripts/f4-register-triggers.py"' 2>&1 | tail -16
systemctl start jarvis-backend
sleep 5
systemctl is-active jarvis-backend
curl -s -m 10 http://127.0.0.1:8000/health; echo
