#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 2 — commit do fix do probe no repo nsgdb
set -u
cd "$NSGDB_DIR"
echo "=== status antes ==="
git status --porcelain | head -5
# identidade local do repo (o resto dos M ficam sem stage — só o fix entra)
git config user.name "JARBAS"
git config user.email "jarbas@local"
git add examples/mcp_server.rs
git commit -q -m "fix(mcp): probe do if_exists ignorava scope - memórias escopadas nunca eram achadas

O probe de equivalência (if_exists=add|reinforce|supersede|reject) usava
recall_entities/recall_lexical SEM scope (doutrina null-scoping: sem scope
= só globais), então if_exists nunca disparava para memórias com scope.
Usar as variantes recall_entities_scoped/recall_lexical_scoped com o scope
do pedido. Encontrado pelo adapter I1 do JARBAS (gate #1074/#1189)."
git log --oneline | head -2
