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
    aether-src = {
      url = "path:../AETHER";
      flake = false;
    };
    neural-sgdb-src = {
      url = "path:../neural-sgdb";
      flake = false;
    };
    openjarvis-src = {
      url = "path:./OpenJarvis";
      flake = false;
    };
  };

  outputs = { self, nixpkgs, nixos-generators, openjarvis-src, aether-src, neural-sgdb-src }:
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
          # Build puro (A2.7c): a fonte é o input `openjarvis-src` do flake, não
          # um caminho lido do ambiente — `--impure` + JARBAS_OPENJARVIS_SRC
          # deixaram de ser necessários e o input não é mais decorativo. O
          # input já vem com o conteúdo fixado (path:./OpenJarvis), então o
          # filtro antigo só criava variação entre builds.
          src = openjarvis-src;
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

      # ── Empacotamento Nix: AETHER (buildRustPackage) ────────────────────
      aetherPackage = pkgs.rustPlatform.buildRustPackage {
        pname = "aether";
        version = "0.6.8";
        src = aether-src;
        cargoLock.lockFile = "${aether-src}/Cargo.lock";
        # Feature `api` expõe as rotas HTTP (sem ela a borda não existe).
        buildFeatures = [ "api" ];
        # release-unwind: panic=unwind na borda (catch_unwind funciona).
        cargoBuildFlags = [ "--profile" "release-unwind" "--features" "api" ];
        # Skip tests (o release profile não roda testes por padrão).
        doCheck = false;
        # Instala apenas os binários necessários.
        postInstall = ''
          cp target/release-unwind/aether-api $out/bin/ 2>/dev/null || true
          cp target/release/aether-governor $out/bin/ 2>/dev/null || true
        '';
      };

      # ── Empacotamento Nix: neural-sgdb (buildRustPackage) ──────────────
      neuralSgdbPackage = pkgs.rustPlatform.buildRustPackage {
        pname = "neural-sgdb";
        version = "1.7.7";
        src = neural-sgdb-src;
        cargoLock.lockFile = "${neural-sgdb-src}/Cargo.lock";
        doCheck = false;
        # O mcp_server é um example, não um bin — empacotamos via postInstall.
        postInstall = ''
          if [ -f target/release/examples/mcp_server ]; then
            install -m 0755 target/release/examples/mcp_server $out/bin/mcp_server
          fi
        '';
      };

      # ── Frontend OpenJarvis (buildNpmPackage → dist/ estático) ─────────
      openjarvisFrontend = pkgs.buildNpmPackage {
        pname = "jarvis-frontend";
        version = "1.0.0";
        src = "${openjarvis-src}/frontend";
        npmDepsHash = "";
        # Vite build gera dist/ estático
        buildPhase = "npm run build";
        installPhase = ''
          mkdir -p $out/share/jarvis-frontend
          cp -r dist/* $out/share/jarvis-frontend/
        '';
      };

      liveModules = [
        ./module/organismo.nix
        ./module/services.nix
        ./module/aether-service.nix
        # NX.1: anel declarativo (re-export; inerte ate `services.jarbasCortexRing.armRing`)
        ./module/cortex-nix-ring.nix
        ./module/firstboot.nix
        ./module/live-usb.nix
        {
          services.jarbas-openjarvis.enable = true;
          # W2-12 concluído: o live USB usa o pacote da store, não o venv do
          # WSL. O deploy via `nixos-rebuild` na bancada mantém o venv uv.
          services.jarbas-openjarvis.useStorePackage = true;
          services.jarbas-openjarvis.storePackage = "${openjarvisStorePackage}";
          # Firstboot/persistência: detecta 1ª execução, HW, Wi-Fi e gate OpenJarvis.
          services.jarbasFirstboot.enable = true;
          services.jarbasFirstboot.mode = "live";
          services.jarbasFirstboot.openjarvisHome = "/var/lib/jarbas";
          services.jarbasFirstboot.seedConfig = ./module/cortex/config.toml;
          services.jarbasFirstboot.seedSoul = ./module/cortex/SOUL.md;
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

      # ── Bancada: VM com closure completo (aether + nsgdb + openjarvis + ring armado) ──
      labSystem = liveSystem.extendModules {
        modules = [
          {
            services.aether-api = {
              enable = true;
              package = "${aetherPackage}/bin/aether-api";
              nsgdbBin = "${neuralSgdbPackage}/bin/mcp_server";
            };
            systemd.services.aether-governor = {
              description = "AETHER governor - frame AEAF v2";
              wantedBy = [ "multi-user.target" ];
              environment.AETHER_S0_DIR = "/dev/shm";
              serviceConfig.ExecStart =
                "${aetherPackage}/bin/aether-governor --headless --no-lan --quiet";
              serviceConfig.Restart = "always";
            };
            virtualisation.vmVariant = {
              virtualisation.memorySize = 4096;
              virtualisation.cores = 2;
              virtualisation.writableStore = true;
              virtualisation.writableStoreUseTmpfs = false;
              nix.nixPath = [ "nixpkgs=${nixpkgs}" ];
              nix.registry.nixpkgs.flake = nixpkgs;
              services.openssh = {
                enable = true;
                settings.PermitRootLogin = "yes";
                settings.PasswordAuthentication = true;
              };
              users.users.root.initialPassword = "qemu-test";
              services.getty.autologinUser = lib.mkVMOverride "root";
              environment.systemPackages = [ pkgs.openssl aetherPackage ];
              services.jarbasCortexRing = {
                enable = true;
                armRing = true;
                receiptSecretFile = "/run/secrets/aether-hitl-secret";
                receiptPublicKeyFile = "/run/secrets/aether-hitl-pub";
              };
            };
          }
        ];
      };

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
      packages.${system} = {
        openjarvis = openjarvisStorePackage;

        # Ensaio de boot em VM (item 7 do plano): unit systemd real, retomada
        # em HW idêntico e Wi-Fi salvo/restaurado. Fora de `checks` porque
        # precisa de /dev/kvm e roda em minutos: `nix build .#firstboot-vm-test`.
        firstboot-vm-test = pkgs.testers.runNixOSTest ./tests/firstboot-vm.nix;
      };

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
          # P3.5: lint/typecheck/shellcheck disponíveis no devShell.
          ruff
          mypy
          shellcheck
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

      # ── Checks: a suíte Python roda no `nix flake check` (P3.5) ───
      checks.${system} = {
        python-tests =
          pkgs.runCommand "jarbas-python-tests" {
            nativeBuildInputs = [ pkgs.python312 ];
          } ''
            cp -r ${./python} ./python
            mkdir -p scripts
            cp ${./scripts/nx-ring.py} scripts/nx-ring.py
            cp ${./scripts/jarbas_socket_bridge.py} scripts/jarbas_socket_bridge.py
            export PYTHONDONTWRITEBYTECODE=1
            python -m unittest discover -s python/jarbas_system0/tests
            touch $out
          '';

        # Máquina de estados de primeiro boot/retomada (live USB e disco).
        boot-tests =
          pkgs.runCommand "jarbas-boot-tests" {
            nativeBuildInputs = [ pkgs.python312 ];
          } ''
            cp -r ${./python} ./python
            export PYTHONDONTWRITEBYTECODE=1
            python -m unittest discover -s python/jarbas_boot/tests
            touch $out
          '';

        # Bancada do helper root do anel (sem systemd, sem root): roda o script
        # REAL de `nosd-nix-apply` (mesmo `ExecStart` do `jarvis-lab`) contra
        # os cenários adversariais. `install` é o único binário substituído
        # (o original exige root + grupo `nosd`); `nixos-rebuild` é stub.
        nix-ring-helper =
          pkgs.runCommand "jarbas-nix-ring-helper" {
            nativeBuildInputs = [
              pkgs.bash
              pkgs.coreutils
              pkgs.gnugrep
              pkgs.gnused
            ];
            helper = labSystem.config.system.build.nosd-nix-apply;
          } ''
            cp ${./scripts/nx1-helper-test.sh} nx1-helper-test.sh
            bash nx1-helper-test.sh --helper "$helper"
            touch $out
          '';
      };

      # ── Modulo NixOS exportado (Fase 0+): serviços do organismo ───
      # Uso: importar em configuration.nix do NixOS-WSL
      #   imports = [ inputs.jarbas.nixosModules.jarbas ];
      # O estado declarado (tmpfiles) mora em `module/organismo.nix`; antes era
      # copiado aqui e já tinha divergido (faltavam /bin/true, aether/, ...).
      # Sequência de boot/primeiro uso (live USB e disco instalado).
      # Importe junto com o módulo do organismo e ligue com
      #   services.jarbasFirstboot.enable = true;
      nixosModules.jarbas-firstboot = ./module/firstboot.nix;

      nixosModules.jarbas = { pkgs, ... }: {
        imports = [ ./module/organismo.nix ];
        # Ollama como serviço declarado — CPU agora, GPU na Fase 7
        # com gate numérico tok/s (primeiro-boot do live USB).
        # NixOS 26.05: acceleration removido -> package (ollama-cpu/cuda/rocm/vulkan)
        services.ollama = {
          enable = true;
          package = pkgs.ollama-cpu; # decisão: WSL2 = dev CPU-only
        };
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

      # Bancada/VM: anel NX.1 armado (o helper root real pode ser extraído e
      # exercitado com `scripts/nx1-helper-test.sh` antes de tocar o metal).
      nixosConfigurations.jarvis-lab = labSystem;
    };
}
