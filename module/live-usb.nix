# module/live-usb.nix — config de boot do live USB (Fase 7, PLANO-JARBAS §7)
#
# Deltas reais entregues:
#   1. **zram**: swap comprimido na low-mem boot do live (sem specialias).
#   2. **primeiro boot — detectar GPU/CPU e aplicar perfil via nixos-rebuild**
#      (script modules/f7-profile.sh). Elimina o elo fraco CUDA/WSL pela
#      *eliminação*, não por conserto (F0a).
#   3. **model-fit runtime (llmfit)**: primeiro boot perfila o HW e escolhe
#      o melhor modelo (catálogo + score + tps estimado), puxa via ollama e
#      registra no nsgdb (hipocampo lembra o fit deste hardware).
#   4. **degraded mode**: se detectores falharem — warning no journal, boot
#      segue degradado (health gates F4 não quebram).
{ config, lib, pkgs, ... }:
let
  f7ProfileScript = pkgs.writeShellScriptBin "jarbas-f7-profile"
    (lib.readFile ./f7-profile.sh);

  # W3: persona + decoding do organismo vêm de module/cortex/* e são semeados
  # pelo jarbas-firstboot (services.jarbasFirstboot.seedConfig/seedSoul no
  # flake). Sem isso o console rodava nos defaults (~jarbas/.openjarvis
  # inexistente): system prompt em inglês, temperature 0.7, sem persona.

  # W2-12: o shell do usuário do live É o chat do Jarbas (boot → prompt).
  # O modelo vem de /var/lib/jarbas/model (gravado pelo model-fit do
  # primeiro boot); fallback qwen3:0.6b.
  jarbasConsoleShell = pkgs.writeShellScriptBin "jarbas-console" ''
    MODEL="$(cat /var/lib/jarbas/model 2>/dev/null || true)"
    [ -n "$MODEL" ] || MODEL="qwen3:0.6b"
    # W3: mesmo root de estado do jarvis-backend, senão a persona e o
    # config.toml do organismo não são lidos no chat do tty.
    export OPENJARVIS_HOME="''${OPENJARVIS_HOME:-/var/lib/jarbas}"
    export OLLAMA_HOST="''${OLLAMA_HOST:-http://127.0.0.1:11434}"
    exec ${config.services.jarbas-openjarvis.package}/bin/jarvis chat \
      --engine ollama --model "$MODEL" --num-ctx 4096
  '';

  # Baixa o modelo com retry (a rede do live pode demorar a subir).
  pullModelScript = pkgs.writeShellScript "jarbas-pull-model" ''
    # Modelos não são persistidos (decisão de tamanho no plano), então o
    # pull roda a cada boot de live. Se o model-fit já deixou o modelo no
    # catálogo do ollama, não baixa de novo.
    if ${pkgs.ollama}/bin/ollama list 2>/dev/null | grep -q "qwen3:0.6b"; then
      echo "[pull] qwen3:0.6b já presente no catálogo local"
      exit 0
    fi
    for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
      echo "[pull] tentativa $i — ollama pull qwen3:0.6b"
      if ${pkgs.ollama}/bin/ollama pull qwen3:0.6b; then
        echo "[pull] modelo disponível"
        exit 0
      fi
      echo "[pull] falhou (rede/ollama não pronto); retry em 15s"
      sleep 15
    done
    echo "[pull] modelo indisponível após 12 tentativas (modo degradado)"
    exit 0
  '';

  # W2-11: o gate tok/s (module/f7-profile.sh) pode pedir rollback para CPU.
  # O perfil é lido do ambiente no rebuild; default é CPU (seguro no live).
  envOr = name: fallback:
    let value = builtins.getEnv name;
    in if value == "" then fallback else value;
  profileEnv = builtins.getEnv "JARBAS_OLLAMA_PROFILE";
  ollamaProfile = if builtins.elem profileEnv [ "cpu" "cuda" "rocm" ]
    then profileEnv else "cpu";
  ollamaPkg =
    if ollamaProfile == "cuda" && pkgs ? ollama-cuda then pkgs.ollama-cuda
    else if ollamaProfile == "rocm" && pkgs ? ollama-rocm then pkgs.ollama-rocm
    else pkgs.ollama-cpu;
