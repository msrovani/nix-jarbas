{
  description = "JARBAS — organismo NixOS + OpenJarvis + neural-sgdb + AETHER";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    # Fase 7 (LIVE USB 32 GB): construir ISO/live a partir do mesmo flake.
    nixos-generators.url = "github:nix-community/nixos-generators";
    nixos-generators.inputs.nixpkgs.follows = "nixpkgs";
    # W2-12: fonte do OpenJarvis como input path (inclui arquivos ignorados
    # pelo git do repo pai). Empacotado em `openjarvisStorePackage` e ativado
    # no live USB para que `jarvis` exista dentro da ISO.
    openjarvis-src = {
      url = "path:./OpenJarvis";
      flake = false;
    };
  };

  outputs = { self, nixpkgs, nixos-generators, openjarvis-src }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      lib = nixpkgs.lib;

      # `watchfiles` (transitivo do fastapi) tem um teste upstream que falha
      # no nixpkgs pinado; desabilitamos apenas esse check, não o pacote.
      ojPython =
        pkgs.python312Packages.overrideScope
          (self: super: {
            watchfiles = super.watchfiles.overrideAttrs (oa: { doCheck = false; });
            # `openai` traz numpy/scipy/isort como deps de CHECK (pesadas e
            # frágeis no WSL). O runtime do pacote não precisa delas.
            openai = super.openai.overrideAttrs (oa: { doCheck = false; });
          });

      # ── W2-12: OpenJarvis empacotado na store (sem venv mutável) ─────────
      # O source entra como input `path:./OpenJarvis` (ignorado pelo git do
      # pai, mas visível para o flake). As dependências de runtime são as
      # mesmas do pyproject.toml, resolvidas via nixpkgs/python312Packages.
      openjarvisStorePackage =
        ojPython.buildPythonApplication {
          pname = "openjarvis";
          version = "1.0.5+jarbas";
          # O checkout do OpenJarvis é ignorado pelo git do repo pai, então
          # NÃO entra na store do flake por caminho relativo. Em build local
          # use --impure + JARBAS_OPENJARVIS_SRC apontando para o checkout.
          # O fallback relativo cobre um dia o source virar parte do repo.
          src =
            let
              envSrc = builtins.getEnv "JARBAS_OPENJARVIS_SRC";
            in
            if envSrc != "" then
              builtins.path {
                path = /. + envSrc;
                name = "openjarvis-src";
                filter = path: type:
                  type == "directory"
                  || builtins.match ".*(py|toml|md|json|mjs|ts|tsx|css|html|nix|sh|lock|cfg|txt|svg|png|woff2?|ogg|mp3|ica|js)$" path != null;
              }
            else ./OpenJarvis;
          pyproject = true;
          nativeBuildInputs = with ojPython; [
            hatchling
            hatch-vcs
          ];
          # Conjunto mínimo para `jarvis chat`/`serve`/`gui`. Dependências
          # opcionais e pesadas (datasets/pyarrow, posthog/celery, ddgs,
          # nvidia-ml-py) ficam de fora: são importadas sob guarda e não são
          # necessárias para o console do live USB.
          propagatedBuildInputs = with ojPython; [
            aiohttp
            click
            filelock
            httpx
            pydantic
            psutil
            pygments
            pyyaml
            requests
            rich
            tomlkit
            tzdata
            urllib3
            websockets
          ];
          SETUPTOOLS_SCM_PRETEND_VERSION = "1.0.5";
          doCheck = false;
          dontCheckRuntimeDeps = true;
        };

      liveModules = [
        ./module/organismo.nix
        ./module/services.nix
        ./module/aether-service.nix
        # NX.1: anel declarativo (re-export; inerte ate `services.jarbasCortexRing.armRing`)
        ./module/cortex-nix-ring.nix
        ./module/live-usb.nix
        {
          services.jarbas-openjarvis.enable = true;
          # W2-12 concluído: o live USB usa o pacote da store, não o venv do
          # WSL. O deploy via `nixos-rebuild` na bancada mantém o venv uv.
          services.jarbas-openjarvis.useStorePackage = true;
          services.jarbas-openjarvis.storePackage = "${openjarvisStorePackage}";
          # A ISO não contém os binários de AETHER/neural-sgdb (outros repos).
          # Backends caem para o padrão local; o roteamento heurístico segue.
          services.aether-api.enable = false;
          # Na ISO o usuário é `jarbas` (não existe `nixos`).
          services.jarbas-openjarvis.user = "jarbas";
          # Remove os backends nsgdb do backend da ISO: o binário do
          # neural-sgdb não faz parte desta mídia.
          systemd.services.jarvis-backend.environment = lib.mkForce {
            OPENJARVIS_HOME = "/var/lib/jarbas";
            OLLAMA_HOST = "http://127.0.0.1:11434";
            LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [
              pkgs.stdenv.cc.cc.lib
              pkgs.zlib
            ];
          };
        }
      ];

      # nixos-generators (deprecado) devolve a DERIVAÇÃO da ISO, sem `config`.
      # `nix flake check` exige nixosConfigurations.<name>.config.system.build.toplevel;
      # anexamos o config do mesmo conjunto de módulos sem alterar a ISO.
      liveSystem = nixpkgs.lib.nixosSystem {
        inherit system;
        modules = liveModules ++ [
          {
            # Apenas para satisfazer as asserções de `nix flake check`: a ISO
            # real é construída por nixosGenerate com seu próprio layout.
            fileSystems."/" = { device = "/dev/sda1"; fsType = "ext4"; };
            boot.loader.grub.devices = [ "/dev/sda" ];
            system.stateVersion = "26.05";
          }
        ];
      };
    in
    {
      # W2-12: pacote OpenJarvis na store (usado pelo live USB e disponível
      # para `nix build .#openjarvis`).
      packages.${system}.openjarvis = openjarvisStorePackage;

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
          echo "│  uv · python3.12 · rust · node24 · ollama(cpu)"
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
      nixosConfigurations.jarvis-live =
        (nixos-generators.nixosGenerate {
          inherit pkgs;
          format = "iso";
          modules = liveModules;
        }) // { config = liveSystem.config; };
    };
}
