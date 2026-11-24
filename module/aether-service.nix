# Módulo JARBAS — serviço AETHER (coprocessador cognitivo, I3)
#
# aether-api: HTTP/JSON na borda do AETHER (rotas /v1/aether/*, OpenAI-dialect).
# Conectado a uma VISÃO PRÓPRIA do nsgdb (NEURAL_SGDB_DB separado) — o
# FileStorage do nsgdb não é multi-processo seguro (índice em RAM por
# processo); a sincronização cross-substrato é o outbox (I4, replay).
{ config, lib, pkgs, ... }:

let
  cfg = config.services.aether-api;
  nsgdbBin = "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server";
in
{
  options.services.aether-api = {
    enable = lib.mkEnableOption "AETHER api (JARBAS I3)";

    package = lib.mkOption {
      type = lib.types.str;
      default = "/mnt/c/Users/msrov/Documents/AETHER/target/release/aether-api";
      description = "Binario aether-api (build Linux do repo AETHER).";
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
          "--sgdb stdio:${nsgdbBin}"
        ];
        Restart = "always";
        RestartSec = 5;
        StateDirectory = "jarbas";
        UMask = "0077";

        # read-only (não true): o binário mora em /mnt/c (9p)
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
      environment = {
        # Visão PRÓPRIA do nsgdb para o AETHER (não compartilhar o arquivo
        # com o adapter do OpenJarvis — FileStorage não é multi-processo).
        NEURAL_SGDB_DB = "${cfg.stateDir}/aether-sgdb/memory.db";
        NEURAL_SGDB_DEFAULT_SCOPE = "jarbas";
      };
    };
  };
}
