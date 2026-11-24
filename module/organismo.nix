# Modulo JARBAS — organismo: serviços do assistente no NixOS
# Importado por configuration.nix (Fase 0: ollama + estado declarado).
# Fase 1+: jarvis-backend/frontend, nsgdb, aether-daemon (units systemd
# com hardening: ProtectSystem=strict, StateDirectory=).
{ config, lib, pkgs, ... }:

{
  # Estado do organismo em dir declarado — Fase 7 liga isto ao /persist
  # (impermanence): memória, traces e telemetria viajam na USB.
  # Nota: NixOS-WSL usa grupo "users" (não "nixos") como primário do user nixos.
  systemd.tmpfiles.rules = [
    "d /var/lib/jarbas 0750 nixos users -"
    "d /var/lib/jarbas/traces 0750 nixos users -"
    "d /var/lib/jarbas/telemetry 0750 nixos users -"
    "d /var/lib/jarbas/nsgdb 0750 nixos users -"
    # WSL gera wsl-mnt-guard.service com ExecStart=/bin/true, mas NixOS nao
    # tem /bin/true (nao-FHS) -> 203/EXEC. Symlink resolve sem hack sujo.
    "L+ /bin/true - - - - /run/current-system/sw/bin/true"
  ];
}
