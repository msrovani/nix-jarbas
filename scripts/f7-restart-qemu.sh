#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Restart QEMU VNC (websockify já vivo)
set -u
cd "$JARBAS_ROOT"

pkill -f qemu-system-x86_64 2>/dev/null || true
sleep 2

ISO_LINK=scripts/jarvis-live.iso-link
ISO_DIR=$(readlink "$ISO_LINK")
ISO_FILE="$ISO_DIR/iso/$(ls "$ISO_DIR/iso/" | grep '\.iso$' | head -1)"

nohup nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
  -enable-kvm -m 4096 -smp 2 \
  -cdrom "$ISO_FILE" -boot d \
  -display none -vnc :0 \
  </dev/null > /tmp/qemu-vm.log 2>&1 &
QPID=$!
disown

sleep 4
if kill -0 $QPID 2>/dev/null; then
  echo "✅ QEMU RODANDO (PID $QPID) — VNC :0 ativo"
else
  echo "❌ QEMU morreu"
  cat /tmp/qemu-vm.log | tail -5
fi
echo ""
echo "websockify: $(ss -tln | grep -c 6080) listening"
echo "VNC: $(ss -tln | grep -c 5900) listening"
