# cortex-nix-ring.nix — re-export de compatibilidade (NX.1 consolidado).
#
# NÃO define opções, units nem lógica. Existe apenas porque
# `module/configuration.nix` e `flake.nix` (liveModules) importam
# `./cortex-nix-ring.nix` — os dois layouts precisam deste nome de arquivo.
#
# Autoridade única do anel:
#   - consumidor privilegiado: nix/modules/cortex-nix-ring.nix
#     (`nosd-nix-apply`, `nosd-nix-rollback`, watchers de /var/lib/nosd)
#   - produtor único dos request files: python/jarbas_system0/nix_ring_gate.py
#
# Este arquivo procura o módulo real em dois layouts:
#   ../nix/modules/cortex-nix-ring.nix  — checkout (module/ ao lado de nix/)
#   ./nix/modules/cortex-nix-ring.nix   — deploy achatado em /etc/nixos/
#     (os scripts de deploy copiam nix/modules/ para /etc/nixos/nix/modules/).
{ lib, ... }:
let
  candidates = [
    ../nix/modules/cortex-nix-ring.nix
    ./nix/modules/cortex-nix-ring.nix
  ];
  target = lib.findFirst builtins.pathExists null candidates;
in
if target == null then
  throw ''
    cortex-nix-ring.nix: nix/modules/cortex-nix-ring.nix não encontrado.
    O anel NX.1 tem uma única implementação: copie nix/modules/ para
    /etc/nixos/nix/modules/ (scripts/f2-wire-organismo.sh e f3-rebuild.sh
    fazem isso) antes do nixos-rebuild.
  ''
else
  {
    imports = [ target ];
  }
