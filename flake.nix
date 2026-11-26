{
  description = "JARBAS — organismo NixOS + OpenJarvis + neural-sgdb + AETHER";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    # Fase 7 (LIVE USB 32 GB): construir ISO/live a partir do mesmo flake.
    nixos-generators.url = "github:nix-community/nixos-generators";
    nixos-generators.inputs.nixpkgs.follows = "nixpkgs";
    # Fase 1 (a adicionar quando o clone do OpenJarvis existir):
    #   uv2nix / pyproject-nix — empacotar o workspace uv do OpenJarvis
    # Fase 3 (a adicionar):
    #   rust-overlay — toolchain do AETHER pinada (evita #1212 1.88 vs 1.89)
    # Fase 7 (a adicionar):
    #   nixos-generators ou modulo isoImage — live USB 32GB
  };

  outputs = { self, nixpkgs, nixos-generators }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
    in
    {
      # ── Fase 0: devshell de bancada (WSL2, CPU-only) ──────────────
      # Aceite: `nix develop` entra no shell com uv/rust/node;
      #         `ollama serve` responde em localhost:11434.
      devShells.${system}.default = pkgs.mkShell {
        name = "jarbas-dev";

        packages = with pkgs; [
          uv
          python312
          rustc
          cargo
          rustfmt
          clippy
          pkg-config
          openssl
          # Frontend exige npm >=11.19 (package.json) — nodejs_22 traz npm10
          nodejs_24
          git
          direnv
          nix-direnv
          # Testes de deployment (download-ollama.sh) usam unzip;
          # no FHS/CI vem de serie, no NixOS nao.
          unzip
          zip
          # CPU-only por decisão do plano: GPU vive no live USB (Fase 7)
          # Com `ollama-cuda` no WSL2 é o elo fraco que decidimos ELIMINAR.
          ollama
        ];

        shellHook = ''
          export JARVIS_HOME="$PWD"
          # OLLAMA_HOST NÃO é exportado aqui: o default do OpenJarvis já é
          # http://localhost:11434; um valor scheme-less (127.0.0.1:11434)
          # quebra o parse da URL do engine (vira //127.0.0.1... e os mocks
          # respx dos testes não casam). Ver engine/ollama.py.
          # Fase 1: wheels manylinux (numpy, onnxruntime, faiss...) precisam
          # de libstdc++/libgcc — no NixOS elas fora do FHS e NÃO estão no
          # LD_LIBRARY_PATH padrão ("libstdc++.so.6: cannot open..." #numpy).
          export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath ([ pkgs.stdenv.cc.cc.lib pkgs.zlib ])}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
          # Fase 1: __pycache__ em ext4 (HOME), não em /mnt/c (9p) —
          # import do openjarvis levava 10s (8s só de I/O 9p); o timeout
          # de 10s dos testes de complexity estourava sob carga xdist.
          export PYTHONPYCACHEPREFIX="''${XDG_CACHE_HOME:-$HOME/.cache}/jarbas/pycache"
          # Fase 2+: nsgdb e AETHER entram aqui como pacotes/serviços
          echo "┌─ JARBAS devshell (Fase 1 — bancada CPU) ──"
          echo "│  uv · python3.12 · rust · node22 · ollama(cpu)"
          echo "│  JARVIS_HOME=$JARVIS_HOME"
          echo "└─ LD_LIBRARY_PATH: libstdc++ (manylinux wheels)"
        '';
      };

      # ── Modulo NixOS exportado (Fase 0+): serviços do organismo ───
      # Uso: importar em configuration.nix do NixOS-WSL
      #   imports = [ inputs.jarbas.nixosModules.jarbas ];
      nixosModules.jarbas = { config, lib, pkgs, ... }: {
        # Ollama como serviço declarado — CPU agora, GPU na Fase 7
        # com gate numérico tok/s (primeiro-boot do live USB).
        # NixOS 26.05: acceleration removido -> package (ollama-cpu/cuda/rocm/vulkan)
        services.ollama = {
          enable = true;
          package = pkgs.ollama-cpu; # decisão: WSL2 = dev CPU-only
        };

        # Estado do organismo em dir declarado — Fase 7 liga isto ao /persist
        # (impermanence): memória, traces e telemetria viajam na USB.
        # Nota: NixOS-WSL usa grupo "users" como primário do user nixos.
        systemd.tmpfiles.rules = [
          "d /var/lib/jarbas 0750 nixos users -"
          "d /var/lib/jarbas/traces 0750 nixos users -"
          "d /var/lib/jarbas/telemetry 0750 nixos users -"
          "d /var/lib/jarbas/nsgdb 0750 nixos users -"
        ];

        # Fase 1: jarvis-backend.service, jarvis-frontend.service,
        #         nsgdb.service, aether-daemon.service — cada um com
        #         hardening (ProtectSystem=strict, StateDirectory=).
      };

      # ── Fase 7: nixosConfigurations.jarvis-live (isoImage) ────────
      # Boot em PC limpo → chat <3 min → memória recallável → gate tok/s.
      # Organismo completo no live (backend + aether-api + organismo);
      # user=nixos.
      nixosConfigurations.jarvis-live = nixos-generators.nixosGenerate {
        inherit pkgs;
        format = "iso";
        modules = [
          ./module/organismo.nix
          ./module/services.nix
          ./module/aether-service.nix
          ./module/live-usb.nix
          {
            services.jarbas-openjarvis.enable = true;
            services.aether-api.enable = true;
          }
        ];
      };
    };
}
