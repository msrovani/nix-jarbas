# lab-services.nix — serviços/anel do lab QEMU (importável pelo guest).
#
# Conteúdo do antigo bloco `virtualisation.vmVariant` do flake que é
# PORTÁVEL para o guest (rebuild offline da Fase 2). Hardware de VM
# (useBootLoader, diskSize, forwards, additionalPaths) fica no flake.
{ lib, pkgs, ... }:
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
in
{
  services.openssh = {
    enable = true;
    settings.PermitRootLogin = "yes";
    settings.PasswordAuthentication = true;
  };
  users.users.root.initialPassword = "qemu-test";
  environment.systemPackages = [ pkgs.openssl aetherPkg ];

  # O manual do NixOS faz `sourceByRegex pkgs.path` — copia ~400 MB do
  # source do nixpkgs para a store durante o EVAL. No host (WSL) passa
  # despercebido; no guest (root com ~1 GB livre) estoura o disco e mata
  # o `nixos-rebuild` da Fase 2 ("No space left on device"). O lab não
  # precisa do manual.
  documentation.nixos.enable = false;

  # ── Ring armado ────────────────────────────────────────────────
  services.jarbasCortexRing = {
    enable = true;
    armRing = true;
    receiptSecretFile = "/run/secrets/aether-hitl-secret";
    receiptPublicKeyFile = "/run/secrets/aether-hitl-pub";
    # Fase 2 offline: unidades systemd têm ambiente limpo, então o
    # NIX_PATH precisa ser injetado explicitamente na unit. `pkgs.path`
    # resolve para o MESMO path do nixpkgs tanto no eval do host
    # (flake input) quanto no eval do guest (NIX_PATH injetado).
    nixPath = "nixpkgs=${pkgs.path}:nixos-config=/etc/nixos/configuration.nix";
    # No guest não existe `system.build.vm` (config sem qemu-vm.nix):
    # `nixos-rebuild build-vm` falharia e abortaria a Fase 2. O build
    # plain (Fase 1) cobre a validação de compilação.
    buildVmFirst = false;
  };

  # ── Overlay persistente sobre /nix/store ──────────────────────
  # O qemu-vm.nix já provê overlay nativo (fileSystems."/nix/store" com
  # upperdir em /nix/.rw-store do disco raiz). Esta unit é rede de
  # segurança idempotente: se o fstab nativo não tiver montado (ou a
  # geração do guest não tiver a entrada), monta overlay por cima.
  systemd.services.nix-store-overlay = {
    description = "Overlay persistente sobre /nix/store";
    wantedBy = [ "local-fs.target" ];
    before = [ "nix-daemon.service" "nosd-nix-apply.service" "aether-api.service" ];
    after = [ "local-fs.target" ];
    serviceConfig.Type = "oneshot";
    serviceConfig.RemainAfterExit = true;
    serviceConfig.ExecStart = "${pkgs.writeShellScript "nix-store-overlay" ''
      set -eu
      mkdir -p /var/lib/nix-store-overlay/upper /var/lib/nix-store-overlay/work
      if ! findmnt -n -o FSTYPE /nix/store | grep -qx overlay; then
        mount -t overlay overlay \
          -o lowerdir=/nix/store,upperdir=/var/lib/nix-store-overlay/upper,workdir=/var/lib/nix-store-overlay/work \
          /nix/store
        echo "nix-store-overlay: mounted"
      else
        echo "nix-store-overlay: already mounted"
      fi
    ''}";
  };
}
