# lab-nix-offline.nix — substituters off no lab VM (host e guest).
#
# NÃO define `nix.nixPath`/`nix.registry`: no nix 2.35 do guest, forçar
# `pkgs.path` (interpolado no nix.nixPath -> environment.sessionVariables
# -> etc source) DISPARA uma cópia do source inteiro do nixpkgs para a
# store (~500 MB) e estoura o disco do guest ("No space left on device"
# no trace do nix.nixPath). O `nixos-rebuild` da Fase 2 resolve
# `<nixpkgs/nixos>` pelo NIX_PATH injetado no ENV da unit
# (services.jarbasCortexRing.nixPath em module/lab-services.nix) — caminho
# que não passa por semântica de path do eval.
{ lib, pkgs, ... }:
{
  nix.settings.substituters = lib.mkForce [ ];
  nix.settings.hashed-mirrors = lib.mkForce [ ];
}
