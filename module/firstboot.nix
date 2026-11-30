{ config, lib, pkgs, ... }:

let
  cfg = config.services.jarbasFirstboot;
  inherit (lib) mkEnableOption mkOption mkIf mkMerge types optionalString;

  bootSrc = ../python/jarbas_boot;
  bootPkg = pkgs.runCommand "jarbas-firstboot" {
    nativeBuildInputs = [ pkgs.makeWrapper ];
  } ''
    mkdir -p $out/lib $out/bin
    cp -r ${bootSrc} $out/lib/jarbas_boot
    cat > $out/bin/jarbas-firstboot <<'SH'
#!${pkgs.runtimeShell}
exec ${pkgs.python3}/bin/python3 -m jarbas_boot.firstboot "$@"
SH
    chmod +x $out/bin/jarbas-firstboot
    wrapProgram $out/bin/jarbas-firstboot --prefix PYTHONPATH : $out/lib
  '';

  statusScript = pkgs.writeShellScriptBin "jarbas-firstboot-status" ''
    set -euo pipefail
    persist="''${JARBAS_PERSIST_ROOT:-${persistRoot}}"
    state="$persist/jarbas/state.json"
    echo "=== jarbas-firstboot status ==="
    echo "modo:    ${cfg.mode}"
    echo "persist: $persist ($( [ -w "$persist" ] && echo gravável || echo INDISPONÍVEL ))"
    if [ -f "$state" ]; then
      ${pkgs.python3}/bin/python3 -m json.tool < "$state" || cat "$state"
    else
      echo "state: ausente (primeira inicialização ou modo degradado)"
    fi
    echo "--- markers ---"
    ls -l "$persist/jarbas/markers" 2>/dev/null || echo "(sem markers)"
    echo "--- hw signature ---"
    cat "$persist/jarbas/hw-signature.json" 2>/dev/null || echo "(ausente)"
    echo "--- perfil do organismo ---"
    printf 'perfil:  %s\n' "$(cat "$persist/jarbas/nixos/profile" 2>/dev/null || echo '(não aplicado)')"
    printf 'rebuild: %s\n' "$(cat "$persist/jarbas/nixos/rebuild-status" 2>/dev/null || echo '(sem registro)')"
  '';

  # persistRoot: caminho efetivo do volume persistente.
  persistRoot =
    if cfg.persistMountPoint != "" then cfg.persistMountPoint
    else if cfg.mode == "installed" then "/var/lib/jarbas-persist"
    else "/persist";

  nmPersistDir = "${persistRoot}/jarbas/networkmanager/system-connections";
  nmSysDir = cfg.nmConnectionsDir;

  seedArgs = optionalString (cfg.seedConfig != null) " --seed-config ${cfg.seedConfig}"
    + optionalString (cfg.seedSoul != null) " --seed-soul ${cfg.seedSoul}"
    + optionalString (cfg.importSource != null) " --import-source ${cfg.importSource}";

  # ExecStartPre: quando o volume persistente está gravável, o diretório de
  # estado do organismo (OPENJARVIS_HOME) passa a ser um bind-mount dele.
  # Assim config.toml/SOUL.md/model sobrevivem ao reboot sem impermanence.
  bindStateScript = pkgs.writeShellScript "jarbas-firstboot-bind-state" ''
    set -euo pipefail
    PERSIST="${persistRoot}"
    STATE_DIR="${cfg.openjarvisHome}"
    PERSIST_STATE="$PERSIST/jarbas/var-lib"

    if [ ! -d "$PERSIST/jarbas" ] || [ ! -w "$PERSIST" ]; then
      echo "[jarbas-firstboot] persist indisponível — modo degradado (estado efêmero)"
      mkdir -p "$STATE_DIR"
      exit 0
    fi

    mkdir -p "$PERSIST_STATE" "$STATE_DIR"

    if ${pkgs.util-linux}/bin/mountpoint -q "$STATE_DIR"; then
      exit 0
    fi

    # Migração única: conteúdo runtime pré-existente (semeado pela store) vai
    # para o persist quando ele ainda está vazio. Nunca sobrescreve o persist.
    if [ -z "$(ls -A "$PERSIST_STATE" 2>/dev/null)" ] && [ -n "$(ls -A "$STATE_DIR" 2>/dev/null)" ]; then
      cp -a "$STATE_DIR"/. "$PERSIST_STATE"/ || true
    fi

    # O organismo roda como ${cfg.stateUser}; o diretório no USB nasce root.
    if ${pkgs.coreutils}/bin/id -u ${cfg.stateUser} >/dev/null 2>&1; then
      chown ${cfg.stateUser}:${cfg.stateUser} "$PERSIST_STATE" || true
      chmod 0750 "$PERSIST_STATE" || true
    fi

    ${pkgs.util-linux}/bin/mount --bind "$PERSIST_STATE" "$STATE_DIR"
    echo "[jarbas-firstboot] bind-mount $PERSIST_STATE -> $STATE_DIR"
  '';

  # Fluxo guiado de Wi-Fi no console (tty do live): sem rede não há nixos-rebuild
  # remoto nem ollama pull. A senha é lida sem eco e nunca vai para o journal.
  wifiScript = pkgs.writeShellScriptBin "jarbas-wifi" ''
    set -uo pipefail
    PERSIST="${persistRoot}"
    DST="${nmPersistDir}"
    SRC="${nmSysDir}"

    persist_nm() {
      [ -d "$PERSIST/jarbas" ] && [ -w "$PERSIST" ] || return 0
      mkdir -p "$DST"; chmod 0700 "$DST"
      cp -a "$SRC"/. "$DST"/ 2>/dev/null || true
      chmod 0600 "$DST"/* 2>/dev/null || true
    }

    case "''${1:-status}" in
      status)
        ${pkgs.networkmanager}/bin/nmcli general status || true
        echo "---"
        ${pkgs.networkmanager}/bin/nmcli device status || true
        ;;
      scan)
        ${pkgs.networkmanager}/bin/nmcli --fields SSID,SIGNAL,SECURITY device wifi list
        ;;
      connect)
        ssid="''${2:-}"
        if [ -z "$ssid" ]; then
          read -r -p "SSID: " ssid
        fi
        if [ -z "$ssid" ]; then
          echo "uso: jarbas-wifi connect <SSID>" >&2
          exit 2
        fi
        read -r -s -p "senha (vazio = aberta): " psk; echo
        if [ -n "$psk" ]; then
          ${pkgs.networkmanager}/bin/nmcli device wifi connect "$ssid" password "$psk"
          unset psk
        else
          ${pkgs.networkmanager}/bin/nmcli device wifi connect "$ssid"
        fi
        rc=$?
        persist_nm
        exit $rc
        ;;
      *)
        echo "uso: jarbas-wifi [status|scan|connect <SSID>]" >&2
        exit 2
        ;;
    esac
  '';

  nmSaveScript = pkgs.writeShellScript "jarbas-nm-persist-save" ''
    set -euo pipefail
    PERSIST="${persistRoot}"
    SRC="${nmSysDir}"
    DST="${nmPersistDir}"
    [ -d "$PERSIST/jarbas" ] && [ -w "$PERSIST" ] || exit 0
    [ -d "$SRC" ] || exit 0
    mkdir -p "$DST"
    chmod 0700 "$DST"
    cp -a "$SRC"/. "$DST"/ 2>/dev/null || true
    chmod 0600 "$DST"/* 2>/dev/null || true
  '';
in
{
  options.services.jarbasFirstboot = {
    enable = mkEnableOption "máquina de estados de primeiro boot/retomada do JARBAS";

    mode = mkOption {
      type = types.enum [ "live" "installed" ];
      default = "live";
      description = "live = USB; installed = sistema em disco.";
    };

    persistLabel = mkOption {
      type = types.str;
      default = "JARBAS_PERSIST";
      description = "Label da partição de dados (USB/disco).";
    };

    mountPersistDevice = mkOption {
      type = types.bool;
      default = true;
      description = ''
        Declara o mount por label em `persistMountPoint` com `nofail`.
        Desligue quando o estado persistente for apenas um diretório na raiz.
      '';
    };

    persistMountPoint = mkOption {
      type = types.str;
      default = "";
      description = ''
        Ponto de montagem do volume persistente. Vazio = /persist no live e
        /var/lib/jarbas-persist no sistema instalado.
      '';
    };

    persistFsType = mkOption {
      type = types.str;
      default = "ext4";
      description = "Filesystem da partição de dados.";
    };

    openjarvisHome = mkOption {
      type = types.str;
      default = "/var/lib/jarbas";
      description = "OPENJARVIS_HOME (estado do organismo, bind-mount do persist).";
    };

    stateUser = mkOption {
      type = types.str;
      default = "jarbas";
      description = "Dono do diretório de estado persistido (usuário do organismo).";
    };

    nmConnectionsDir = mkOption {
      type = types.str;
      default = "/etc/NetworkManager/system-connections";
      description = "Conexões do NetworkManager (Wi-Fi) a persistir.";
    };

    seedConfig = mkOption {
      type = types.nullOr types.path;
      default = null;
      description = "config.toml semente do OpenJarvis (aplicado só se ausente).";
    };

    seedSoul = mkOption {
      type = types.nullOr types.path;
      default = null;
      description = "SOUL.md semente do OpenJarvis (aplicado só se ausente).";
    };

    importSource = mkOption {
      type = types.nullOr types.str;
      default = null;
      description = "Diretório de outro /persist a importar (instalação em disco).";
    };

    manageNetworkManagerPersistence = mkOption {
      type = types.bool;
      default = true;
      description = "Salva/restaura conexões do NetworkManager no volume persistente.";
    };
  };

  config = mkIf cfg.enable (mkMerge [
    {
      # Artefato construível para extrair/testar a CLI fora do boot.
      system.build.jarbas-firstboot = bootPkg;

      environment.systemPackages = [ bootPkg statusScript pkgs.python3 ]
        ++ lib.optional cfg.manageNetworkManagerPersistence wifiScript;

      fileSystems = mkIf cfg.mountPersistDevice {
        ${persistRoot} = {
          device = "/dev/disk/by-label/${cfg.persistLabel}";
          fsType = cfg.persistFsType;
          options = [ "nofail" "x-systemd.device-timeout=10s" ];
          neededForBoot = false;
        };
      };

      systemd.tmpfiles.rules = [
        "d ${persistRoot}/jarbas 0755 root root -"
        "d ${persistRoot}/jarbas/markers 0755 root root -"
        "d ${persistRoot}/jarbas/hw 0755 root root -"
        "d ${persistRoot}/jarbas/networkmanager 0700 root root -"
        "d ${persistRoot}/jarbas/networkmanager/system-connections 0700 root root -"
        "d ${persistRoot}/jarbas/openjarvis 0755 root root -"
        "d ${persistRoot}/jarbas/nixos 0755 root root -"
        "d ${persistRoot}/jarbas/logs 0755 root root -"
        "d ${persistRoot}/jarbas/import 0755 root root -"
      ];

      systemd.services.jarbas-firstboot = {
        description = "JARBAS — máquina de estados de primeiro boot/retomada";
        wantedBy = [ "multi-user.target" ];
        after = [ "local-fs.target" "systemd-tmpfiles-setup.service" ];
        before = [
          "jarbas-f7-profile.service"
          "jarvis-pull-model.service"
          "jarvis-backend.service"
          "jarvis-frontend.service"
        ]
        # O Wi-Fi restaurado precisa existir antes do NetworkManager subir;
        # o bind-mount do OPENJARVIS_HOME precisa existir antes do ollama.
        ++ [
          "NetworkManager.service"
          "ollama.service"
        ];
        wants = [ "local-fs.target" ];
        path = [ pkgs.util-linux ];
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          ExecStartPre = bindStateScript;
          ExecStart = "${bootPkg}/bin/jarbas-firstboot --persist-root ${persistRoot} --mode ${cfg.mode} --openjarvis-home ${cfg.openjarvisHome} --nm-system-connections ${cfg.nmConnectionsDir}${seedArgs}";
          # Modo degradado é preferível a boot quebrado.
          SuccessExitStatus = [ "0" ];
        };
        environment = {
          JARBAS_PERSIST_ROOT = persistRoot;
          JARBAS_BOOT_MODE = cfg.mode;
          OPENJARVIS_HOME = cfg.openjarvisHome;
        };
      };

      systemd.services.jarbas-nm-persist-save = mkIf cfg.manageNetworkManagerPersistence {
        description = "JARBAS — persiste conexões NetworkManager (Wi-Fi)";
        wantedBy = [ "multi-user.target" ];
        after = [ "jarbas-firstboot.service" ];
        serviceConfig = {
          Type = "oneshot";
          RemainAfterExit = true;
          ExecStart = nmSaveScript;
          ExecStop = nmSaveScript;
        };
      };
    }
  ]);
}
