#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — boot da ISO bypassando ISOLINUX (kernel+initrd extraídos + console serial)
set -u
cd "$JARBAS_ROOT"

ISO=$(readlink scripts/jarvis-live.iso-link)
ISO_FILE="$ISO/iso/$(ls "$ISO/iso/" | grep '\.iso$' | head -1)"
LOG=/tmp/jarvis-vm-console.log
WORK=/tmp/jarvis-vm

pkill -f qemu-system-x86_64 2>/dev/null || true
sleep 2
rm -rf "$WORK"
mkdir -p "$WORK"

echo "=== extraindo kernel+initrd da ISO ==="
nix develop --command bash -c '
ISO_FILE="'"$ISO_FILE"'"
WORK="'"$WORK"'"
# montar iso via 9p/loop não dá; usar xorriso/7z? extract com bsdtar
if command -v bsdtar &>/dev/null; then
  bsdtar -xf "$ISO_FILE" -C "$WORK" boot/ 2>/dev/null
elif command -v 7z &>/dev/null; then
  7z x -o"$WORK" "$ISO_FILE" boot/ 2>/dev/null
else
  # fallback: mount loop
  mkdir -p /mnt/iso
  mount -o loop "$ISO_FILE" /mnt/iso 2>/dev/null
  cp -r /mnt/iso/boot "$WORK/"
  umount /mnt/iso
fi
ls "$WORK/boot/"
'
ls "$WORK/boot/" 2>/dev/null || echo "(boot/ não extraído)"

# achar kernel + initrd
KERNEL=$(find "$WORK/boot" -name 'bzImage*' -o -name 'vmlinuz*' 2>/dev/null | head -1)
INITRD=$(find "$WORK/boot" -name 'initrd*' 2>/dev/null | head -1)
echo "KERNEL: $KERNEL"
echo "INITRD: $INITRD"

# root= é o ISO cdrom (nixos store é squashfs dentro do iso)
echo "=== boot QEMU com console serial forçado ==="
nohup nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
  -enable-kvm \
  -m 4096 \
  -smp 2 \
  -kernel "$KERNEL" \
  -initrd "$INITRD" \
  -append "console=ttyS0,115200n8 boot.shell_debug" \
  -cdrom "$ISO_FILE" \
  -nographic \
  -serial file:$LOG \
  -display none \
  > /tmp/qemu-stdout.log 2>&1 &
echo "QEMU PID: $!"
echo "aguardando boot completo (240s)..."
sleep 240

echo ""
echo "=== serviços do organismo no live? ==="
grep -iE "Started|Reached|ollama|jarvis|aether|f7-profile|model-fit|login" "$LOG" 2>/dev/null | tail -25

echo ""
echo "=== últimas 10 linhas ==="
tail -10 "$LOG" 2>/dev/null
