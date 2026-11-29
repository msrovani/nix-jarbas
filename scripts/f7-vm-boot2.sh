#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — boot da ISO do JARBAS em QEMU/KVM (headless, log serial, long-run)
set -u
cd "$JARBAS_ROOT"

ISO=$(readlink scripts/jarvis-live.iso-link)
ISO_FILE="$ISO/iso/$(ls "$ISO/iso/" | grep '\.iso$' | head -1)"
LOG=/tmp/jarvis-vm-console.log

# mata instância anterior se existir
pkill -f qemu-system-x86_64 2>/dev/null || true
sleep 2

echo "=== boot QEMU (headless, serial→$LOG) ==="
nohup nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
  -enable-kvm \
  -m 4096 \
  -smp 2 \
  -cdrom "$ISO_FILE" \
  -boot d \
  -nographic \
  -serial file:$LOG \
  -display none \
  > /tmp/qemu-stdout.log 2>&1 &
echo "QEMU PID: $!"

echo "aguardando boot completo (180s)..."
sleep 180

echo ""
echo "=== serviços do organismo no live? ==="
tail -80 "$LOG" 2>/dev/null | grep -iE "Started|Reached|ollama|jarvis|aether|f7-profile|model-fit|nixos|login" | tail -20

echo ""
echo "=== últimas 10 linhas do console ==="
tail -10 "$LOG" 2>/dev/null
