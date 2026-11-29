# cortex-nix-ring.nix — anel declarativo NixOS do JARBAS (NX.1).
#
# O organismo só toca `/etc/nixos/ai-managed.nix`, e só pelo pipeline de
# `scripts/nx-ring.py`: allowlist -> build-vm -> token HITL (authority 255)
# -> instalação atômica -> switch -> guard de 30 s.
#
# Este módulo entrega a parte declarativa: diretórios de estado, ferramenta
# (`jarvis-nx-ring`, é ela que emite o HitlCard para o humano) e o watchdog
# `nosd-post-switch-guard`, que desfaz o switch se o organismo não provar
# saúde na janela (`score < minScore`, contradições >= 3 ou S0 inválido).
#
# Uso:
#   imports = [ ./cortex-nix-ring.nix ];
#   services.jarbas-cortex-ring.enable = true;
#
# O script é procurado em `../scripts/nx-ring.py` (layout do repo, `module/`
# ao lado de `scripts/`) e em `./scripts/nx-ring.py` (layout achatado, quando
# os módulos são copiados para `/etc/nixos/`). Os deploys precisam copiá-lo.
#
# O import de `ai-managed.nix` é condicional e usa o default de `managedFile`:
# o sistema de módulos avalia `imports` antes das opções, então o caminho é
# fixo aqui de propósito (evita recursão). Quem sobrescrever `managedFile`
# importa o arquivo explicitamente.
{ config, lib, pkgs, ... }:

let
  cfg = config.services.jarbas-cortex-ring;

  defaultManagedFile = "/etc/nixos/ai-managed.nix";

  ringScript = lib.findFirst builtins.pathExists null [
    ../scripts/nx-ring.py
    ./scripts/nx-ring.py
  ];

  # O script é stdlib puro; trocamos o shebang por um interpretador da store.
  ringSource =
    if ringScript == null then
      ""
    else
      builtins.replaceStrings
        [ "#!/usr/bin/env python3" ]
        [ "#!${cfg.pythonPackage.interpreter}" ]
        (builtins.readFile ringScript);

  ringTool = pkgs.writeTextFile {
    name = "jarvis-nx-ring";
    executable = true;
    text = ringSource;
  };
in
{
  imports = lib.optional (builtins.pathExists defaultManagedFile) defaultManagedFile;

  options.services.jarbas-cortex-ring = {
    enable = lib.mkEnableOption ''
      anel declarativo NixOS do JARBAS (validação, HITL, switch e guard de 30 s)
    '';

    stateDir = lib.mkOption {
      type = lib.types.path;
      default = "/var/lib/nosd";
      description = ''
        Estado do anel: `staging/`, `pins/`, `transcript.jsonl` e o marcador
        `armed.json` que o watchdog consome.
      '';
    };

    stagingDir = lib.mkOption {
      type = lib.types.path;
      default = "/var/lib/nosd/staging";
      description = "Onde o patch candidato é montado antes do build-vm.";
    };

    managedFile = lib.mkOption {
      type = lib.types.path;
      default = defaultManagedFile;
      description = ''
        Arquivo que o anel pode reescrever. O default é o único importado
        automaticamente por este módulo.
      '';
    };

    guardDelaySec = lib.mkOption {
      type = lib.types.ints.positive;
      default = 30;
      description = ''
        Janela do watchdog pós-switch: sem prova de saúde nesse intervalo, o
        anel restaura a geração anterior (pin).
      '';
    };

    minScore = lib.mkOption {
      type = lib.types.ints.between 0 100;
      default = 60;
      description = "Score mínimo (`NOSD_SCORE`/`--score`) para manter o switch.";
    };

    pythonPackage = lib.mkOption {
      type = lib.types.package;
      default = pkgs.python3;
      defaultText = lib.literalExpression "pkgs.python3";
      description = "Interpretador da ferramenta do anel (somente stdlib).";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = ringScript != null;
        message = ''
          services.jarbas-cortex-ring: scripts/nx-ring.py não encontrado.
          Copie-o para /etc/nixos/scripts/nx-ring.py (ou mantenha module/ e
          scripts/ lado a lado no checkout) antes do nixos-rebuild.
        '';
      }
      {
        assertion = cfg.stagingDir != cfg.managedFile;
        message = "services.jarbas-cortex-ring: stagingDir não pode ser o arquivo gerenciado.";
      }
    ];

    systemd.tmpfiles.rules = [
      "d ${cfg.stateDir} 0750 root root -"
      "d ${cfg.stagingDir} 0750 root root -"
      "d ${cfg.stateDir}/pins 0750 root root -"
      "f ${cfg.stateDir}/transcript.jsonl 0640 root root -"
    ];

    # Ferramenta do humano: `jarvis-nx-ring plan` emite o HitlCard/digest.
    environment.systemPackages = [ ringTool ];

    systemd.services.nosd-post-switch-guard = {
      description = "JARBAS: guard do anel declarativo (rollback se degradado)";

      serviceConfig = {
        Type = "oneshot";
        ExecStart = lib.escapeShellArgs [
          (toString ringTool)
          "guard"
          "--check"
          "--state-dir"
          cfg.stateDir
          "--managed"
          cfg.managedFile
          "--min-score"
          (toString cfg.minScore)
        ];
        # Só escreve estado do anel e o arquivo gerenciado (tmp + rename).
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        NoNewPrivileges = true;
        RestrictSUIDSGID = true;
        ReadWritePaths = [
          cfg.stateDir
          cfg.stagingDir
          "/etc/nixos"
        ];
      };
    };

    systemd.timers.nosd-post-switch-guard = {
      description = "JARBAS: janela de prova de saúde após cada switch";
      wantedBy = [ "timers.target" ];
      timerConfig = {
        Unit = "nosd-post-switch-guard.service";
        OnBootSec = "${toString cfg.guardDelaySec}s";
        OnUnitActiveSec = "${toString cfg.guardDelaySec}s";
        AccuracySec = "1s";
      };
    };
  };
}
