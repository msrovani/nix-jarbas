#!/usr/bin/env bash
set -u
# pega o caminho da source do nixpkgs ja no store
P=$(nix eval --raw nixpkgs#outPath 2>/dev/null || nix flake prefetch github:NixOS/nixpkgs 2>/dev/null | grep -oE '/nix/store/[a-z0-9]+-[a-zA-Z0-9.-]+' | head -1)
echo "nixpkgs: $P"
# busca modulo zram dentro da source
find "$P" -maxdepth 4 -iname '*zram*' 2>/dev/null | head -5
