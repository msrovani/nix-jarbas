# module/services.nix — unidades systemd do OpenJarvis (JARBAS)
#
# Fase 1: backend (API :8000) + frontend (vite :5173) sob systemd,
# com hardening. Estado sempre via OPENJARVIS_HOME=/var/lib/jarbas
# (zero caminho hardcoded — contrato I1 do PLANO-JARBAS.md).
#
# As units recebem `jarvisPackage` (Fase 1: wrapper do venv uv;
# Fase 1-uv2nix: derivação empacotada) via módulo importador.
{ config, lib, pkgs, ... }:

let
  cfg = config.services.jarbas-openjarvis;
in
{
  options.services.jarbas-openjarvis = {
    enable = lib.mkEnableOption "OpenJarvis backend + frontend (JARBAS)";

    package = lib.mkOption {
      # str (não types.package): Fase 1 aponta o venv uv (/home/nixos/jarbas-venv);
      # uv2nix (Fase 1/8) troca por path da store sem alterar as units.
      type = lib.types.str;
      default = "/home/nixos/jarbas-venv";
      description = "Prefixo do binario 'jarvis' (venv uv hoje, derivacao Nix depois).";
    };

    stateDir = lib.mkOption {
      type = lib.types.str;
      default = "/var/lib/jarbas";
      description = "Raiz de estado — OPENJARVIS_HOME do organismo.";
    };

    apiPort = lib.mkOption { type = lib.types.port; default = 8000; };
    frontendPort = lib.mkOption { type = lib.types.port; default = 5173; };
    user = lib.mkOption { type = lib.types.str; default = "nixos"; };

    frontendDir = lib.mkOption {
      type = lib.types.str;
      default = "/mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis/frontend";
      description = "Diretorio do frontend (jarvis gui resolve via OPENJARVIS_FRONTEND_DIR).";
    };
  };

  config = lib.mkIf cfg.enable {
    systemd.services.jarvis-backend = {
      description = "OpenJarvis API backend (JARBAS)";
      wantedBy = [ "multi-user.target" ];
      after = [ "network.target" ];
      serviceConfig = {
        Type = "simple";
        User = cfg.user;
        ExecStart = "${cfg.package}/bin/jarvis serve --host 127.0.0.1 --port ${toString cfg.apiPort}";
        Restart = "on-failure";
        RestartSec = 5;
        StateDirectory = "jarbas";
        UMask = "0077";

        # ── hardening (anticorpo: menor superfície possível) ──
        ProtectSystem = "strict";
        # read-only (não true): o ExecStart mora em /home/nixos/jarbas-venv;
        # true monta tmpfs sobre /home e quebra o exec (203/EXEC).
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
        OPENJARVIS_HOME = cfg.stateDir;
        # URL COM scheme — scheme-less quebra o parse (engine/ollama.py)
        OLLAMA_HOST = "http://127.0.0.1:11434";
        # Fase 3: AETHER no pool de engines (I3) — engine "aether" (opt-in
        # via -m aether-local; flip do default_model é governado, Fase 5)
        OPENJARVIS_AETHER_URL = "http://127.0.0.1:8100";
        # Fase 2: traces + scheduler no nsgdb (I1 — hipocampo do organismo);
        # DB em <OPENJARVIS_HOME>/nsgdb/memory.db (default do adapter).
        OPENJARVIS_TRACES_BACKEND = "nsgdb";
        OPENJARVIS_SCHEDULER_BACKEND = "nsgdb";
        OPENJARVIS_NSGDB_BIN = "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server";
        # libstdc++ dos wheels manylinux (numpy etc.) — mesmo fix do devshell
        LD_LIBRARY_PATH = lib.makeLibraryPath [ pkgs.stdenv.cc.cc.lib pkgs.zlib ];
      };
    };

    systemd.services.jarvis-frontend = {
      description = "OpenJarvis frontend (vite, JARBAS)";
      wantedBy = [ "multi-user.target" ];
      after = [ "jarvis-backend.service" ];
      wants = [ "jarvis-backend.service" ];
      # npm/node para o `npm run dev` do jarvis gui (npm>=11.19).
      # bashInteractive: a unit SUBSTITUI o PATH default — sem bash, `sh`
      # não existe e o npm falha com "spawn sh ENOENT".
      path = [ pkgs.nodejs_24 pkgs.bashInteractive ];
      serviceConfig = {
        Type = "simple";
        User = cfg.user;
        ExecStart = "${cfg.package}/bin/jarvis gui --no-browser --no-server --frontend-port ${toString cfg.frontendPort}";
        Restart = "on-failure";
        RestartSec = 5;
        StateDirectory = "jarbas";
        UMask = "0077";

        ProtectSystem = "strict";
        # read-only: idem backend (ExecStart em /home/nixos/jarbas-venv)
        ProtectHome = "read-only";
        PrivateTmp = true;
        ProtectKernelTunables = true;
        ProtectControlGroups = true;
        NoNewPrivileges = true;
        RestrictSUIDSGID = true;
        # vite escreve cache em node_modules/.vite dentro do checkout
        ReadWritePaths = [ cfg.stateDir cfg.frontendDir ];
      };
      environment = {
        OPENJARVIS_HOME = cfg.stateDir;
        # npm precisa escrever cache/log — ProtectHome=read-only impede
        # /home, PrivateTmp dá /tmp privado e gravável.
        HOME = "/tmp";
        # Fallback via __file__ nao vale em wheel; explicito e robusto.
        OPENJARVIS_FRONTEND_DIR = cfg.frontendDir;
      };
    };
  };
}
