#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — boot da ISO com TELA GRÁFICA visível no Windows (WSLg ou VNC)
set -u
cd "$JARBAS_ROOT"

ISO=$(readlink scripts/jarvis-live.iso-link)
ISO_FILE="$ISO/iso/$(ls "$ISO/iso/" | grep '\.iso$' | head -1)"

pkill -f qemu-system-x86_64 2>/dev/null || true
sleep 2

# WSLg: Wayland socket em /mnt/wslg/
export WAYLAND_DISPLAY="wayland-0"
export XDG_RUNTIME_DIR="/mnt/wslg/runtime-dir"
export DISPLAY=":0"

echo "WSLg: WAYLAND_DISPLAY=$WAYLAND_DISPLAY DISPLAY=$DISPLAY"
ls "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" 2>&1

echo ""
echo "=== boot QEMU com tela gráfica (deve abrir janela no Windows) ==="
echo "Se não abrir janela, VNC disponível em localhost:5900"

nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
  -enable-kvm \
  -m 4096 \
  -smp 2 \
  -cdrom "$ISO_FILE" \
  -boot d \
  -display gtk,gl=off \
  -vnc :1 \
  2>&1 | head -5

echo ""
echo "Se GTK falhou, VNC em localhost:5901 (segunda tela de fallback)"
