#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — rebuild ISO com auto-login + reboot da VM gráfica
set -u
cd "$JARBAS_ROOT"

echo "=== matando QEMU anterior ==="
pkill -f qemu-system-x86_64 2>/dev/null || true
sleep 2

echo "=== rebuild ISO com auto-login (jarbas, sem senha) ==="
git add -A
nix build .#nixosConfigurations.jarvis-live -o scripts/jarvis-live.iso-link 2>&1 | tail -3

ISO=$(readlink scripts/jarvis-live.iso-link)
ISO_FILE="$ISO/iso/$(ls "$ISO/iso/" | grep '\.iso$' | head -1)"
echo "ISO nova: $ISO_FILE"

echo ""
echo "=== boot da VM com tela gráfica (WSLg → janela no Windows) ==="
export WAYLAND_DISPLAY="wayland-0"
export XDG_RUNTIME_DIR="/mnt/wslg/runtime-dir"
export DISPLAY=":0"

nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
  -enable-kvm \
  -m 4096 \
  -smp 2 \
  -cdrom "$ISO_FILE" \
  -boot d \
  -display gtk,gl=off \
  -vnc :1 \
  2>&1 | head -5
