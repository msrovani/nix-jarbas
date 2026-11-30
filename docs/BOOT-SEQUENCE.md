# Sequência de boot e primeiro uso — live USB e disco instalado

Documento operacional do que roda hoje (`module/firstboot.nix` +
`python/jarbas_boot/`) e do que ainda depende de bancada.

## 1. Fluxo

```
UEFI/BIOS
  → kernel/initrd NixOS (squashfs ro + zram)
  → local-fs.target
       tenta montar /dev/disk/by-label/JARBAS_PERSIST em /persist
       (nofail, x-systemd.device-timeout=10s)
  → jarbas-firstboot.service (oneshot)
       ExecStartPre: bind-mount <persist>/jarbas/var-lib → /var/lib/jarbas
       ExecStart:    python -m jarbas_boot.firstboot
  → jarbas-f7-profile.service   (perfil GPU/CPU + gate tok/s + model-fit)
  → jarvis-pull-model.service / ollama / backend / frontend
  → autologin jarbas → jarbas-console (`jarvis chat`)
```

`jarbas-firstboot.service` é declarado com `before=` de `jarbas-f7-profile`,
`jarvis-pull-model`, `jarvis-backend` e `jarvis-frontend`: a decisão de boot
precede qualquer etapa pesada.

## 2. Ramos de decisão

| Condição | Decisão | O que acontece |
|---|---|---|
| `/persist` ausente ou não gravável | `DEGRADED_NO_PERSIST` | Semeia `config.toml`/`SOUL.md` no runtime efêmero, avisa no console/journal que nada será lembrado, não grava estado |
| Sem `state.json` ou sem `markers/provisioned.ok` | `FIRST_BOOT` | Coleta HW, grava relatório e assinatura, persiste Wi-Fi, avalia o gate do OpenJarvis e grava estado + markers |
| `provisioned.ok` + assinatura de HW igual | `RESUME_SAME_HW` | Pula coleta/relatório de HW e a reconfiguração; `f7-profile` reaplica perfil gravado e sai |
| `provisioned.ok` + assinatura diferente | `RESUME_DIFFERENT_HW` | Preserva dados do usuário, marca `hw_mismatch`, invalida `markers/nixos.profile.applied` e `markers/f7-profile.done`; o f7 recalcula o perfil |

A decisão e o resumo saem em JSON no stdout e em `<persist>/jarbas/logs/firstboot.log`.

## 3. Layout persistente

```
<persist>/jarbas/
  state.json                     estado canônico (escrita atômica)
  markers/
    provisioned.ok
    openjarvis.configured
    hw-signature.json
    nixos.profile.applied
    f7-profile.done
    last_boot_ok
  hw/report-<timestamp>.json     relatório completo (só quando o baseline muda)
  hw-signature.json              assinatura + relatório de origem
  networkmanager/system-connections/   perfis NM (0700 no dir, 0600 nos arquivos)
  openjarvis/                    espaço reservado a estado extra do organismo
  nixos/profile                  perfil aplicado (cpu/cuda/rocm)
  var-lib/                       destino do bind-mount de OPENJARVIS_HOME
  logs/firstboot.log
  import/                        espaço reservado para importações
```

- `live`: `<persist>` = `/persist` (partição `JARBAS_PERSIST` no próprio USB).
- `installed`: `<persist>` = `/var/lib/jarbas-persist` por padrão (diretório na
  raiz do disco quando não há partição rotulada), ou o caminho definido em
  `services.jarbasFirstboot.persistMountPoint`.

Sem `JARBAS_PERSIST`, o live continua funcionando em modo degradado: nada é
lembrado no próximo boot, e isso é dito explicitamente.

## 4. Assinatura de hardware

Entram no hash: arquitetura, modo de boot (UEFI/BIOS), modelo e número de
núcleos lógicos da CPU, RAM total arredondada em GiB, DMI (`sys_vendor`,
`product_name`, `product_uuid`, `board_vendor`, `board_name`) quando legível e
GPUs por vendor/device/classe.

Não entram: kernel, MAC, IP, hostname, temperatura, carga, relógio e seriais de
periféricos removíveis. Trocar o pendrive, o monitor ou a rede não invalida o
baseline.

## 5. Wi-Fi

- Conexões do NetworkManager são copiadas para
  `<persist>/jarbas/networkmanager/system-connections` (dir `0700`, arquivos
  `0600`) no boot e no shutdown (`jarbas-nm-persist-save`).
- No boot, perfis ausentes no sistema são restaurados a partir do persist —
  nunca sobrescrevendo uma conexão já ativa.
