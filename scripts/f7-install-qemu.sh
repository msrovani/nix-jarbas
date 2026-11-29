#!/usr/bin/env bash
# Instala qemu_kvm no profile do usuário nixos (via nix-channel nixos-26.05)
nix-env -iA qemu_kvm -f channel:nixos 2>&1 | tail -3
echo "=== test ==="
ls ~/.nix-profile/bin/qemu-system-x86_64 2>&1
~/.nix-profile/bin/qemu-system-x86_64 --version 2>&1 | head -1
