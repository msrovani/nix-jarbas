#!/usr/bin/env bash
D=$(find /nix/store -maxdepth 1 -type d -name 'nixos-*' | head -1)
M=$(find /nix/store -maxdepth 2 -path '*zram-generator*' -name '*.nix' 2>/dev/null | head -5)
echo "$M"
find /nix/store -maxdepth 2 -iname '*zram*' 2>/dev/null | head -5
