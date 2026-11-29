# NX.1 two-phase — anel declarativo com gate AETHER

Implementado em 2026-11-29 (commit `2378bc6`) a partir da planta do
`NiX-AIOS` (`2f18f2a`, read-only) e do gate `AETHER` (`f1cc5cf`,
`POST /v1/aether/verdict`).

## Por que dois anéis

O repo já tinha `module/cortex-nix-ring.nix` (opções `services.jarbas-cortex-ring`),
que chama `scripts/nx-ring.py` e faz um fluxo **single-phase**:
`validate → build-vm → token HITL → instalação atômica → switch → guard 30 s`.

O anel novo em `nix/modules/` **não substitui** aquele arquivo e **não está
importado** por `module/configuration.nix` nem por `flake.nix`
(`nixosModules`). Ele é opt-in: `services.jarbasCortexRing.enable = true`.
Isso é deliberado — o default é off, o ring é desarmado e nada roda até
existir decisão explícita de armar.

| | legado (`module/`) | NX.1 two-phase (`nix/modules/`) |
|---|---|---|
| prefixo de opções | `services.jarbas-cortex-ring` | `services.jarbasCortexRing` |
| executor | `scripts/nx-ring.py` (CLI Python) | helpers shell `nosd-nix-apply` / `nosd-nix-rollback` |
| gatilho | chamada do CLI | `systemd.path` em `nix-{apply,confirm,rollback}.request` |
| switch | imediato após HITL local | só na Fase 2, com recibo de veredito AETHER |
| rollback | guard de 30 s | `nix-rollback.request` (explícito) |

Os dois podem coexistir no repo (arquivos distintos); **não** importe ambos no
mesmo `configuration.nix` sem decidir qual é o dono de `/etc/nixos/ai-managed.nix`.

## Máquina de estados

```
propose_and_stage(text)
  ├─ valida (parse Nix + denylist)
  ├─ grava  $NOSD_DATA_DIR/staging-ai-managed.nix   (bytes = alvo do sha256)
  └─ se NOSD_NIX_RING=1 → grava nix-apply.request
        │
        ▼  systemd.path nosd-nix-apply
  helper root: cópia p/ /etc/nixos/ai-managed.nix → build-vm → nixos-rebuild test
        │        (bootloader e geração padrão intactos)
        ▼
confirm_switch(staged_path, hitl_token)
  ├─ cert_digest = sha256(staging)
  ├─ POST /v1/aether/verdict  + x-aether-hitl
  └─ só se HTTP 200 + verdict=="Act" + effect_allowed==true → nix-confirm.request
        │
        ▼  systemd.path nosd-nix-apply (de novo)
  helper root: confere ts (TTL 600 s) + verdict_digest == sha256(/etc/nixos/ai-managed.nix)
               → nixos-rebuild switch
```

## Formato dos request files

Todos em `$NOSD_DATA_DIR` (default `/var/lib/nosd`), LF, escrita atômica
(`tmp` + `os.replace`).

`nix-apply.request`

```
staging=/var/lib/nosd/staging-ai-managed.nix
target=/etc/nixos/ai-managed.nix
ts=1795992540
```

`nix-confirm.request` (TTL 600 s)

```
ts=1795992540
verdict_digest=32c2b56f…           # sha256 do staging aprovado
verdict=Act
effect_allowed=true
authority=255
```

`nix-rollback.request`

```
ts=1795992540
reason=denied: http=200 verdict=Propose effect_allowed=False
cert_digest=32c2b56f…
```

O helper lê por `grep '^campo='`, então a **ordem das linhas não importa**;
a ausência de qualquer campo obrigatório é fail-closed.

## Fail-closed — matriz

