# lab-common.nix — configuração comum do lab QEMU (top-level do labSystem).
#
# Extraída do bloco inline do `labSystem` (flake.nix) para que o guest
# consiga re-avaliar a MESMA config em `nixos-rebuild switch` offline
# (Fase 2 do anel NX.1): o `/etc/nixos/configuration.nix` gerado pelo
# bootstrap importa estes arquivos direto da store.
#
# Autoridade: flake.nix (labSystem) importa este arquivo; o guest importa
# `${src}/module/lab-common.nix` — mesma fonte, zero duplicação.
#
# NÃO define nada de VM (hardware/forwards) — isso fica no vmVariant do
# flake (não faz sentido para o guest, que já É a VM).
{ lib, pkgs, openjarvisStorePackage, ... }:
let
  # Mesma derivação do flake (`aetherPkg`): src idêntico => outPath
  # idêntico, sem drift entre flake e módulo.
  aetherPkg = pkgs.stdenv.mkDerivation {
    pname = "aether-bin";
    version = "0.6.8";
    src = ../nix/aether-bin;
    nativeBuildInputs = [ pkgs.autoPatchelfHook ];
    buildInputs = [ pkgs.stdenv.cc.cc.lib pkgs.glibc pkgs.openssl ];
    dontBuild = true;
    installPhase = ''
      mkdir -p $out/bin
      cp aether-api $out/bin/aether-api
      cp aether-governor $out/bin/aether-governor
      chmod +x $out/bin/*
    '';
  };

  frontendPkg = pkgs.runCommand "jarvis-frontend-dist" { } ''
    mkdir -p $out/share/jarvis-frontend
    cp ${../nix/frontend-dist/index.html} $out/share/jarvis-frontend/
  '';

  frontendServerPkg = pkgs.writeShellScriptBin "jarvis-frontend-serve" ''
    exec ${pkgs.python3}/bin/python3 -m http.server 5173 --bind 0.0.0.0 --directory ${frontendPkg}/share/jarvis-frontend
  '';

  # configuration.nix do guest: imports dos módulos direto da store +
  # fstab espelhando o eval VM (qemu-vm.nix) para sobreviver ao boot 2.
  # `''${src}` e `''${openjarvis}` ficam LITERAIS no arquivo gerado (refs
  # aos `let`s); `${../.}` e `${openjarvisStorePackage}` são interpolados
  # AGORA (paths da store conhecidos no eval do host).
  #
  # IMPORTANTE: o arquivo mora num DIRETÓRIO de derivação (não solto na
  # raiz de /nix/store) porque a referência relativa `./ai-managed.nix`
  # num arquivo na raiz da store não resolve ("too short to be a valid
  # store path"). No guest o arquivo é copiado para /etc/nixos/ e o
  # `./ai-managed.nix` resolve para /etc/nixos/ai-managed.nix (o alvo da
  # Fase 1 do anel).
  guestConfiguration = pkgs.runCommand "jarbas-guest-configuration" { } ''
    mkdir -p $out
    cp ${
      pkgs.writeText "jarbas-guest-configuration.nix" ''
        # Gerado pelo bootstrap do lab (module/lab-common.nix). NÃO editar
        # manualmente: regenere recriando o qcow2 ou apague este arquivo e
        # reinicie para o bootstrap reescrever.
        { lib, pkgs, ... }:
        let src = ${../.};
            openjarvis = ${openjarvisStorePackage};
        in
        {
          _module.args.openjarvisStorePackage = openjarvis;
          imports = [
            "''${src}/module/lab-common.nix"
            "''${src}/module/lab-services.nix"
            "''${src}/module/lab-nix-offline.nix"
            "''${src}/module/organismo.nix"
            "''${src}/module/services.nix"
            "''${src}/module/aether-service.nix"
            "''${src}/module/cortex-nix-ring.nix"
            "''${src}/module/firstboot.nix"
            "''${src}/module/live-usb.nix"
            "''${src}/module/live-inline.nix"
          ] ++ lib.optional (builtins.pathExists ./ai-managed.nix) ./ai-managed.nix;

          # fstab do eval VM (qemu-vm.nix): labels hard-coded por
          # make-disk-image.nix ("nixos", "ESP") e qemu-vm.nix ("nix-store").
          # Sem o overlay de /nix/store o boot 2 perde a geração switchada.
          fileSystems."/" = { device = "/dev/disk/by-label/nixos"; fsType = "ext4"; };
          fileSystems."/boot" = { device = "/dev/disk/by-label/ESP"; fsType = "vfat"; };
          fileSystems."/nix/.ro-store" = {
            device = "/dev/disk/by-label/nix-store";
            fsType = "erofs";
            neededForBoot = true;
            options = [ "ro" ];
          };
          fileSystems."/nix/store" = {
            overlay = {
              lowerdir = [ "/nix/.ro-store" ];
              upperdir = "/nix/.rw-store/upper";
              workdir = "/nix/.rw-store/work";
            };
          };

          # Bootloader da VM: nodev + EFI removable (sem variáveis EFI
          # persistidas para tocar). O switch reinstala o grub na ESP
          # persistente do qcow2, preservando o gen novo no boot 2.
          boot.loader.grub.devices = [ "nodev" ];
          boot.loader.grub.efiSupport = true;
          boot.loader.grub.efiInstallAsRemovable = true;
          boot.loader.efi.canTouchEfiVariables = false;

          system.stateVersion = "26.05";
        }
      ''
    } $out/configuration.nix
  '';
in
{
  services.getty.autologinUser = lib.mkVMOverride "root";
  services.aether-api.enable = lib.mkForce true;
  systemd.services.aether-api.serviceConfig.User = lib.mkForce "root";
  services.aether-api.package = lib.mkForce "${aetherPkg}/bin/aether-api";

  # ── Governor: AEAF v2 frame ────────────────────────────────────
  systemd.services.aether-governor = {
    description = "AETHER governor - frame AEAF v2";
    wantedBy = [ "multi-user.target" ];
    environment.AETHER_S0_DIR = "/dev/shm";
    serviceConfig.User = "root";
    serviceConfig.ExecStart = lib.mkForce "${aetherPkg}/bin/aether-governor --headless --no-lan --quiet";
    serviceConfig.Restart = "always";
  };
  # ── AETHER API: HITL receipt v2 ────────────────────────────────
  systemd.services.aether-api = {
    after = [ "qemu-hitl-bootstrap.service" ];
    requires = [ "qemu-hitl-bootstrap.service" ];
    path = [ pkgs.openssl ];
    serviceConfig.ExecStart = lib.mkForce "${aetherPkg}/bin/aether-api 127.0.0.1:8100 --ledger /var/lib/jarbas/aether/ledger.jsonl --sgdb mock --sgdb-outbox /var/lib/jarbas/aether/outbox.jsonl";
    environment = {
      AETHER_HITL_TOKEN = lib.mkForce "dev-hitl-255";
      AETHER_HITL_SIGNING_KEY = lib.mkForce "/run/secrets/aether-hitl-key";
    };
  };
  # ── Frontend: servidor estático da store ────────────────────────
  systemd.services.jarvis-frontend-serve = {
    description = "OpenJarvis frontend (static, port 5173)";
    wantedBy = [ "multi-user.target" ];
    serviceConfig.User = "root";
    serviceConfig.ExecStart = "${frontendServerPkg}/bin/jarvis-frontend-serve";
    serviceConfig.Restart = "always";
  };

  # ── Bootstrap: HITL secrets no sysinit (antes de tudo) ─────────
  # Roda em TODO boot (não só o 1º): /run é tmpfs, os segredos precisam
  # ser reprovisionados no boot 2 para a prova de anti-replay.
  systemd.services.qemu-hitl-bootstrap = {
    description = "Provisiona segredos HITL efêmeros para o lab QEMU";
    wantedBy = [ "sysinit.target" ];
    before = [
      "aether-api.service"
      "nosd-nix-apply.path"
      "nosd-nix-apply.service"
      "multi-user.target"
    ];
    unitConfig.DefaultDependencies = false;
    serviceConfig.Type = "oneshot";
    serviceConfig.RemainAfterExit = true;
    serviceConfig.ExecStart = "${pkgs.writeShellScript "qemu-hitl-bootstrap" ''
      set -eu
      SRC=""
      for d in /tmp/shared /var/lib/nixos-vm /shared /mnt/shared; do
        if [ -f "$d/hitl_token.txt" ]; then SRC="$d"; break; fi
      done
      [ -n "$SRC" ] || { echo "bootstrap: secrets not found"; exit 1; }
      mkdir -p /run/secrets /run/aether /var/lib/jarbas/aether /var/lib/jarbas/aether-sgdb /var/lib/nosd
      install -m 0400 -o root -g root "$SRC/hitl_token.txt" /run/secrets/aether-hitl-secret
      install -m 0400 -o root -g root "$SRC/hitl.env" /run/secrets/aether-hitl.env
      install -m 0400 -o root -g root "$SRC/hitl_ed25519.key" /run/secrets/aether-hitl-key
      install -m 0444 -o root -g root "$SRC/hitl_ed25519.pub" /run/secrets/aether-hitl-pub
      if [ -f "$SRC/aether-api" ]; then
        install -m 0755 "$SRC/aether-api" /run/aether/aether-api
        install -m 0755 "$SRC/aether-governor" /run/aether/aether-governor
      fi
      # configuration.nix para nixos-rebuild offline no guest (Fase 2).
      # Arquivo REAL em /etc/nixos (não symlink da store): o import
      # relativo ./ai-managed.nix precisa resolver para /etc/nixos.
      if [ ! -f /etc/nixos/configuration.nix ]; then
        mkdir -p /etc/nixos
        cp ${guestConfiguration}/configuration.nix /etc/nixos/configuration.nix
        echo "bootstrap: configuration.nix created"
      fi
      echo "bootstrap: done"
    ''}";
  };
}
