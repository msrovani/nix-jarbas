{ config, lib, pkgs, ... }:

{
  imports = [
    <nixos-wsl/modules>
    # W2-10: imports relativos — o contrato I1 exige zero caminho hardcoded.
    # Os scripts de deploy copiam todos os module/*.nix para /etc/nixos/.
    # Modulo JARBAS: services.ollama + estado do organismo
    ./organismo.nix
    # Fase 1: units systemd do OpenJarvis (backend + frontend)
    ./services.nix
    # Fase 3: aether-api (coprocessador cognitivo, I3)
    ./aether-service.nix
    # NX.1: anel declarativo (allowlist -> build-vm -> HITL -> switch -> guard).
    # O proprio modulo importa /etc/nixos/ai-managed.nix quando ele existe.
    ./cortex-nix-ring.nix
  ];

  wsl.enable = true;
  wsl.defaultUser = "nixos";

  # Fase 0: flakes habilitados (declarado aqui porque /etc/nix/nix.conf e gerado)
  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  nix.settings.allowed-users = [ "root" "nixos" ];

  # Bancada CPU-only (decisao do plano: GPU vive no live USB / Fase 7)
  # NixOS 26.05: acceleration removido -> usar package (ollama-cpu/cuda/rocm/vulkan)
  services.ollama = {
    enable = true;
    package = pkgs.ollama-cpu;
  };

  environment.systemPackages = with pkgs; [
    git
    curl
    jq
  ];

  # W2-10: os caminhos de deploy sao opcoes Nix com defaults derivados do flake
  # e overrides via ambiente (documentados em module/services.nix e
  # module/aether-service.nix):
  #   JARBAS_FRONTEND_DIR — raiz do frontend do OpenJarvis
  #   JARBAS_NSGDB_BIN    — binario MCP do neural-sgdb (I1)
  #   JARBAS_AETHER_BIN   — binario aether-api (I3)
  # Os scripts f2-wire-organismo.sh / f3-rebuild.sh exportam esses valores
  # a partir da raiz do checkout antes do nixos-rebuild.

  # Fase 1: organismo ativo — backend (:8000) + frontend (:5173) sob systemd
  services.jarbas-openjarvis.enable = true;
  # Fase 3: AETHER api (:8100) — roteamento aprendido (I3)
  services.aether-api.enable = true;
  # NX.1: anel declarativo two-phase — unica superficie que o organismo
  # reescreve. Implementacao unica em nix/modules/cortex-nix-ring.nix
  # (./cortex-nix-ring.nix e so re-export) e produtor unico dos request
  # files em python/jarbas_system0/nix_ring_gate.py. Inerte ate
  # services.jarbasCortexRing.armRing = true + veredito AETHER (255).
  services.jarbasCortexRing.enable = true;
  # Fase 7: llmfit (binário manylinux via uv tool) — model-fit p/ o HW
  programs.nix-ld.enable = true;
  programs.nix-ld.libraries = with pkgs; [ stdenv.cc.cc.lib zlib ];

  system.stateVersion = "26.05";
}
