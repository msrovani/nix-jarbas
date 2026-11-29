#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 7 — VM screen no BROWSER (noVNC: QEMU→VNC→websockify→HTTP)
# O usuário abre http://localhost:6080 e vê a tela da VM direto no browser!
set -u
cd "$JARBAS_ROOT"

pkill -f qemu-system-x86_64 2>/dev/null || true
pkill -f websockify 2>/dev/null || true
sleep 2

ISO_LINK=scripts/jarvis-live.iso-link
ISO_DIR=$(readlink "$ISO_LINK")
ISO_FILE="$ISO_DIR/iso/$(ls "$ISO_DIR/iso/" | grep '\.iso$' | head -1)"

echo "=== 1. QEMU com VNC interno (:0 = 5900) ==="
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
echo "QEMU PID: $QPID"
sleep 3
kill -0 $QPID 2>/dev/null && echo "QEMU ✓" || { echo "QEMU morreu"; exit 1; }

echo ""
echo "=== 2. noVNC (websockify + web client) ==="
# noVNC via pip (websockify incluso)
uv tool install noVNC 2>/dev/null || true
NOVNC=~/.local/share/uv/tools/novnc/share/novnc
if [ ! -d "$NOVNC" ]; then
  # fallback: pip install noVNC ou clone
  pip install websockify 2>/dev/null
  NOVNC=/tmp/novnc
  if [ ! -d "$NOVNC" ]; then
    git clone --depth 1 https://github.com/novnc/noVNC.git "$NOVNC" 2>/dev/null
  fi
fi

echo "noVNC dir: $NOVNC"
ls "$NOVNC" 2>/dev/null | head -5

echo ""
echo "=== 3. websockify: VNC(5900) → WebSocket(6080) + noVNC web ==="
nohup nix develop --command bash -c '
export PATH="/home/nixos/.local/bin:$PATH"
websockify --web /tmp/novnc 6080 localhost:5900
' </dev/null > /tmp/websockify.log 2>&1 &
WPID=$!
disown
echo "websockify PID: $WPID"
sleep 3
kill -0 $WPID 2>/dev/null && echo "websockify ✓" || { echo "websockify morreu"; cat /tmp/websockify.log | tail -5; }

echo ""
echo "════════════════════════════════════════════"
echo "  ABRE NO BROWSER: http://localhost:6080"
echo "════════════════════════════════════════════"
