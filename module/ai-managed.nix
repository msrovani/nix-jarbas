# ai-managed.nix — superfície declarativa que o anel do JARBAS pode reescrever.
#
# Este arquivo é a única parte de /etc/nixos que o organismo toca. Ele é
# incluído por `module/configuration.nix` via `builtins.pathExists` e
# substituído apenas pelo pipeline de `scripts/nx-ring.py`:
#
#   validate (allowlist) -> build-vm -> token HITL (authority 255)
#     -> instalação atômica -> switch -> guard de 30 s (rollback automático)
#
# A allowlist aceita somente:
#   environment.systemPackages, hardware.firmware,
#   boot.kernelModules (lista não-crítica), services.nosd.*,
#   jarbas.cortexRing.models
#
# Tudo o mais (boot.loader, fileSystems, networking, services.openssh,
# systemd, users, security, nix.settings, imports) é recusado na validação.
{ lib, ... }:

{
  # environment.systemPackages = [ ];
  # boot.kernelModules = [ "coretemp" ];
  # hardware.firmware = [ ];
  # services.nosd.enable = true;
  # jarbas.cortexRing.models = [ ./models/ ];
}
