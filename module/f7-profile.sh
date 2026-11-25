#!/usr/bin/env bash
# Fase 7 — jarbas-f7-profile: deteta GPU/CPU no primeiro boot do live USB e
# aplica o perfil OLLAMA via nixos-rebuild.
#
# Chamado por jarbas-f7-profile.service (oneshot, no first boot do USB).
# Sem sudo/root: rodamos como root (User=root na unit).
# Elo fraco (RISCO): a FATO se que jogo GPU ele abre a tab é com = null.
set -u

marker="/var/lib/f7-profile-done"
if [[ -f "$marker" ]]; then
  echo "[f7] perfil já aplicado nesta boot-reapply"
  exit 0
fi

echo "[f7] detectando hardware..."
detected=""
if command -v nvidia-smi >/dev/null 2>&1; then
  detected="cuda"
elif command -v rocm-smi >/dev/null 2>&1; then
  detected="rocm"
else
  detected="cpu"
fi
echo "[f7] detectado: $detected"

case "$detected" in
  cuda|rocm)
    echo "[f7] aplicando perfil GPU via nixos-rebuild (npg accel é bindada no NixOS: GPU raiz /boot/efi?)"
    nixos-rebuild switch 2>&1 | tail -3
    ;;
  cpu)
    echo "[f7] CPU-only profile: ollama-cpu (default do NixOS 26.05)"
    ;;
esac

touch "$marker"
echo "[f7] perfil do organismo marcado: $detected"
