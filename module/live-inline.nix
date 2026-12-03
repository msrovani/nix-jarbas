# live-inline.nix — bloco inline dos liveModules (flake.nix) extraído.
#
# Motivo: o `/etc/nixos/configuration.nix` do guest (Fase 2 do anel NX.1)
# precisa importar os MESMOS módulos que o labSystem/ISO avaliam. Blocos
# inline no flake não são importáveis por path; arquivos sim.
#
# `openjarvisStorePackage` chega como extra module arg via `_module.args`
# (setado no flake para o host e no configuration.nix do guest — onde o
# valor é o outPath baked, pois o fetchGit de /mnt/c não existe no guest).
{ lib, pkgs, openjarvisStorePackage, ... }:
{
  services.jarbas-openjarvis.enable = true;
  # W2-12 concluído: o live USB usa o pacote da store, não o venv do
  # WSL. O deploy via `nixos-rebuild` na bancada mantém o venv uv.
  services.jarbas-openjarvis.useStorePackage = true;
  services.jarbas-openjarvis.storePackage = "${openjarvisStorePackage}";
  # Firstboot/persistência: detecta 1ª execução, HW, Wi-Fi e gate OpenJarvis.
  services.jarbasFirstboot.enable = true;
  services.jarbasFirstboot.mode = "live";
  services.jarbasFirstboot.openjarvisHome = "/var/lib/jarbas";
  services.jarbasFirstboot.seedConfig = ./cortex/config.toml;
  services.jarbasFirstboot.seedSoul = ./cortex/SOUL.md;
  # A ISO não contém os binários de AETHER/neural-sgdb (outros repos).
  # Backends caem para o padrão local; o roteamento heurístico segue.
  services.aether-api.enable = false;
  # Na ISO o usuário é `jarbas` (não existe `nixos`).
  services.jarbas-openjarvis.user = "jarbas";
  # Remove os backends nsgdb do backend da ISO: o binário do
  # neural-sgdb não faz parte desta mídia.
  systemd.services.jarvis-backend.environment = lib.mkForce {
    OPENJARVIS_HOME = "/var/lib/jarbas";
    OLLAMA_HOST = "http://127.0.0.1:11434";
    LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [
      pkgs.stdenv.cc.cc.lib
      pkgs.zlib
    ];
  };
}