- Sem rede no primeiro boot: `jarbas-wifi status|scan|connect <SSID>` no console.
  A senha é lida sem eco, não é registrada em log e não é impressa.
- O `f7-profile` só consegue `ollama pull`/`nixos-rebuild` remoto depois que a
  rede sobe; sem ela o boot segue degradado com o modelo padrão.

## 6. Gate do OpenJarvis

`openjarvis.configured` é gravado apenas quando existem, em `OPENJARVIS_HOME`:

- `config.toml` não vazio com seção reconhecida (`[intelligence]`,
  `[system_prompt]` ou `[engine`);
- `SOUL.md` (persona).

A semeadura usa `services.jarbasFirstboot.seedConfig` / `seedSoul` e **nunca
sobrescreve** arquivos existentes — é o que permite ao usuário editar a persona
e manter a edição entre boots.

## 7. Sistema instalado em disco

O mesmo módulo roda com `mode = "installed"`:

```nix
services.jarbasFirstboot = {
  enable = true;
  mode = "installed";
  # importa Wi-Fi/OpenJarvis/modelo do USB na primeira inicialização:
  # importSource = "/run/media/jarbas/JARBAS_PERSIST";
};
```

A primeira inicialização no disco executa o mesmo `FIRST_BOOT` (o
`state.json` do USB não é copiado como baseline cego) e passa a persistir em
`/var/lib/jarbas-persist`. A importação opcional copia
`jarbas/openjarvis`, `jarbas/networkmanager/system-connections`, `jarbas/nixos`,
`jarbas/model` e `jarbas/f7-ollama-profile` quando a origem tem `state.json`.

## 8. Operação

```bash
jarbas-firstboot-status                 # decisão, markers e assinatura atuais
jarbas-firstboot --print-decision       # só a decisão + assinatura
jarbas-wifi status|scan|connect <SSID>
```

Build da ISO do live (a fonte do OpenJarvis não está no git deste repo):

```bash
scripts/build-live-iso.sh     # passa --override-input openjarvis-src
                              # e atualiza scripts/jarvis-live.iso-link
```

Para forçar uma reconfiguração de hardware: apagar
`<persist>/jarbas/markers/f7-profile.done` (o perfil é recalculado no próximo
boot). Para forçar o fluxo completo de primeira inicialização: apagar
`<persist>/jarbas/markers/provisioned.ok` — dados do usuário permanecem.

## 9. Ensaio em VM

`nix build .#firstboot-vm-test` (NixOS test, precisa de `/dev/kvm`) sobe uma
VM com o módulo real e verifica, na unit de verdade:

1. primeiro boot → `FIRST_BOOT`, `provisioned.ok`, assinatura de HW, persona
   semeada em `<persist>/jarbas/var-lib` e visível no bind-mount;
2. segundo boot em HW idêntico → `RESUME_SAME_HW`, com a edição do usuário no
   `config.toml` preservada;
3. conexão do NetworkManager salva em `<persist>/jarbas/networkmanager`
   (`0600`) e restaurada no boot seguinte;
4. sem persist gravável → `DEGRADED_NO_PERSIST` sem quebrar o boot;
5. segundo nó em modo `installed`: o mesmo fluxo com persist default
   `/var/lib/jarbas-persist`, `FIRST_BOOT` e depois `RESUME_SAME_HW`.

## 10. Limites conhecidos (honestos)

- `nixos-rebuild switch` dentro do live continua sendo o elo frágil: a raiz é
  squashfs read-only. O `f7-profile` não aborta mais o boot nesse caso — ele
  registra `failed` em `<persist>/jarbas/nixos/rebuild-status`, segue em cpu
  (default do ISO) e deixa o `model-fit`/chat funcionando. A troca efetiva de
  pacote GPU só acontece em bancada com store persistente.
- Modelos do Ollama **não** são persistidos: o módulo do nixpkgs usa
  `DynamicUser` + `StateDirectory`, cujo uid muda a cada boot com `/var/lib`
  efêmero, então bind-mount do cache no USB deixaria blobs órfãos. O
  `jarvis-pull-model` passou a checar o catálogo local antes de puxar, e o
  `model-fit` continua escolhendo o modelo por hardware a cada boot.
- A partição `JARBAS_PERSIST` precisa ser criada/rotulada fora do instalador;
  não há passo automático de particionamento do pendrive.
- ISO real e o fluxo `installed` em metal **não** foram executados; o fluxo
  `installed` foi validado apenas por avaliação Nix (layout + units).
