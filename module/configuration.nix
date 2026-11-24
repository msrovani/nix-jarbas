{ config, lib, pkgs, ... }:

{
  imports = [
    <nixos-wsl/modules>
    # Modulo JARBAS: services.ollama + estado do organismo
    # (flake do workspace — import direto via path absoluto)
    /mnt/c/Users/msrov/Documents/JARBAS/module/organismo.nix
    # Fase 1: units systemd do OpenJarvis (backend + frontend)
    /mnt/c/Users/msrov/Documents/JARBAS/module/services.nix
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

  # Fase 1: organismo ativo — backend (:8000) + frontend (:5173) sob systemd
  services.jarbas-openjarvis.enable = true;

  system.stateVersion = "26.05";
}
