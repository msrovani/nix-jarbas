#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — boot da ISO com console serial forçado (log contínuo no ttyS0)
set -u
cd "$JARBAS_ROOT"

ISO=$(readlink scripts/jarvis-live.iso-link)
ISO_FILE="$ISO/iso/$(ls "$ISO/iso/" | grep '\.iso$' | head -1)"
LOG=/tmp/jarvis-vm-console.log

pkill -f qemu-system-x86_64 2>/dev/null || true
sleep 2

# console=ttyS0 força TODOS os outputs para o serial (que estamos logando)
nohup nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
  -enable-kvm \
  -m 4096 \
  -smp 2 \
  -cdrom "$ISO_FILE" \
  -boot d \
  -nographic \
  -append "console=ttyS0,115200n8" \
  -serial file:$LOG \
  -display none \
  > /tmp/qemu-stdout.log 2>&1 &
echo "QEMU PID: $!"
echo "console serial → $LOG"
echo "aguardando boot completo (240s)..."
sleep 240

echo ""
echo "=== serviços do organismo no live? ==="
grep -iE "Started|Reached|ollama|jarvis|aether|f7-profile|model-fit|nixos-rebuild|login:|nixos login" "$LOG" 2>/dev/null | tail -20

echo ""
echo "=== últimas 15 linhas do console ==="
tail -15 "$LOG" 2>/dev/null