| resposta do AETHER | `nix-confirm.request` | Fase 2 |
|---|---|---|
| `200` + `Act` + `effect_allowed: true` | gravado | permitida |
| `403` + `Propose`/`needs_hitl` (sem/inválido `x-aether-hitl`) | **não** | bloqueada |
| `200` + `Abstain` (S0 ausente/quarentena) | **não** | bloqueada |
| `200` + `Propose` (latch/HITL) | **não** | bloqueada |
| conexão recusada / timeout | **não** | bloqueada |
| token HITL vazio | **não** (falha antes da rede) | bloqueada |
| `ts` expirado (> 600 s) | removido pelo helper | bloqueada |
| `verdict_digest` ≠ sha256 do alvo | removido pelo helper | bloqueada |

Defesa em profundidade: o gate decide *se escreve* o pedido; o helper root
decide *se executa* o switch. Nenhum dos dois confia no outro.

## Allowlist / denylist de `ai-managed.nix`

Aceitos: `environment.systemPackages`, `hardware.firmware`,
`boot.kernelModules`, `services.nosd.*`, `jarbas.cortexRing.models`.

Recusados (`DENY_ATTR_PREFIXES` em `nix_ring_gate.py`): `boot.loader`,
`boot.initrd`, `fileSystems`, `services.openssh`, `networking.firewall`,
`systemd.`, `users.`, `security.`, `nix.`, `swapDevices`.

Camadas: (1) denylist textual, (2) extração de caminhos de atributo,
(3) `nix-instantiate --parse -` quando o binário existe, (4) o próprio helper
recusa staging fora de `$NOSD_DATA_DIR` e repete o parse.

## API do controlador

```python
from jarbas_system0.nix_ring_gate import NixRingGate

gate = NixRingGate(data_dir="/var/lib/nosd", aether_url="http://127.0.0.1:8100")
stage = gate.propose_and_stage(open("candidato.nix").read())   # Fase 1
if stage.ok:
    r = gate.confirm_switch(stage.staging_path, hitl_token=os.environ["AETHER_HITL_TOKEN"])
    # r.ok só é True com 200 + Act + effect_allowed
```

Variáveis de ambiente lidas: `NOSD_DATA_DIR`, `NOSD_AI_MANAGED_PATH`,
`AETHER_URL`, `NOSD_NIX_RING`, `NOSD_NIX_TWO_PHASE`, `NOSD_NIX_REQUIRE_HITL`.

## Habilitar

```nix
# /etc/nixos/configuration.nix
imports = [ ./cortex-nix-ring.nix ];          # copie nix/modules/cortex-nix-ring.nix
services.jarbasCortexRing = {
  enable = true;
  # armRing/autoSwitch/buildVmFirst/twoPhase ficam nos defaults fail-closed
};
```

Para armar de verdade é preciso `armRing = true` (exporta `NOSD_NIX_RING=1`
para os helpers) **e** um AETHER vivo com `AETHER_HITL_TOKEN` — sem os dois, o
helper ignora o pedido e o gate não escreve `nix-confirm.request`.

## Testes

```bash
python -m unittest discover -s python/jarbas_system0/tests -v
```

10 casos em `tests/test_nix_ring_gate.py`: allowlist (`boot.loader`,
`openssh`), fluxo completo 200/`Act` (com asserção do header e do payload),
bloqueio sob 403/`Abstain`/`Propose`/offline/token ausente, TTL 600 s e
emissão de rollback. O `opener` HTTP é injetado — nenhum teste depende de um
AETHER real nem de `nix` instalado (`parse_cmd=None`).

## Limites honestos

- `nixos-rebuild build-vm/test/switch` **não** foram executados: só o parse
  (`nix-instantiate --parse` via WSL NixOS) foi provado neste host Windows.
- O eval completo do módulo (`nixos-rebuild dry-build`) não rodou; a checagem
  foi sintática.
- O contrato com o AETHER foi provado por injeção do `opener`, não contra um
  servidor vivo nesta rodada (o gate real foi validado antes, em `f1cc5cf`).
- `armRing`/`autoSwitch` continuam desligados por default: nada aqui "liga
  sozinho" numa instalação existente.
