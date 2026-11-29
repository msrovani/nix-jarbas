#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 4 — registrar trigger rules (backend parado: o adapter segura o arquivo)
set -u
systemctl stop jarvis-backend
sleep 2
su nixos -c "cd '$JARBAS_ROOT' && OPENJARVIS_NSGDB_BIN='$NSGDB_BIN' nix develop --command bash -c \"cd OpenJarvis && uv run python ../scripts/f4-register-triggers.py\"" 2>&1 | tail -16
systemctl start jarvis-backend
sleep 5
systemctl is-active jarvis-backend
curl -s -m 10 http://127.0.0.1:8000/health; echo
