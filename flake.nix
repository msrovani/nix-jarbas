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
      # ── OpenJarvis source via fetchGit (gitignored no repo pai) ─────────
      # `path:./OpenJarvis` falha em pure eval porque o diretório é
      # gitignored e não existe na flake source tree. `fetchGit` com URL
      # absoluta resolve do filesystem real.
      openjarvisSource = builtins.fetchGit {
        url = "file:///mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis";
        ref = "main";
        shallow = true;
      };
      openjarvisStorePackage =
        ojPython.buildPythonApplication {
          pname = "openjarvis";
          version = "1.0.5+jarbas";
          src = openjarvisSource;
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

      # ── AETHER/neural-sgdb: empacotamento Nix é FUTURO ─────────────────
      # O smoke provou que os binários via shared dir funcionam. O
      # empacotamento Nix completo (buildRustPackage com cargoHash correto)
      # é a próxima fase — não bloqueia o E2E atual.
      # Em produção metal: JARBAS_AETHER_BIN + JARBAS_NSGDB_BIN env vars.

      # ── Binários AETHER (pré-compilados no WSL, copiados para a store) ──
      aetherPkg = pkgs.stdenv.mkDerivation {
        pname = "aether-bin";
        version = "0.6.8";
        src = ./nix/aether-bin;
        nativeBuildInputs = [ pkgs.autoPatchelfHook ];
        buildInputs = [ pkgs.stdenv.cc.cc.lib pkgs.glibc pkgs.openssl ];
        dontBuild = true;
        installPhase = ''
          mkdir -p $out/bin
          cp aether-api $out/bin/aether-api
          cp aether-governor $out/bin/aether-governor
          chmod +x $out/bin/*
        '';
      };

      # ── Frontend estático minimal ───────────────────────────────────────
      frontendPkg = pkgs.runCommand "jarvis-frontend-dist" { } ''
        mkdir -p $out/share/jarvis-frontend
        cp ${./nix/frontend-dist/index.html} $out/share/jarvis-frontend/
      '';

      # ── Servidor estático do frontend (python3 http.server da store) ────
      frontendServerPkg = pkgs.writeShellScriptBin "jarvis-frontend-serve" ''
        exec ${pkgs.python3}/bin/python3 -m http.server 5173 --bind 0.0.0.0 --directory ${frontendPkg}/share/jarvis-frontend
      '';

      liveModules = [
        ./module/organismo.nix
        ./module/services.nix
        ./module/aether-service.nix
        # NX.1: anel declarativo (re-export; inerte ate `services.jarbasCortexRing.armRing`)
        ./module/cortex-nix-ring.nix
        ./module/firstboot.nix
        ./module/live-usb.nix
        # Arg extra para module/live-inline.nix (host eval). No guest, o
        # /etc/nixos/configuration.nix fornece o mesmo arg com o outPath
        # baked (o fetchGit de /mnt/c não existe dentro da VM).
        { _module.args.openjarvisStorePackage = openjarvisStorePackage; }
        # Bloco inline extraído para arquivo: o guest reconstrói a config
        # importando os mesmos módulos da store (Fase 2 do anel NX.1).
        ./module/live-inline.nix
      ];

      # ── Bancada: VM com AETHER via shared dir (approach validado no smoke) ──
      # Config extraída para arquivos reutilizáveis: o guest re-avalia a
      # MESMA config em `nixos-rebuild switch` offline via
      # /etc/nixos/configuration.nix (gerado pelo bootstrap em
      # module/lab-common.nix). Hardware de VM (useBootLoader, diskSize,
      # forwards, additionalPaths) fica aqui — só existe no contexto VM.
      labSystem = liveSystem.extendModules {
        modules = [
          ./module/lab-common.nix
          ./module/lab-services.nix
          {
            virtualisation.vmVariant = {
              virtualisation.useBootLoader = true;
              virtualisation.useNixStoreImage = true;
              virtualisation.diskSize = 6144;
              virtualisation.memorySize = 4096;
              virtualisation.cores = 2;
              # Overlay persistente sobre /nix/store (grava no qcow2)
              virtualisation.writableStore = true;
              virtualisation.writableStoreUseTmpfs = false;
              # Fonte JARBAS na store: o guest importa os módulos de
              # /etc/nixos/configuration.nix direto da store (offline).
              virtualisation.additionalPaths = [
                ./.
                nixpkgs
                aetherPkg
                frontendPkg
                frontendServerPkg
                openjarvisStorePackage
                pkgs.glibc
                pkgs.stdenv.cc.cc.lib
                pkgs.openssl
                pkgs.python3
                # Fragmento permitido pelo allowlist do anel (Fase 2):
                # pre-built na store para o rebuild offline do guest.
                pkgs.hello
              ];
              virtualisation.forwardPorts = [
                { from = "host"; host.port = 2222; guest.port = 22; }
                { from = "host"; host.port = 15173; guest.port = 5173; }
                { from = "host"; host.port = 18000; guest.port = 8000; }
                { from = "host"; host.port = 18100; guest.port = 8100; }
              ];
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
        aether-bin = aetherPkg;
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
