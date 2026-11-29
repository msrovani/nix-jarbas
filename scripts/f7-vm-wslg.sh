#!/usr/bin/env bash
# Fase 7 — boot da ISO JARBAS com janela real no Windows via WSLg (X11/XWayland).
#
# Diferença para f7-vm-gui.sh: força GDK_BACKEND=x11 (o GTK falha no backend
# Wayland dentro da NixOS-WSL) e usa o socket /tmp/.X11-unix/X0 do WSLg.
# Rodar como: wsl.exe -d NixOS -- bash /tmp/run-jarbas-vm.sh
set -u

ISO_LINK="${ISO_LINK:-/tmp/jarvis-live-link}"
ISO_DIR=$(readlink -f "$ISO_LINK")
ISO_FILE=$(ls "$ISO_DIR"/iso/*.iso 2>/dev/null | head -1)
if [ -z "${ISO_FILE:-}" ] || [ ! -f "$ISO_FILE" ]; then
  echo "ISO não encontrada em $ISO_DIR/iso/" >&2
  exit 1
fi

LOG="${LOG:-/tmp/qemu-jarbas.log}"
export DISPLAY="${DISPLAY:-:0}"
unset WAYLAND_DISPLAY
export GDK_BACKEND=x11

if [ ! -S /tmp/.X11-unix/X0 ]; then
  echo "WSLg X11 socket ausente (/tmp/.X11-unix/X0)" >&2
  exit 2
fi

pkill -x qemu-system-x86 2>/dev/null || true
sleep 1

echo "ISO: $ISO_FILE"
setsid nohup nix shell nixpkgs#qemu_kvm -c qemu-system-x86_64 \
  -enable-kvm \
  -m 4096 \
  -smp 2 \
  -cdrom "$ISO_FILE" \
  -boot d \
  -display gtk,gl=off \
  -vnc :1 \
  </dev/null >"$LOG" 2>&1 &
QPID=$!
echo "QEMU wrapper PID: $QPID"
sleep 15

echo "--- log:"
tail -5 "$LOG" 2>/dev/null
if pgrep -x qemu-system-x86 >/dev/null; then
  echo "ALIVE: QEMU rodando (janela WSLg; VNC também em localhost:5901)"
else
  echo "DEAD: QEMU não está rodando"
fi
