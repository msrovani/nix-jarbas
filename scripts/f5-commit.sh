#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

set -u
echo "=== JARBAS ==="
cd "$JARBAS_ROOT"
git add -A
git commit -q -m "Fase 5: ciclo cycle-f5-20261125 executado (docs + metrics + scripts)"
git log --oneline | head -2
echo "=== CLONE OpenJarvis ==="
cd "$JARBAS_ROOT/OpenJarvis"
git add -A
git commit -q -m "JARBAS Fase 5: nenhum patch de codigo (fase de auto-melhoria: gates canonos)"
git status --porcelain | wc -l
