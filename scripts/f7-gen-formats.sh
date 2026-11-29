#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

set -u
cd "$JARBAS_ROOT"
G=$(nix eval --raw .#nixos-generators.outPath 2>/dev/null || true)
if [[ -z "$G" ]]; then
  G=$(nix flake prefetch github:nix-community/nixos-generators 2>/dev/null | grep -oE '/nix/store/[a-z0-9]+' | head -1 || true)
fi
echo "input path: $G"
nix path-info "$G" 2>/dev/null | head -1
ls "$G/formats" 2>/dev/null | head -30
