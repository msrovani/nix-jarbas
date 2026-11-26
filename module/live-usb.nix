# module/live-usb.nix — config de boot do live USB (Fase 7, PLANO-JARBAS §7)
#
# Deltas reais entregues:
#   1. **zram**: swap comprimido na low-mem boot do live (sem specialias).
#   2. **primeiro boot — detectar GPU/CPU e aplicar perfil via nixos-rebuild**
#      (script modules/lib/f7-profile.sh, shell). Elimina o elo fraco
#      CUDA/WSL pela *eliminação*, não por conserto (F0a).
#   3. **degraded mode**: se detectores/feio hiccup — marca + avisa no boot
#      (log do systemd), system segue degradado (documentação no f7-degrade).
{ lib, pkgs, ... }:
let
  f7ProfileScript = pkgs.writeShellScriptBin "jarbas-f7-profile"
    (lib.readFile ./f7-profile.sh);
in
{
  # zram: swap comprimido, libera low-mem boot (settings = formato ini do zram-generator)
  services.zram-generator = {
    enable = true;
    settings = {
      zram0 = {
        zram-size = "8G";
        # compression-algorithm = "zstd";
      };
    };
  };

  systemd.services.jarbas-f7-profile = {
    description = "JARBAS Fase 7 — perfil de primeiro boot (GPU/CPU via nixos-rebuild)";
    wantedBy = [ "multi-user.target" ];
    after = [ "network.target" ];
    # Degrade: warnings (journal) não quebram o boot — done for HW withoutdetectes
    serviceConfig = {
      Type = "oneshot";
      User = "root";
      ExecStart = "${f7ProfileScript}/bin/jarbas-f7-profile";
      RemainAfterExit = true;
    };
  };
}
