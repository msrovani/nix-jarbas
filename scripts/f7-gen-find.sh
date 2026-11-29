#!/usr/bin/env bash
G=$(nix eval --raw nixpkgs#nixos-generators.outPath 2>/dev/null)
echo "path: $G"
ls -la "$G" 2>&1 | head -8
ls "$G/bin" 2>&1 | head -5
grep -rn 'nixosGenerate' "$G" 2>/dev/null | head -3
