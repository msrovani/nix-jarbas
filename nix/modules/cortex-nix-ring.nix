# cortex-nix-ring.nix — anel declarativo NX.1 two-phase (JARBAS).
#
# AUTORIDADE ÚNICA (2026-11-29): este arquivo é o **único** consumidor
# privilegiado do anel — só ele define `nosd-nix-apply`, `nosd-nix-rollback`
# e os watchers de `/var/lib/nosd/nix-{apply,confirm,rollback}.request`.
# O único produtor autorizado desses request files é
# `python/jarbas_system0/nix_ring_gate.py` (propose_and_stage / confirm_switch /
# request_rollback). `module/cortex-nix-ring.nix` é apenas um re-export e
# `scripts/nx-ring.py` é um shim de CLI: nenhum dos dois carrega lógica.
#
# Modelo portado do NiX-AIOS (2f18f2a), adaptado para nix-jarbas:
# - o agente/daemon NÃO executa nixos-rebuild; ele escreve request files em
#   /var/lib/nosd.
# - systemd.path units observam nix-{apply,confirm,rollback}.request.
# - helpers root (oneshot) fazem build-vm/test/switch/rollback.
# - Fase 1 (apply): copia staging -> /etc/nixos/ai-managed.nix, build-vm
#   (opcional) e nixos-rebuild test (boot default intacta).
# - Fase 2 (confirm): só roda nixos-rebuild switch com nix-confirm.request
#   válido (TTL 600s) e recibo de veredito AETHER (verdict_digest ==
#   sha256(/etc/nixos/ai-managed.nix), verdict=Act, effect_allowed=true).
#
# Defaults fail-closed: armRing=false, autoSwitch=false, requireHitlConfirm=true,
# buildVmFirst=true, twoPhase=true.
{ config, lib, pkgs, ... }:
let
  cfg = config.services.jarbasCortexRing;
  dataDir = cfg.stateDir;
  managedFile = cfg.managedFile;

  # Fixo de propósito: `imports` é avaliado antes das opções (mesmo motivo do
  # módulo legado). Quem mudar `managedFile` importa o arquivo por conta própria.
  defaultManaged = "/etc/nixos/ai-managed.nix";

  applyScript = pkgs.writeShellScript "nosd-nix-apply" ''
    set -euo pipefail
    DATA="''${NOSD_DATA_DIR:-${dataDir}}"
    REQ="$DATA/nix-apply.request"
    CONFIRM="$DATA/nix-confirm.request"
    LOG_LOCAL="$DATA/nix-apply.log"
    LOG_FAT="/mnt/nixaios-log/nix-apply.log"
    TARGET_DEFAULT="${managedFile}"
    BUILD_VM_FIRST=${if cfg.buildVmFirst then "1" else "0"}
    TWO_PHASE=${if cfg.twoPhase then "1" else "0"}
    CONFIRM_TTL=600

    log() {
      msg="[$(${pkgs.coreutils}/bin/date -Is 2>/dev/null || ${pkgs.coreutils}/bin/date)] $*"
      echo "$msg" | ${pkgs.coreutils}/bin/tee -a "$LOG_LOCAL" >/dev/null || true
      if [ -d /mnt/nixaios-log ] && ${pkgs.util-linux}/bin/mountpoint -q /mnt/nixaios-log 2>/dev/null; then
        echo "$msg" >> "$LOG_FAT" || true
      fi
    }

    [ -f "$REQ" ] || exit 0

    # S-06: ring desarmado por omissão. Pedido em dir world-writable não é confiável.
    if [ "''${NOSD_NIX_RING:-0}" != "1" ]; then
      log "ring Nix desarmado (NOSD_NIX_RING != 1) - pedido ignorado"
      rm -f "$REQ"
      exit 0
    fi

    exec 9>"$DATA/nix-apply.lock"
    if ! ${pkgs.util-linux}/bin/flock -n 9; then
      log "apply já em curso (lock) - a sair"
      exit 0
    fi

    staging=$(${pkgs.gnugrep}/bin/grep '^staging=' "$REQ" | ${pkgs.coreutils}/bin/head -1 | ${pkgs.coreutils}/bin/cut -d= -f2-)
    target="$TARGET_DEFAULT"

    if [ -z "$staging" ] || [ ! -f "$staging" ]; then
      log "FAIL missing staging"
      rm -f "$REQ"
      exit 1
    fi

    if ! ${pkgs.nix}/bin/nix-instantiate --parse "$staging" >/dev/null 2>&1; then
      log "FAIL parse $staging"
      rm -f "$REQ"
      exit 1
    fi

    case "$staging" in
      "$DATA"/*) ;;
      *)
        log "FAIL staging fora de $DATA ($staging) - recusado"
        rm -f "$REQ"
        exit 1
        ;;
    esac

    ${pkgs.coreutils}/bin/mkdir -p "$(${pkgs.coreutils}/bin/dirname "$target")"
    ${pkgs.coreutils}/bin/cp -f "$staging" "$target"
    ${pkgs.coreutils}/bin/chmod 0640 "$target" || true
    ${pkgs.coreutils}/bin/chown root:nosd "$target" || true
    log "copied $staging -> $target"

    if command -v nixos-rebuild >/dev/null 2>&1; then
      if [ "$BUILD_VM_FIRST" = "1" ]; then
        log "build-vm (pre-switch)"
        if ! ${pkgs.coreutils}/bin/timeout 900 nixos-rebuild build-vm 2>&1 | ${pkgs.coreutils}/bin/tee -a "$LOG_LOCAL"; then
          log "build-vm FAIL - switch aborted"
          rm -f "$REQ"
          exit 1
        fi
        log "build-vm OK"
      fi

      # G3.2: Fase 1 sem confirm -> nixos-rebuild test (boot default intacta).
      if [ "$TWO_PHASE" = "1" ] && [ ! -f "$CONFIRM" ]; then
        log "fase 1: nixos-rebuild test (boot default intacta; switch exige nix.confirm + veredito AETHER)"
        if ! ${pkgs.coreutils}/bin/timeout 900 nixos-rebuild test 2>&1 | ${pkgs.coreutils}/bin/tee -a "$LOG_LOCAL"; then
          log "test FAIL - switch abortado"
          rm -f "$REQ"
          exit 1
        fi
        rm -f "$REQ"
        log "test OK - aguarda nix-confirm.request (TTL ''${CONFIRM_TTL}s, veredito AETHER)"
        exit 0
      fi

      # Fase 2: exige confirm válido + recibo AETHER.
      if [ "$TWO_PHASE" = "1" ]; then
        cts=$(${pkgs.gnugrep}/bin/grep '^ts=' "$CONFIRM" | ${pkgs.coreutils}/bin/head -1 | ${pkgs.coreutils}/bin/cut -d= -f2)
        now=$(${pkgs.coreutils}/bin/date +%s)
        if ! [[ "$cts" =~ ^[0-9]+$ ]]; then
          log "FAIL confirm sem ts válido"
          rm -f "$REQ" "$CONFIRM"
          exit 1
        fi
        if [ $((now - cts)) -gt "$CONFIRM_TTL" ]; then
          log "FAIL confirm expirado (TTL ''${CONFIRM_TTL}s) - refaça confirm"
          rm -f "$REQ" "$CONFIRM"
          exit 1
        fi

        verdict_digest=$(${pkgs.gnugrep}/bin/grep '^verdict_digest=' "$CONFIRM" | ${pkgs.coreutils}/bin/head -1 | ${pkgs.coreutils}/bin/cut -d= -f2)
        verdict=$(${pkgs.gnugrep}/bin/grep '^verdict=' "$CONFIRM" | ${pkgs.coreutils}/bin/head -1 | ${pkgs.coreutils}/bin/cut -d= -f2)
        effect_allowed=$(${pkgs.gnugrep}/bin/grep '^effect_allowed=' "$CONFIRM" | ${pkgs.coreutils}/bin/head -1 | ${pkgs.coreutils}/bin/cut -d= -f2)

        if [ -z "$verdict_digest" ] || [ "$verdict" != "Act" ] || [ "$effect_allowed" != "true" ]; then
          log "FAIL confirm sem recibo AETHER válido (verdict_digest/verdict/effect_allowed)"
          rm -f "$REQ" "$CONFIRM"
          exit 1
        fi

        target_hash=$(${pkgs.coreutils}/bin/sha256sum "$target" | ${pkgs.coreutils}/bin/cut -d' ' -f1)
        if [ "$target_hash" != "$verdict_digest" ]; then
          log "FAIL verdict_digest não bate com sha256($target): expected=$verdict_digest got=$target_hash"
          rm -f "$REQ" "$CONFIRM"
          exit 1
        fi
        log "fase 2: confirm válido (ts=$cts, verdict=Act, digest ok) - switch"
      fi

      if ${pkgs.coreutils}/bin/timeout 900 nixos-rebuild switch 2>&1 | ${pkgs.coreutils}/bin/tee -a "$LOG_LOCAL"; then
        log "switch OK"
      else
        log "switch FAIL - try: systemctl start nosd-nix-rollback OR nixos-rebuild --rollback"
        rm -f "$REQ" "$CONFIRM"
        exit 1
      fi
    else
      log "nixos-rebuild absent - staging copied only"
    fi

    rm -f "$REQ" "$CONFIRM"
    log "done"
  '';

  rollbackScript = pkgs.writeShellScript "nosd-nix-rollback" ''
    set -euo pipefail
    DATA="''${NOSD_DATA_DIR:-${dataDir}}"
    REQ="$DATA/nix-rollback.request"
    LOG_LOCAL="$DATA/nix-rollback.log"
    log() { echo "[$(${pkgs.coreutils}/bin/date -Is 2>/dev/null || ${pkgs.coreutils}/bin/date)] $*" | ${pkgs.coreutils}/bin/tee -a "$LOG_LOCAL"; }

    [ -f "$REQ" ] || exit 0
    if [ "''${NOSD_NIX_RING:-0}" != "1" ]; then
      log "ring Nix desarmado (NOSD_NIX_RING != 1) - rollback ignorado"
      rm -f "$REQ"
      exit 0
    fi

    log "rollback requested"
    if command -v nixos-rebuild >/dev/null 2>&1; then
      if ${pkgs.coreutils}/bin/timeout 600 nixos-rebuild --rollback 2>&1 | ${pkgs.coreutils}/bin/tee -a "$LOG_LOCAL"; then
        log "rollback OK"
      else
        log "rollback FAIL"
        rm -f "$REQ"
        exit 1
      fi
    else
      log "nixos-rebuild absent"
      rm -f "$REQ"
      exit 1
    fi
    rm -f "$REQ"
    log "done"
  '';
in
{
  # A superfície gerenciada só entra no sistema se existir; o anel a cria no
  # primeiro apply (seed em nix/modules/ai-managed.nix, copiado pelo deploy).
  imports = lib.optional (builtins.pathExists defaultManaged) defaultManaged;

  options.services.jarbasCortexRing = {
    enable = lib.mkEnableOption "Anel declarativo NX.1 two-phase com gate AETHER";

    stateDir = lib.mkOption {
      type = lib.types.str;
      default = "/var/lib/nosd";
      description = "Diretório de estado/request files do anel (NOSD_DATA_DIR).";
    };

    managedFile = lib.mkOption {
      type = lib.types.str;
      default = "/etc/nixos/ai-managed.nix";
      description = "Arquivo Nix gerenciado pelo anel (target fixo).";
    };

    armRing = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Arma o ring (S-06). Exporta NOSD_NIX_RING=1 para helpers e daemon.";
    };

    autoSwitch = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Auto-switch (legado/lab). Padrão fail-closed: false.";
    };

    requireHitlConfirm = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Exige HITL/confirm antes de apply/switch.";
    };

    buildVmFirst = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Roda nixos-rebuild build-vm antes de test/switch; aborta em falha.";
    };

    twoPhase = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Fase 1 test (boot default intacta) + Fase 2 switch só com nix-confirm.request válido + recibo AETHER.";
    };
  };

  config = lib.mkIf cfg.enable {
    systemd.paths.nosd-nix-apply = {
      wantedBy = [ "multi-user.target" ];
      pathConfig = {
        PathExists = "${cfg.stateDir}/nix-apply.request";
        Unit = "nosd-nix-apply.service";
      };
    };

    systemd.paths.nosd-nix-rollback = {
      wantedBy = [ "multi-user.target" ];
      pathConfig = {
        PathExists = "${cfg.stateDir}/nix-rollback.request";
        Unit = "nosd-nix-rollback.service";
      };
    };

    # mkMerge + mkIf no valor: sem `services.nosd` no sistema nenhuma unit
    # `nosd.service` vazia é criada (um mkIf no atributo interno, como no
    # esboço portado, ainda materializava a unit sem ExecStart).
    systemd.services = lib.mkMerge [
      {
        nosd-nix-apply = {
          description = "Apply nosd staging -> ai-managed.nix (build-vm/test/switch two-phase)";
          after = [ "local-fs.target" ];
          path = [ config.system.build.nixos-rebuild pkgs.nix pkgs.util-linux pkgs.coreutils pkgs.gnugrep ];
          environment = {
            NOSD_DATA_DIR = cfg.stateDir;
            NOSD_AI_MANAGED_PATH = cfg.managedFile;
          } // lib.optionalAttrs cfg.armRing {
            NOSD_NIX_RING = "1";
          } // lib.optionalAttrs cfg.twoPhase {
            NOSD_NIX_TWO_PHASE = "1";
          };
          serviceConfig = {
            Type = "oneshot";
            ExecStart = "${applyScript}";
            Nice = 5;
          };
        };

        nosd-nix-rollback = {
          description = "nixos-rebuild --rollback when nix-rollback.request exists";
          path = [ config.system.build.nixos-rebuild pkgs.nix pkgs.util-linux pkgs.coreutils ];
          environment = {
            NOSD_DATA_DIR = cfg.stateDir;
          } // lib.optionalAttrs cfg.armRing {
            NOSD_NIX_RING = "1";
          };
          serviceConfig = {
            Type = "oneshot";
            ExecStart = "${rollbackScript}";
            Nice = 5;
          };
        };
      }

      # O daemon nosd (quando presente) recebe os mesmos kill switches por env.
      (lib.mkIf (config.services ? nosd) {
        nosd.serviceConfig.Environment = lib.mkAfter (
          [
            "NOSD_AI_MANAGED_PATH=${cfg.managedFile}"
            "NOSD_DATA_DIR=${cfg.stateDir}"
          ]
          ++ lib.optional cfg.autoSwitch "NOSD_NIX_AUTO_SWITCH=1"
          ++ lib.optional cfg.requireHitlConfirm "NOSD_NIX_REQUIRE_HITL=1"
          ++ lib.optional cfg.armRing "NOSD_NIX_RING=1"
          ++ lib.optional cfg.twoPhase "NOSD_NIX_TWO_PHASE=1"
        );
      })
    ];

    environment.systemPackages = [
      (pkgs.writeShellScriptBin "nosd-nix-rollback-request" ''
        set -euo pipefail
        touch ${cfg.stateDir}/nix-rollback.request
        echo "rollback request -> systemctl start nosd-nix-rollback (or wait for path unit)"
      '')
    ];
  };
}