in
{
  # W2-11: ollama do live segue o perfil escolhido pelo gate de primeiro boot.
  services.ollama = {
    enable = lib.mkDefault true;
    package = lib.mkDefault ollamaPkg;
  };

  # Kernel mais recente no live USB (Linux 7.3.5; o default do pin é 6.18).
  # A bancada WSL não é afetada — isto vale só para a ISO.
  boot.kernelPackages = pkgs.linuxKernel.packages.linux_7_3;
  # Diagnóstico: console serial em arquivo (o VNC só mostra o vídeo).
  boot.kernelParams = [ "console=ttyS0,115200" ];

  # zram: swap comprimido, libera low-mem boot (settings = ini do zram-generator)
  services.zram-generator = {
    enable = true;
    settings = {
      zram0 = {
        zram-size = "8G";
        # compression-algorithm = "zstd";
      };
    };
  };

  # uv (uvx llmfit) + ollama CLI no PATH do live
  environment.systemPackages = with pkgs; [ uv ollama python3 curl ];

  # W3: persona + config do OpenJarvis no state dir do organismo.
  # Desde o firstboot (module/firstboot.nix) os arquivos são semeados APENAS
  # quando ausentes, porque /var/lib/jarbas agora pode ser bind-mount do
  # /persist no próprio USB. Copiar a cada boot (tmpfiles `C`) sobrescreveria
  # a configuração do usuário guardada entre reinicializações.
  systemd.tmpfiles.rules = [
    "d /var/lib/jarbas 0750 jarbas jarbas -"
  ];

  # scripts do organismo deployados no live (f7 profile + model-fit)
  environment.etc."jarbas/f7-profile.sh".source = ./f7-profile.sh;
  environment.etc."jarbas/f7-model-fit.py".source =
    ../scripts/f7-model-fit.py;

  # wrapper: model-fit. Dois caminhos:
  #   1. bancada WSL (venv uv do organismo) → f7-model-fit.py original;
  #   2. live USB (pacote na store, SEM venv) → llmfit via uvx + ollama pull.
  #      O modelo escolhido é gravado em /var/lib/jarbas/model para o shell
  #      do chat usar. O registro no nsgdb é opcional (binário não vem na ISO).
  environment.etc."jarbas/jarbas-model-fit".source =
    pkgs.writeShellScript "jarbas-model-fit" ''
      #!/usr/bin/env bash
      set -uo pipefail
      VENV=""
      for c in /var/lib/jarbas/venv /home/nixos/jarbas-venv; do
        [ -x "$c/bin/python" ] && VENV="$c" && break
      done
      if [ -n "$VENV" ]; then
        exec "$VENV/bin/python" /etc/jarbas/f7-model-fit.py "$@"
      fi

      echo "[model-fit] live: sem venv do organismo — usando llmfit via uvx"
      export HOME="''${HOME:-/var/lib/jarbas}"
      export OLLAMA_HOST="''${OLLAMA_HOST:-http://127.0.0.1:11434}"

      # espera o ollama responder (o serviço pode ainda estar subindo)
      for i in 1 2 3 4 5 6 7 8 9 10; do
        curl -s -o /dev/null "$OLLAMA_HOST/api/tags" && break
        echo "[model-fit] ollama não pronto ($i/10); aguardando 5s"
        sleep 5
      done

      MODEL="$(uvx llmfit recommend --json 2>/dev/null | python3 -c '
import json, sys
try:
    doc = json.load(sys.stdin)
except Exception:
    print(""); raise SystemExit
best = None
for m in doc.get("models", []):
    if m.get("fit_level") == "Incompatible":
        continue
    if m.get("category") not in {"Chat", "General", "Reasoning"}:
        continue
    if best is None or (m.get("score") or 0) > (best.get("score") or 0):
        best = m
print((best or {}).get("name") or "")
' 2>/dev/null || true)"

      if [ -z "$MODEL" ]; then
        echo "[model-fit] llmfit indisponível — fallback qwen3:0.6b"
        MODEL="qwen3:0.6b"
      fi
      echo "[model-fit] modelo escolhido: $MODEL"

      if ollama pull "$MODEL"; then
        echo "[model-fit] pull OK: $MODEL"
      else
        echo "[model-fit] pull de $MODEL falhou — fallback qwen3:0.6b"
        MODEL="qwen3:0.6b"
        ollama pull "$MODEL" || echo "[model-fit] fallback também falhou"
      fi

      # o shell do chat lê daqui (fallback qwen3:0.6b)
      mkdir -p /var/lib/jarbas
      printf '%s' "$MODEL" > /var/lib/jarbas/model
      chmod 0644 /var/lib/jarbas/model
      echo "[model-fit] registro: /var/lib/jarbas/model = $MODEL"
    '';

  systemd.services.jarbas-f7-profile = {
    description = "JARBAS Fase 7 — perfil de primeiro boot (GPU/CPU + model-fit)";
    wantedBy = [ "multi-user.target" ];
    after = [ "network.target" ];
    # Degrade: warnings (journal) não quebram o boot — done for HW withoutdetectes
    serviceConfig = {
      Type = "oneshot";
      User = "root";
      ExecStart = "${f7ProfileScript}/bin/jarbas-f7-profile";
      RemainAfterExit = true;
    };
    # python3/curl: o gate mede tok/s via /api/generate do ollama (W2-11).
    environment = {
      F7_TOKS_THRESHOLD = envOr "JARBAS_F7_TOKS_THRESHOLD" "65.7";
      F7_OLLAMA_HOST = envOr "JARBAS_OLLAMA_HOST" "http://127.0.0.1:11434";
    };
    path = with pkgs; [ uv ollama bash python3 curl gawk coreutils nixos-rebuild ];
  };

  # nix-ld: binários manylinux (llmfit via uvx) rodam no NixOS
  programs.nix-ld.enable = true;
  programs.nix-ld.libraries = with pkgs; [ stdenv.cc.cc.lib zlib ];

  # User do live USB (o iso format não cria user automaticamente).
  # Sem senha e sem sudo (wheel): o live não abre uma conta privilegiada.
  # O SHELL do usuário É o chat: login automático → `jarvis chat` direto,
  # sem conflito entre getty e um serviço no mesmo tty1.
  users.users.jarbas = {
    isNormalUser = true;
    extraGroups = [ "networkmanager" "video" ];
    shell = "${jarbasConsoleShell}/bin/jarbas-console";
    openssh.authorizedKeys.keys = [ ];
  };
  environment.shells = [ "${jarbasConsoleShell}/bin/jarbas-console" ];
  users.mutableUsers = true;
  # W1-10/W2-11: autologin SEM privilégio de sudo (sem `wheel`, sem senha
  # vazia). Boot → chat <3min, mas sem escalada para root. Produção pode
  # desligar com: services.getty.autologinUser = lib.mkForce null;
  services.getty.autologinUser = lib.mkForce "jarbas";

  # W2-12: garante o modelo local no primeiro boot (a ISO não traz blobs).
  # Retry + saída no console serial (journal+console) para diagnóstico.
  systemd.services.jarvis-pull-model = {
    description = "JARBAS — garante modelo local para o chat (ollama pull)";
    wantedBy = [ "multi-user.target" ];
    after = [ "network-online.target" "ollama.service" ];
    wants = [ "network-online.target" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      TimeoutStartSec = "45min";
      ExecStart = pullModelScript;
      StandardOutput = "journal+console";
      StandardError = "journal+console";
    };
    environment = {
      OLLAMA_HOST = "http://127.0.0.1:11434";
      # O CLI do ollama entra em panic: "$HOME is not defined" sem isto.
      HOME = "/var/lib/ollama";
    };
  };
}
