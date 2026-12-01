# ai-managed.nix — superfície declarativa gerenciada pelo anel NX.1 (JARBAS).
#
# Este arquivo é a única parte de /etc/nixos que o anel pode reescrever.
# O pipeline two-phase é:
#   propose/stage -> nix-apply.request (Fase 1: build-vm + nixos-rebuild build,
#   SEM ativação — `test` rodava activationScripts como root antes do veredito)
#   -> veredito AETHER (authority=255/Act/effect_allowed==true + x-aether-hitl)
#   -> nix-confirm.request (Fase 2: nixos-rebuild switch, TTL 600s + recibo HMAC)
#
# Allowlist conservadora (enforçada pelo gate de controle):
#   environment.systemPackages, hardware.firmware, boot.kernelModules,
#   services.nosd.*, jarbas.cortexRing.models
#
# Negado (fail-closed): boot.loader, fileSystems, services.openssh,
# networking.firewall, systemd, users, security, nix, swapDevices.
{ lib, ... }:

{
  # environment.systemPackages = [ ];
  # boot.kernelModules = [ "coretemp" ];
  # hardware.firmware = [ ];
  # services.nosd.enable = true;
  # jarbas.cortexRing.models = [ ./models/ ];
}
