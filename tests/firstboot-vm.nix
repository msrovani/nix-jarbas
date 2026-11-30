# Ensaio de boot do `jarbas-firstboot` em VM (NixOS test).
#
# Cobre o que os testes unitários não alcançam: a unit systemd real, o
# bind-mount de OPENJARVIS_HOME, a semeadura de config/SOUL, a retomada em
# HW idêntico (RESUME_SAME_HW) e o caminho de Wi-Fi (salvar/restaurar
# conexões do NetworkManager no persist).
#
# Rodar:  nix build .#firstboot-vm-test -L
# Não entra em `checks` de propósito: exige /dev/kvm (ou QEMU lento).
#
# É um *test spec* (não chama runNixOSTest): o flake o passa para
# `pkgs.testers.runNixOSTest`.
{ pkgs, ... }:
{
  name = "jarbas-firstboot";

  nodes.machine = { config, ... }: {
    imports = [ ../module/firstboot.nix ];

    services.jarbasFirstboot = {
      enable = true;
      mode = "live";
      # Sem dispositivo dedicado: /persist é o diretório do disco da VM.
      mountPersistDevice = false;
      persistMountPoint = "/persist";
      openjarvisHome = "/var/lib/jarbas";
      seedConfig = pkgs.writeText "seed-config.toml" ''
        [intelligence]
        temperature = 0.3
      '';
      seedSoul = pkgs.writeText "seed-SOUL.md" ''
        # SOUL do organismo
      '';
    };

    environment.systemPackages = [
      config.system.build.jarbas-firstboot
      pkgs.python3
    ];

    system.stateVersion = "26.05";
  };

  # Mesmo fluxo depois de instalar em disco: modo `installed` com o persist no
  # caminho default do sistema instalado, sem partição rotulada.
  nodes.installed = { config, ... }: {
    imports = [ ../module/firstboot.nix ];

    services.jarbasFirstboot = {
      enable = true;
      mode = "installed";
      mountPersistDevice = false;
      seedConfig = pkgs.writeText "seed-config.toml" ''
        [intelligence]
        temperature = 0.3
      '';
      seedSoul = pkgs.writeText "seed-SOUL.md" ''
        # SOUL do organismo
      '';
    };

    environment.systemPackages = [
      config.system.build.jarbas-firstboot
      pkgs.python3
    ];

    system.stateVersion = "26.05";
  };

  testScript = ''
    machine.start()
    machine.wait_for_unit("multi-user.target")
    machine.wait_for_unit("jarbas-firstboot.service")

    def decision():
        return machine.succeed(
            "python3 - <<'PY'\n"
            "import json\n"
            "print(json.load(open('/persist/jarbas/state.json'))['last_decision'])\n"
            "PY"
        ).strip()

    # 1) Primeiro boot: provisiona, semeia persona e assina o hardware.
    assert decision() == "FIRST_BOOT", decision()
    machine.succeed("test -f /persist/jarbas/markers/provisioned.ok")
    machine.succeed("test -f /persist/jarbas/markers/hw-signature.json")
    machine.succeed("test -f /persist/jarbas/hw-signature.json")
    machine.succeed("ls /persist/jarbas/hw/report-*.json")
    machine.succeed("grep -q temperature /persist/jarbas/var-lib/config.toml")
    machine.succeed("grep -q 'SOUL do organismo' /var/lib/jarbas/SOUL.md")

    # 2) Segundo boot em HW idêntico: RESUME_SAME_HW, sem sobrescrever edições.
    machine.succeed(
        "printf '\\n# ajuste do usuario\\n' >> /persist/jarbas/var-lib/config.toml"
    )
    machine.succeed("systemctl restart jarbas-firstboot.service")
    assert decision() == "RESUME_SAME_HW", decision()
    machine.succeed("grep -q 'ajuste do usuario' /persist/jarbas/var-lib/config.toml")

    # 3) Wi-Fi: conexão ativa é salva no persist (0700/0600) ...
    machine.succeed("mkdir -p /etc/NetworkManager/system-connections")
    machine.succeed(
        "printf '[connection]\\nid=casa\\ntype=wifi\\n'"
        " > /etc/NetworkManager/system-connections/casa.nmconnection"
    )
    machine.succeed("systemctl restart jarbas-firstboot.service")
    machine.succeed(
        "test -f /persist/jarbas/networkmanager/system-connections/casa.nmconnection"
    )
    machine.succeed(
        "stat -c %a"
        " /persist/jarbas/networkmanager/system-connections/casa.nmconnection"
        " | grep -qx 600"
    )

    # ... e é restaurada no boot seguinte, quando o sistema não a tem.
    machine.succeed("rm /etc/NetworkManager/system-connections/casa.nmconnection")
    machine.succeed("systemctl restart jarbas-firstboot.service")
    machine.succeed("grep -q 'id=casa' /etc/NetworkManager/system-connections/casa.nmconnection")
    machine.succeed(
        "stat -c %a /etc/NetworkManager/system-connections/casa.nmconnection"
        " | grep -qx 600"
    )

    # 4) Sem persist gravável: modo degradado explícito, boot não quebra.
    out = machine.succeed(
        "jarbas-firstboot --persist-root /proc/jarbas-sem-persist"
        " --mode live --print-decision"
    )
    assert "DEGRADED_NO_PERSIST" in out, out

    # 5) Disco instalado: mesmo fluxo, persist no caminho default
    #    (/var/lib/jarbas-persist) e sem partição rotulada.
    installed.start()
    installed.wait_for_unit("jarbas-firstboot.service")
    installed.succeed("test -f /var/lib/jarbas-persist/jarbas/state.json")
    first = installed.succeed(
        "python3 - <<'PY'\n"
        "import json\n"
        "print(json.load(open('/var/lib/jarbas-persist/jarbas/state.json'))"
        "['last_decision'])\n"
        "PY"
    ).strip()
    assert first == "FIRST_BOOT", first
    installed.succeed("systemctl restart jarbas-firstboot.service")
    again = installed.succeed(
        "python3 - <<'PY'\n"
        "import json\n"
        "print(json.load(open('/var/lib/jarbas-persist/jarbas/state.json'))"
        "['last_decision'])\n"
        "PY"
    ).strip()
    assert again == "RESUME_SAME_HW", again
    assert installed.succeed(
        "python3 -c \"import json;"
        "print(json.load(open('/var/lib/jarbas-persist/jarbas/state.json'))"
        "['mode'])\""
    ).strip() == "installed"
  '';
}
