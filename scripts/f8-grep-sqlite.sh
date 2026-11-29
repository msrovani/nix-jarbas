#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 8 — grep sqlite classification (salvo nsgdb documentado)
cd "$JARBAS_ROOT"
echo "=== grep sqlite3/sqlite em src/ (.py) ==="
grep -riE 'sqlite3|sqlite' OpenJarvis/src --include='*.py' | wc -l
echo ""
echo "=== classificação ==="
echo "-- (a) estado interno ainda em SQLite:" 
grep -rl 'sqlite3' OpenJarvis/src --include='*.py' | sort
