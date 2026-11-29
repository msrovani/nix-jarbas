#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — boot da ISO VNC (nohup + disown para sobreviver ao shell)
set -u
cd "$JARBAS_ROOT"

pkill -f qemu-system-x86_64 2>/dev/null || true
sleep 2

ISO_LINK=scripts/jarvis-live.iso-link
ISO_DIR=$(readlink "$ISO_LINK")
ISO_FILE="$ISO_DIR/iso/$(ls "$ISO_DIR/iso/" | grep '\.iso$' | head -1)"

# nohup + disown → sobrevive ao exit do wsl.exe
nohup nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
  -enable-kvm \
  -m 4096 \
  -smp 2 \
  -cdrom "$ISO_FILE" \
  -boot d \
  -display none \
  -vnc :0 \
  </dev/null > /tmp/qemu.log 2>&1 &
QPID=$!
disown
echo "QEMU PID: $QPID (VNC localhost:5900)"
sleep 5

if kill -0 $QPID 2>/dev/null; then
  echo "✅ QEMU RODANDO — acesse localhost:5900 com um VNC viewer"
else
  echo "❌ QEMU morreu"
  cat /tmp/qemu.log | tail -5
fi
