#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — extrair kernel+initrd da ISO via bsdtar no devshell (sem mount)
set -u
cd "$JARBAS_ROOT"

ISO=$(readlink scripts/jarvis-live.iso-link)
ISO_FILE="$ISO/iso/$(ls "$ISO/iso/" | grep '\.iso$' | head -1)"
WORK=/tmp/jarvis-vm

rm -rf "$WORK"
mkdir -p "$WORK"

echo "=== extraindo boot/ da ISO via bsdtar (nix develop tem libarchive?) ==="
nix develop --command bash -c '
ISO_FILE="'"$ISO_FILE"'"
WORK="'"$WORK"'"
# tentar bsdtar primeiro
if command -v bsdtar &>/dev/null; then
  echo "bsdtar"
  bsdtar -xf "$ISO_FILE" -C "$WORK" boot/ 2>&1 | head -3
else
  echo "sem bsdtar — tentando python com pycdlib?"
  uv run python -c "
import sys
try:
    import pycdlib
    iso = pycdlib.PyCdlib()
    iso.open(\"$ISO_FILE\")
    for path, dirlist, filelist in iso.walk(\"/boot\"):
        for f in filelist:
            iso.extract_file(path + \"/\" + f, \"$WORK/boot/\" + f)
    iso.close()
    print(\"extraído via pycdlib\")
except ImportError:
    print(\"pycdlib não instalado\")
    sys.exit(1)
" 2>&1
fi
ls "$WORK/boot/" 2>/dev/null || echo "(vazio)"
'

echo "=== resultado ==="
ls -la "$WORK/boot/" 2>/dev/null || echo "(boot/ não extraído)"

KERNEL=$(find "$WORK/boot" -name 'bzImage*' -o -name 'vmlinuz*' 2>/dev/null | head -1)
INITRD=$(find "$WORK/boot" -name 'initrd*' 2>/dev/null | head -1)
echo "KERNEL: $KERNEL"
echo "INITRD: $INITRD"
