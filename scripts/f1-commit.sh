#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 1 — commit dos scripts + flake (limpa "Git tree is dirty" do nix)
set -u
cd "$JARBAS_ROOT"
git add -A
git commit -q -m "Fase 1: triagem 136->0 falhas (PATH/OLLAMA_HOST/unzip/pycache/venv-ext4), services.nix npm+frontdir" 2>&1 | head -2
git log --oneline | head -2
git status --porcelain | wc -l
