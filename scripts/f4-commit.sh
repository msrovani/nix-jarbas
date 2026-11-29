#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 4 — commits (JARBAS + patches no clone)
set -u
echo "=== JARBAS (repo do organismo) ==="
cd "$JARBAS_ROOT"
git add -A
git commit -q -m "Fase 4: 13 anticorpos verdes + I2 (recall(path=*) injeta regra e roda gate)"
git log --oneline | head -1
echo "=== patches no clone OpenJarvis (loop_guard, cloud, frontend, gates) ==="
cd "$JARBAS_ROOT/OpenJarvis"
git add -A
git commit -q -m "JARBAS Fase 4: LoopGuard deterministico (#1173), tool_calls flat em OpenRouter/AtlasCloud (#1088), authHeaders central no desktop (#1172), gates de anticorpos"
git log --oneline | head -1
git status --porcelain | wc -l
