# module/live-usb.nix — config de boot do live USB (Fase 7, PLANO-JARBAS §7)
#
# Deltas reais entregues:
#   1. **zram**: swap comprimido na low-mem boot do live (sem specialias).
#   2. **primeiro boot — detectar GPU/CPU e aplicar perfil via nixos-rebuild**
#      (script modules/f7-profile.sh). Elimina o elo fraco CUDA/WSL pela
#      *eliminação*, não por conserto (F0a).
#   3. **model-fit runtime (llmfit)**: primeiro boot perfila o HW e escolhe
#      o melhor modelo (catálogo + score + tps estimado), puxa via ollama e
#      registra no nsgdb (hipocampo lembra o fit deste hardware).
#   4. **degraded mode**: se detectores falharem — warning no journal, boot
#      segue degradado (health gates F4 não quebram).
{ lib, pkgs, ... }:
let
  f7ProfileScript = pkgs.writeShellScriptBin "jarbas-f7-profile"
    (lib.readFile ./f7-profile.sh);
in
{
  # zram: swap comprimido, libera low-mem boot (settings = ini do zram-generator)
  services.zram-generator = {
    enable = true;
    settings = {
      zram0 = {
        zram-size = "8G";
        # compression-algorithm = "zstd";
      };
    };
  };

  # uv (uvx llmfit) + ollama CLI no PATH do live
  environment.systemPackages = with pkgs; [ uv ollama ];

  # scripts do organismo deployados no live (f7 profile + model-fit)
  environment.etc."jarbas/f7-profile.sh".source = ./f7-profile.sh;
  environment.etc."jarbas/f7-model-fit.py".source =
    ../scripts/f7-model-fit.py;

  # wrapper: model-fit roda com o python do organismo (venv uv) + llmfit (uvx)
  environment.etc."jarbas/jarbas-model-fit".source =
    pkgs.writeShellScript "jarbas-model-fit" ''
      #!/usr/bin/env bash
      # model-fit: llmfit (uvx) + registro no nsgdb via o python do organismo
      VENV=""
      for c in /var/lib/jarbas/venv /home/nixos/jarbas-venv; do
        [ -x "$c/bin/python" ] && VENV="$c" && break
      done
      if [ -n "$VENV" ]; then
        exec "$VENV/bin/python" /etc/jarbas/f7-model-fit.py "$@"
      fi
      echo "[model-fit] venv do organismo não encontrado — pulado (degradado)"
      exit 0
    '';

  systemd.services.jarbas-f7-profile = {
    description = "JARBAS Fase 7 — perfil de primeiro boot (GPU/CPU + model-fit)";
    wantedBy = [ "multi-user.target" ];
    after = [ "network.target" ];
    # Degrade: warnings (journal) não quebram o boot — done for HW withoutdetectes
    serviceConfig = {
      Type = "oneshot";
      User = "root";
      ExecStart = "${f7ProfileScript}/bin/jarbas-f7-profile";
      RemainAfterExit = true;
    };
    path = with pkgs; [ uv ollama bash ];
  };

  # nix-ld: binários manylinux (llmfit via uvx) rodam no NixOS
  programs.nix-ld.enable = true;
  programs.nix-ld.libraries = with pkgs; [ stdenv.cc.cc.lib zlib ];
}
