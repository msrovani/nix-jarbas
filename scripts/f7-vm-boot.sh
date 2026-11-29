#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — boot da ISO do JARBAS em QEMU/KVM (teste antes do USB real)
set -u
cd "$JARBAS_ROOT"

ISO=$(readlink scripts/jarvis-live.iso-link)
echo "ISO: $ISO"

# 4GB RAM · 2 vCPU · KVM · console serial → log (headless)
nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
  -enable-kvm \
  -m 4096 \
  -smp 2 \
  -cdrom "$ISO/iso/$(ls "$ISO/iso/" | grep '\.iso$' | head -1)" \
  -boot d \
  -nographic \
  -serial file:/tmp/jarvis-vm-console.log \
  -display none \
  -no-reboot \
  &
QPID=$!
echo "QEMU PID: $QPID"

echo "aguardando boot (90s)..."
sleep 90

echo ""
echo "=== console (últimas 40 linhas) ==="
tail -40 /tmp/jarvis-vm-console.log 2>/dev/null || echo "(sem console ainda)"

echo ""
echo "=== qemu vivo? ==="
kill -0 $QPID 2>/dev/null && echo "sim" || echo "não"
