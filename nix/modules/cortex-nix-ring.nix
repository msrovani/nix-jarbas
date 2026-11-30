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
# - helpers root (oneshot) fazem build/switch/rollback.
# - Fase 1 (apply): realpath dentro de $DATA, cópia atômica com owner/modo e
#   `nixos-rebuild build` — **sem ativação**. `nixos-rebuild test` rodava
#   `system.activationScripts` como root antes de qualquer veredito (V-01).
# - Fase 2 (confirm): só roda `nixos-rebuild switch` com nix-confirm.request
#   válido (TTL 600s), recibo de veredito AETHER (verdict_digest ==
#   sha256(ai-managed.nix), verdict=Act, effect_allowed=true) e, quando o anel
#   está armado, `receipt_mac` conferido por HMAC no próprio root (V-03/V-09).
#
# Defaults fail-closed: armRing=false, buildVmFirst=true, twoPhase=true.
{ config, lib, pkgs, ... }:
let
  cfg = config.services.jarbasCortexRing;
  dataDir = cfg.stateDir;
  managedFile = cfg.managedFile;

  # Fixo de propósito: `imports` é avaliado antes das opções (mesmo motivo do
  # módulo legado). Quem mudar `managedFile` importa o arquivo por conta própria.
  defaultManaged = "/etc/nixos/ai-managed.nix";

  # Recibo obrigatório quando o anel está armado e em two-phase; a opção
  # sobrepõe explicitamente (inclusive para desligar em laboratório).
  requireReceiptMac =
    if cfg.requireReceiptMac == null then (cfg.twoPhase && cfg.armRing) else cfg.requireReceiptMac;

  # Verificador do recibo: o helper root recomputa o HMAC sobre a string
  # canônica assinada pela borda. O gate grava `receipt_canonical=` junto do
  # `receipt_mac=` justamente para que quem tem o segredo possa conferir.
  verifyReceipt = pkgs.writeText "nosd-verify-receipt.py" ''
    import hashlib
    import hmac
    import sys

    confirm_path, secret_path = sys.argv[1], sys.argv[2]
    fields = {}
    try:
        with open(confirm_path, "r", encoding="utf-8") as handle:
            for line in handle:
                key, sep, value = line.rstrip("\n").partition("=")
                if sep:
                    fields[key] = value
    except OSError as exc:
        print(f"confirm unreadable: {exc}", file=sys.stderr)
        sys.exit(3)

    canonical = fields.get("receipt_canonical", "")
    mac = fields.get("receipt_mac", "")
    if not canonical or not mac:
        print("missing receipt_canonical/receipt_mac", file=sys.stderr)
        sys.exit(3)

    try:
        with open(secret_path, "r", encoding="utf-8") as handle:
            secret = handle.read().strip()
    except OSError as exc:
        print(f"receipt secret unreadable: {exc}", file=sys.stderr)
        sys.exit(4)
    if not secret:
        print("receipt secret empty", file=sys.stderr)
        sys.exit(4)

    expected = hmac.new(
        secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, mac.strip().lower()):
        print("receipt_mac mismatch", file=sys.stderr)
        sys.exit(5)

    parts = canonical.split("|")
    if len(parts) != 7 or parts[0] != "aether.receipt/1":
        print("receipt canonical malformed", file=sys.stderr)
        sys.exit(6)

    # 5º campo = artifact_digest (ou "none"); o helper confere contra o alvo.
    print(parts[4])
  '';

  applyScript = pkgs.writeShellScript "nosd-nix-apply" ''
    set -euo pipefail
    DATA="''${NOSD_DATA_DIR:-${dataDir}}"
    REQ="$DATA/nix-apply.request"
    CONFIRM="$DATA/nix-confirm.request"
    # Fonte única do alvo: a env exportada pela unit. O `target=` do request é
    # ignorado (antes podia divergir de `managedFile`).
    TARGET="''${NOSD_AI_MANAGED_PATH:-${managedFile}}"
    BUILD_VM_FIRST=${if cfg.buildVmFirst then "1" else "0"}
    TWO_PHASE=${if cfg.twoPhase then "1" else "0"}
    REQUIRE_MAC="''${NOSD_NIX_REQUIRE_RECEIPT_MAC:-${if requireReceiptMac then "1" else "0"}}"
    CONFIRM_TTL=600

    log() {
      # journal (systemd captura stdout/stderr). Nunca escrever em arquivo que
      # o usuário sem privilégio controla: era canal de log injection (V-07).
      printf 'nosd-nix-ring[%s]: %s\n' "$$" "$*"
    }

    fail() {
      log "FAIL $*"
      rm -f "$REQ" "$CONFIRM"
      exit 1
    }

    [ -f "$REQ" ] || exit 0

    # S-06: ring desarmado por omissão. Pedido em dir world-writable não é confiável.
    if [ "''${NOSD_NIX_RING:-0}" != "1" ]; then
      log "ring Nix desarmado (NOSD_NIX_RING != 1) - pedido ignorado"
      rm -f "$REQ"
      exit 0
    fi

    exec 9>"$DATA/nix-apply.lock"
    # Espera o lock em vez de desistir: sair com o request pendente fazia a
    # path unit re-disparar em loop até start-limit (A2.4b), e o anel ficava
    # surdo até `systemctl reset-failed`.
    if ! ${pkgs.util-linux}/bin/flock -w 900 9; then
      log "FAIL lock timeout - request preservado para o próximo disparo"
      exit 1
    fi
    # Outra invocação pode ter consumido o request enquanto esperávamos.
    [ -f "$REQ" ] || exit 0

    staging=$(${pkgs.gnugrep}/bin/grep -m1 '^staging=' "$REQ" | ${pkgs.coreutils}/bin/cut -d= -f2- || true)
    [ -n "$staging" ] || fail "missing staging"
    [ -f "$staging" ] || fail "staging não é arquivo regular"
    [ ! -L "$staging" ] || fail "staging é symlink - recusado"
    staging_real=$(${pkgs.coreutils}/bin/realpath -e -- "$staging") || fail "realpath do staging"
    case "$staging_real" in
      "$DATA"/*) ;;
      *) fail "staging fora de $DATA ($staging_real) - recusado" ;;
    esac

    if ! ${pkgs.nix}/bin/nix-instantiate --parse "$staging_real" >/dev/null 2>&1; then
      fail "parse $staging_real"
    fi

    ${pkgs.coreutils}/bin/mkdir -p "$(${pkgs.coreutils}/bin/dirname "$TARGET")"
    # install atômico já com owner/modo; falha de hardening aborta o apply.
    # Antes: chmod/chown com `|| true` deixavam o arquivo 0644/root:root em
    # silêncio e o sintoma aparecia longe da causa (A2.6a).
    ${pkgs.coreutils}/bin/install -o root -g nosd -m 0640 "$staging_real" "$TARGET" \
      || fail "install $staging_real -> $TARGET"
    log "copied $staging_real -> $TARGET"

    if command -v nixos-rebuild >/dev/null 2>&1; then
      if [ "$BUILD_VM_FIRST" = "1" ]; then
        log "build-vm (pre-switch)"
        ${pkgs.coreutils}/bin/timeout 900 nixos-rebuild build-vm || fail "build-vm FAIL - switch abortado"
        log "build-vm OK"
      fi

      # Fase 1 NÃO ativa: `build` só constrói. `test` rodava o activation
      # script como root antes de veredito/HITL (V-01).
      if [ "$TWO_PHASE" = "1" ] && [ ! -f "$CONFIRM" ]; then
        log "fase 1: nixos-rebuild build (sem ativação; switch exige confirm + veredito AETHER)"
        ${pkgs.coreutils}/bin/timeout 900 nixos-rebuild build || fail "build FAIL - switch abortado"
        rm -f "$REQ"
        log "build OK - aguarda nix-confirm.request (TTL ''${CONFIRM_TTL}s, veredito AETHER)"
        exit 0
      fi

      # Fase 2: exige confirm válido + recibo AETHER (e recibo HMAC se armado).
      if [ "$TWO_PHASE" = "1" ]; then
        cts=$(${pkgs.gnugrep}/bin/grep -m1 '^ts=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2 || true)
        now=$(${pkgs.coreutils}/bin/date +%s)
        if ! [[ "''${cts:-}" =~ ^[0-9]+$ ]]; then
          fail "confirm sem ts válido"
        fi
        if [ $((now - cts)) -gt "$CONFIRM_TTL" ]; then
          fail "confirm expirado (TTL ''${CONFIRM_TTL}s) - refaça confirm"
        fi

        verdict_digest=$(${pkgs.gnugrep}/bin/grep -m1 '^verdict_digest=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2 || true)
        verdict=$(${pkgs.gnugrep}/bin/grep -m1 '^verdict=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2 || true)
        effect_allowed=$(${pkgs.gnugrep}/bin/grep -m1 '^effect_allowed=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2 || true)

        if [ -z "$verdict_digest" ] || [ "$verdict" != "Act" ] || [ "$effect_allowed" != "true" ]; then
          fail "confirm sem recibo AETHER válido (verdict_digest/verdict/effect_allowed)"
        fi

        target_hash=$(${pkgs.coreutils}/bin/sha256sum "$TARGET" | ${pkgs.coreutils}/bin/cut -d' ' -f1)
        if [ "$target_hash" != "$verdict_digest" ]; then
          fail "verdict_digest não bate com sha256($TARGET): expected=$verdict_digest got=$target_hash"
        fi

        if [ "$REQUIRE_MAC" = "1" ]; then
          receipt_mac=$(${pkgs.gnugrep}/bin/grep -m1 '^receipt_mac=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2- || true)
          receipt_canonical=$(${pkgs.gnugrep}/bin/grep -m1 '^receipt_canonical=' "$CONFIRM" | ${pkgs.coreutils}/bin/cut -d= -f2- || true)
          [ -n "$receipt_mac" ] || fail "receipt_mac ausente (anel armado exige recibo)"
          [ -n "$receipt_canonical" ] || fail "receipt_canonical ausente"
          secret_file="''${NOSD_NIX_RECEIPT_SECRET_FILE:-''${CREDENTIALS_DIRECTORY:-}/nix-receipt}"
          artifact=$(${pkgs.python3}/bin/python3 ${verifyReceipt} "$CONFIRM" "$secret_file") \
            || fail "receipt_mac inválido (HMAC não confere) - switch abortado"
          [ "$artifact" != "none" ] || fail "recibo sem artifact_digest"
          if [ "$artifact" != "$verdict_digest" ]; then
            fail "recibo cobre outro conteúdo (artifact=$artifact verdict_digest=$verdict_digest)"
          fi
          log "recibo conferido (HMAC ok, artifact=$artifact)"
        else
          log "WARN recibo não exigido (NOSD_NIX_REQUIRE_RECEIPT_MAC=0)"
        fi
        log "fase 2: confirm válido (ts=$cts, verdict=Act, digest ok) - switch"
      fi

      if ! ${pkgs.coreutils}/bin/timeout 900 nixos-rebuild switch; then
        log "switch FAIL - try: systemctl start nosd-nix-rollback OR nixos-rebuild --rollback"
        rm -f "$REQ" "$CONFIRM"
        exit 1
      fi
      log "switch OK"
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
    log() { printf 'nosd-nix-ring-rollback[%s]: %s\n' "$$" "$*"; }

    [ -f "$REQ" ] || exit 0
    if [ "''${NOSD_NIX_RING:-0}" != "1" ]; then
      log "ring Nix desarmado (NOSD_NIX_RING != 1) - rollback ignorado"
      rm -f "$REQ"
      exit 0
    fi

    log "rollback requested"
    if command -v nixos-rebuild >/dev/null 2>&1; then
      if ! ${pkgs.coreutils}/bin/timeout 600 nixos-rebuild --rollback; then
        log "rollback FAIL"
        rm -f "$REQ"
        exit 1
      fi
      log "rollback OK"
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

    buildVmFirst = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Roda nixos-rebuild build-vm antes de build/switch; aborta em falha.";
    };

    twoPhase = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Fase 1 build (sem ativação) + Fase 2 switch só com nix-confirm.request válido + recibo AETHER.";
    };

    requireReceiptMac = lib.mkOption {
      type = lib.types.nullOr lib.types.bool;
      default = null;
      description = ''
        Exige `receipt_mac` verificado no helper root. `null` (default) liga
        quando `armRing && twoPhase`; `false` só é aceitável em laboratório e
        emite WARN no journal.
      '';
    };

    receiptSecretFile = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = ''
        Arquivo root-only com o segredo HMAC do recibo (o mesmo
        `AETHER_HITL_TOKEN` da borda). Vai para a unit via LoadCredential e
        aparece em `$CREDENTIALS_DIRECTORY/nix-receipt`. Sem ele, anel armado
        com two-phase recusa a Fase 2 (fail-closed, nunca degrada em silêncio).
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    # A2.5e: o diretório do anel é declarado por alguém — antes o produtor
    # fazia `mkdir` em /var/lib (root:root 0755) e estourava PermissionError.
    # Grupo do anel (idempotente: convive com definição de gid pelo host).
    users.groups.nosd = { };

    systemd.tmpfiles.rules = [
      # 0770: o produtor (gate) roda como usuário no grupo nosd e precisa
      # criar staging/request files; root também escreve. Nunca world-writable.
      "d ${cfg.stateDir} 0770 root nosd -"
    ];

    # O `ExecStart` da unit é só o caminho do script: `nix eval` não instancia
    # a derivação. Expor em `system.build` é o que permite
    #   nix build .#nixosConfigurations.<host>.config.system.build.nosd-nix-apply
    # realizar e exercitar o script real antes de tocar no metal.
    system.build.nosd-nix-apply = applyScript;

    systemd.paths.nosd-nix-apply = {
      wantedBy = [ "multi-user.target" ];
      pathConfig = {
        # A Fase 2 é disparada pela escrita do nix-confirm.request; sem
        # observá-lo o switch nunca acordava (só `systemctl start` manual).
        PathExists = [
          "${cfg.stateDir}/nix-apply.request"
          "${cfg.stateDir}/nix-confirm.request"
        ];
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
          description = "Apply nosd staging -> ai-managed.nix (build/switch two-phase)";
          after = [ "local-fs.target" ];
          path = [
            config.system.build.nixos-rebuild
            pkgs.nix
            pkgs.util-linux
            pkgs.coreutils
            pkgs.gnugrep
            pkgs.python3
          ];
          environment = {
            NOSD_DATA_DIR = cfg.stateDir;
            NOSD_AI_MANAGED_PATH = cfg.managedFile;
          } // lib.optionalAttrs cfg.armRing {
            NOSD_NIX_RING = "1";
          } // lib.optionalAttrs cfg.twoPhase {
            NOSD_NIX_TWO_PHASE = "1";
          } // lib.optionalAttrs requireReceiptMac {
            NOSD_NIX_REQUIRE_RECEIPT_MAC = "1";
          };
          # Um oneshot que sai 0 sem processar (lock) fazia a path unit
          # re-disparar em loop até start-limit; o flock agora espera e o
          # rate limit de start não derruba a unit numa rajada legítima.
          unitConfig.StartLimitIntervalSec = 0;
          serviceConfig = {
            Type = "oneshot";
            ExecStart = "${applyScript}";
            Nice = 5;
          } // lib.optionalAttrs (cfg.receiptSecretFile != null) {
            LoadCredential = [ "nix-receipt:${cfg.receiptSecretFile}" ];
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
          ++ lib.optional cfg.armRing "NOSD_NIX_RING=1"
          ++ lib.optional cfg.twoPhase "NOSD_NIX_TWO_PHASE=1"
          ++ lib.optional requireReceiptMac "NOSD_NIX_REQUIRE_RECEIPT_MAC=1"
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
