# Módulo JARBAS — serviço AETHER (coprocessador cognitivo, I3)
#
# aether-api: HTTP/JSON na borda do AETHER (rotas /v1/aether/*, OpenAI-dialect).
# Conectado a uma VISÃO PRÓPRIA do nsgdb (NEURAL_SGDB_DB separado) — o
# FileStorage do nsgdb não é multi-processo seguro (índice em RAM por
# processo); a sincronização cross-substrato é o outbox (I4, replay).
{ config, lib, pkgs, ... }:

let
  cfg = config.services.aether-api;

  # W2-10: caminhos vêm do ambiente ou do layout do checkout — nunca hardcoded.
  envOr = name: fallback:
    let value = builtins.getEnv name;
    in if value == "" then fallback else value;

  # P1-11: política anti-loop-de-restart (mesma do services.nix).
  #
  # `Restart = always` + erro de configuração (exit 78 = EX_CONFIG,
  # sysexits.h) = loop infinito: o binário não pode ler/parsear a config
  # e o systemd o responde pra cima pra sempre. RestartPreventExitStatus
  # leva a unit a FAILED nesse caso (exige intervenção/rollback), e o
  # StartLimit* da seção [Unit] derruba a unit em rajadas de falha de
  # qualquer outro tipo (crash, OOM).
  exitConfigStatus = 78;
  restartBackoffSec = 5;
  startLimitBurst = 5;
  startLimitIntervalSec = 60;
in
{
  options.services.aether-api = {
    enable = lib.mkEnableOption "AETHER api (JARBAS I3)";

    package = lib.mkOption {
      type = lib.types.str;
      # "aetherPackage": build Linux do repo AETHER irmao; override via
      # JARBAS_AETHER_BIN ou pela propria opcao.
      default = envOr "JARBAS_AETHER_BIN"
        (toString ../../AETHER/target/release/aether-api);
      description = "Binario aether-api (build Linux do repo AETHER).";
    };

    nsgdbBin = lib.mkOption {
      type = lib.types.str;
      default = envOr "JARBAS_NSGDB_BIN"
        (toString ../../neural-sgdb/target/mcp-release/release/examples/mcp_server);
      description = "Binario MCP do neural-sgdb usado pelo visao propria do AETHER (I1).";
    };

    port = lib.mkOption { type = lib.types.port; default = 8100; };
    user = lib.mkOption { type = lib.types.str; default = "nixos"; };
    stateDir = lib.mkOption { type = lib.types.str; default = "/var/lib/jarbas"; };
  };

  config = lib.mkIf cfg.enable {
    # Diretórios do AETHER dentro do estado do organismo
    systemd.tmpfiles.rules = [
      "d ${cfg.stateDir}/aether 0750 ${cfg.user} users -"
      "d ${cfg.stateDir}/aether-sgdb 0750 ${cfg.user} users -"
    ];

    systemd.services.aether-api = {
      description = "AETHER api — coprocessador cognitivo (JARBAS I3)";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      serviceConfig = {
        Type = "simple";
        User = cfg.user;
        ExecStart = lib.concatStringsSep " " [
          "${cfg.package} 127.0.0.1:${toString cfg.port}"
          "--ledger ${cfg.stateDir}/aether/ledger.jsonl"
          "--sgdb-outbox ${cfg.stateDir}/aether/outbox.jsonl"
          "--sgdb stdio:${cfg.nsgdbBin}"
        ];
        Restart = "always";
        # P1-11: backoff entre restarts — nunca respawn em rajada.
        RestartSec = restartBackoffSec;
        # P1-11: erro de configuração (exit 78) não faz respawn — a unit
        # vai para failed e requer intervenção (rollback/redeploy).
        RestartPreventExitStatus = exitConfigStatus;
        StateDirectory = "jarbas";
        UMask = "0077";

        # read-only (não true): o binário mora fora da raiz (9p/cross-repo)
        ProtectSystem = "strict";
        ProtectHome = "read-only";
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        RestrictSUIDSGID = true;
        NoNewPrivileges = true;
        RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" ];
        ReadWritePaths = [ cfg.stateDir ];
      };
      # P1-11: rate limit de START na seção [Unit] — após startLimitBurst
      # entradas em startLimitIntervalSec segundos, a unit entra em failed
      # (start-limit-hit) em vez de reiniciar indefinidamente.
      unitConfig = {
        StartLimitIntervalSec = startLimitIntervalSec;
        StartLimitBurst = startLimitBurst;
      };
      environment = {
        # Visão PRÓPRIA do nsgdb para o AETHER (não compartilhar o arquivo
        # com o adapter do OpenJarvis — FileStorage não é multi-processo).
        NEURAL_SGDB_DB = "${cfg.stateDir}/aether-sgdb/memory.db";
        NEURAL_SGDB_DEFAULT_SCOPE = "jarbas";
      };
    };
  };
}
