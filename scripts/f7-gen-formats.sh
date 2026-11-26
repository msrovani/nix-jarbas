#!/usr/bin/env bash
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS
G=$(nix eval --raw .#nixos-generators.outPath 2>/dev/null || true)
if [[ -z "$G" ]]; then
  G=$(nix flake prefetch github:nix-community/nixos-generators 2>/dev/null | grep -oE '/nix/store/[a-z0-9]+' | head -1 || true)
fi
echo "input path: $G"
nix path-info "$G" 2>/dev/null | head -1
ls "$G/formats" 2>/dev/null | head -30
