# NX.1 two-phase — anel declarativo com gate AETHER

Implementado em 2026-11-29 (commit `2378bc6`) a partir da planta do
`NiX-AIOS` (`2f18f2a`, read-only) e do gate `AETHER` (`f1cc5cf` → `48eb123`,
`POST /v1/aether/verdict`).

## Autoridade única (consolidação de 2026-11-29)

O repo chegou a ter dois anéis: o legado `module/cortex-nix-ring.nix` +
`scripts/nx-ring.py` (single-phase: `validate → build-vm → token HITL →
instalação atômica → switch → guard de 30 s`) e o two-phase em `nix/modules/`
+ `nix_ring_gate.py`. Dois donos de `/etc/nixos/ai-managed.nix` e dois
escritores de request file era um bypass em potencial, então o legado foi
**removido como lógica** — sem duplicação:

| Papel | Arquivo |
|---|---|
| consumidor privilegiado (único) | `nix/modules/cortex-nix-ring.nix` |
| produtor único dos request files | `python/jarbas_system0/nix_ring_gate.py` |
| superfície gerenciada | `nix/modules/ai-managed.nix` (seed) |
| re-export (compatibilidade de import) | `module/cortex-nix-ring.nix` — só localiza o módulo canônico e faz `imports = [ … ]`; não define opções, units nem assertions |
| shim de CLI deprecado | `scripts/nx-ring.py` — ~35 linhas: `sys.path` + aviso em `stderr` + `nix_ring_gate.cli()` |

O re-export procura `nix/modules/cortex-nix-ring.nix` em dois layouts:

- `../nix/modules/cortex-nix-ring.nix` — checkout (`module/` ao lado de `nix/`);
- `./nix/modules/cortex-nix-ring.nix` — deploy achatado em `/etc/nixos/`, para
  onde `scripts/f2-wire-organismo.sh` e `scripts/f3-rebuild.sh` copiam
  `nix/modules/*.nix` para `/etc/nixos/nix/modules/`.

Se nenhum existir, o módulo falha no eval com mensagem explícita em vez de
avaliar um anel pela metade.

### O que mudou no comportamento

- **Opção renomeada:** `services.jarbas-cortex-ring.*` → `services.jarbasCortexRing.*`.
  `module/configuration.nix` já usa `services.jarbasCortexRing.enable = true`
  (inerte: `armRing = false`).
- **Guard de 30 s sai:** o `nosd-post-switch-guard` (service+timer) e o pacote
  `jarvis-nx-ring` não existem mais. O rollback passou a ser explícito:
  `nix-rollback.request` (emitido pelo gate ou por `request_rollback()`), e a
  barreira antes do switch é o veredito AETHER — não uma janela de score.
- **Seed sem sobrescrita:** os deploys só copiam `nix/modules/ai-managed.nix`
  para `/etc/nixos/ai-managed.nix` **se o arquivo ainda não existir**; antes o
  `cp module/*.nix /etc/nixos/` reescrevia a superfície aprovada a cada deploy.
- **Import condicional preservado:** o módulo canônico importa
  `/etc/nixos/ai-managed.nix` apenas quando ele existe (path fixo, porque
  `imports` é avaliado antes das opções).

## Máquina de estados

```
propose_and_stage(text)
  ├─ valida (JSON estruturado → template fixo, ou Nix livre por allowlist
  │           efetiva: `_ = allowed` é erro; caminhos extraídos em tempo
  │           linear, comentários e continuações multilinha normalizados)
  ├─ grava  $NOSD_DATA_DIR/staging-ai-managed.nix   (bytes = alvo do sha256)
  └─ se NOSD_NIX_RING=1 → grava nix-apply.request
        │
        ▼  systemd.path nosd-nix-apply
  helper root: realpath -e + contenção em $DATA + recusa de symlink →
               install root:nosd 0640 em /etc/nixos/ai-managed.nix →
               build-vm → nixos-rebuild build   (Fase 1 SEM ativação)
        │        (nenhum activationScript roda antes do veredito/HITL)
        ▼
confirm_switch(staged_path, hitl_token, cert_digest=<S0Snapshot.cert_digest>)
  ├─ staging_digest = sha256(staging)     (vínculo do conteúdo, não evidência)
  ├─ cert_digest    = S0Snapshot.cert_digest lido do frame publicado pelo AETHER
  ├─ recusa local se não houver certificado ou se não for sha256 hex (64)
  ├─ POST /v1/aether/verdict + x-aether-hitl
  │     {cert_digest, artifact_digest}; a borda confere o frescor do
  │     certificado (janela de 16 quadros) e assina o par (cert, artefato)
  └─ só se HTTP 200 + verdict=="Act" + effect_allowed==true
     + eco do cert_digest + posture medida (não nula)
     + receipt_mac conferido por HMAC (quando AETHER_HITL_TOKEN existe)
     → nix-confirm.request (com verdict_tick, receipt_mac e receipt_canonical)
        │
        ▼  systemd.path nosd-nix-apply (de novo)
  helper root: confere ts (TTL 600 s) + verdict_digest == sha256(target)
               + receipt_mac do confirm (quando exigido): HMAC com o segredo
                 de LoadCredential e artifact_digest do canônico == sha256(target)
               → nixos-rebuild switch
```

## Formato dos request files

Todos em `$NOSD_DATA_DIR` (default `/var/lib/nosd`), LF, escrita atômica
(`mkstemp` no mesmo diretório + `fsync` + `os.replace`, via
`contracts.atomic_write_text`).

`nix-apply.request`

```
staging=/var/lib/nosd/staging-ai-managed.nix
target=/etc/nixos/ai-managed.nix
ts=1795992540
```

`nix-confirm.request` (TTL 600 s)

```
ts=1795992540
cert_digest=aa1559db…              # S0Snapshot.cert_digest (evidência assinada)
staging_digest=32c2b56f…           # sha256 do staging aprovado
verdict_digest=32c2b56f…           # contrato do helper (== sha256 do alvo)
verdict=Act
effect_allowed=true
authority=255
verdict_tick=78                    # quadro do S0 coberto pelo recibo (auditoria)
receipt_mac=7f3c…                   # HMAC-SHA256 do Act emitido pela borda
receipt_canonical=aether.receipt/1|78|Normal|aa15…|32c2…|Act|true
```

`verdict_tick`/`receipt_mac`/`receipt_canonical` **não** são enfeite: com o
anel armado e `twoPhase` o helper recusa o pedido sem eles
(`receipt_mac_required()` default `true`). Ele recomputa o HMAC do canônico e
confere o `artifact_digest` do canônico contra `sha256(target)`. O segredo vem
de `LoadCredential` (`receiptSecretFile`), nunca do ambiente do gate. O card em
`pending-hitl.json` guarda os mesmos campos. Segredo do lado do gate:
`AETHER_RECEIPT_SECRET` → `AETHER_HITL_TOKEN` → (quando
`NOSD_NIX_REQUIRE_RECEIPT_MAC=1` ou `require_receipt_mac` do gate) o próprio
token HITL do pedido.

`nix-rollback.request`

```
ts=1795992540
reason=denied: http=200 verdict=Propose effect_allowed=False
cert_digest=aa1559db…              # certificado do S0 (vazio se não havia)
staging_digest=32c2b56f…           # sha256 do staging recusado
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
| `cert_digest` do S0 ausente/zerado | **não** (falha antes da rede) | bloqueada |
| `cert_digest` não é sha256 hex de 64 | **não** (falha antes da rede) | bloqueada |
| resposta sem eco do `cert_digest` | **não** | bloqueada |
| resposta com `posture: null` | **não** | bloqueada |
| `200` + `Abstain` + `stale_or_unknown_cert` (digest forjado/obsoleto) | **não** | bloqueada |
| `receipt_mac` ausente/adulterado com segredo configurado | **não** (`invalid_or_missing_receipt_mac`) | bloqueada |

Defesa em profundidade: o gate decide *se escreve* o pedido; o helper root
decide *se executa* o switch. Nenhum dos dois confia no outro.

### O que o AETHER verifica de fato (contrato de `48eb123`)

Lido em `src/api/mod.rs` — `CERT_WINDOW` (linha 373), `s0_json_fields`
(1194, `cert_digest` em 1202/1222), `observe_cert`/`cert_is_fresh`/`receipt_mac`
(2358–2415) e `verdict_route` (2520) — e em `src/core/verdict.rs` (`verdict_derive`).

| Campo | O que o AETHER faz |
|---|---|
| `x-aether-hitl` | **verifica** segredo server-side quando `authority >= 255`; sem ele, `403` + `Propose/needs_hitl` |
| `cert_digest` | **formato + frescor** (`48eb123`): 64 hex (`400` se malformado) e, depois, confrontado com o S0 vivo — quadro corrente **ou** algum dos 16 últimos que a borda observou (`cert_is_fresh`); forjado/obsoleto ⇒ `200 / Abstain / stale_or_unknown_cert` |
| `artifact_digest` | opcional, 64 hex (`400` se malformado); ecoado e coberto pelo recibo (não influencia o veredito) |
| `has_certificate` | único uso em `verdict_derive`: sem ele o veredito é `Abstain/no_evidence` (`verdict.rs:219`) |
| `posture` | derivada do S0 **do servidor**, nunca do cliente; S0 ausente ⇒ `Abstain` + `posture: null` |
| `receipt_mac` | HMAC-SHA256 (hex) sobre `aether.receipt/1\|<tick>\|<posture>\|<cert_digest>\|<artifact_digest\|none>\|<verdict>\|<effect_allowed>`, só em `Act ∧ effect_allowed` e com segredo configurado; caso contrário `null` |
| eco na resposta | devolve `cert_digest`, `artifact_digest`, `tick` e `posture` do S0 corrente |
| `effect_allowed` | invariante `verdict == Act && effect_allowed(authority, effect, posture)` |
| `GET /v1/aether/posture` | expõe `s0.cert_digest` (`s0_json_fields`, 1222): é como o cliente pede à borda o digest que **ela** aceita, sem corrida de quadro |

O vínculo agora é dos dois lados:

1. o `cert_digest` enviado é o do `S0Snapshot` (offset 40, 32 B) — o dado que o
   próprio AETHER publica em `aether_s0.bin` (governor: `sha256(frame32)`);
2. a borda só aceita o quadro corrente ou um dos 16 últimos que ela observou
   (`VecDeque<(tick, digest)>` alimentado a cada leitura de postura); qualquer
   outro digest (mesmo 64 hex válido) ⇒ `Abstain/stale_or_unknown_cert`;
3. o gate exige que a resposta **ecoe** exatamente esse digest e um `posture`
   não nulo (o AETHER mediu) — sem S0 ele responde `Abstain/posture=null`;
4. sem certificado ou com valor malformado o gate recusa **antes da rede**;
5. com segredo disponível (`AETHER_RECEIPT_SECRET` → `AETHER_HITL_TOKEN` → o
   token do próprio pedido, este só quando `NOSD_NIX_REQUIRE_RECEIPT_MAC=1` ou
   `require_receipt_mac` no gate) o cliente recomputa o `receipt_mac` sobre os
   campos ecoados e recusa (`invalid_or_missing_receipt_mac`) se faltar ou não
   bater — recibo válido prova que **aquela** borda emitiu aquele `Act` para
   aquele certificado, aquele artefato e aquele tick;
6. o conteúdo continua amarrado no `verdict_digest` que o helper root confere
   contra `sha256(/etc/nixos/ai-managed.nix)`.

Medido no smoke (2026-11-30): o `cert_digest` **roda a cada frame**
(`aether-governor`: `sha256(frame32)`), então ele identifica o *quadro* contra o
qual o veredito foi emitido, não uma identidade longa do host — a janela de 16
quadros é curta (segundos, não minutos). Comparar o certificado da proposta com
o do confirm não é invariante: cada um registra o seu momento.

### O que continua não sendo criptográfico

- **O S0 não é assinado.** O frame de 80 B só tem `crc32` de `[0..76]`
  (`src/core/s0_snapshot.rs`): integridade contra corrupção, não autenticação.
  A borda não prova ao cliente que os bytes do S0 vieram do governor correto.
- **A janela é de observação, não de história.** Ela cobre o que a borda viu;
  um cliente que lê `aether_s0.bin` direto do disco depende do round-trip curto
  — ou pede `s0.cert_digest` ao próprio AETHER.
- **O recibo é segredo compartilhado** (`AETHER_HITL_TOKEN`, AETHER §10.5), não
  assinatura pública: quem tem o segredo pode recomputar/forjar um `receipt_mac`.
  Ele prova *emissão* (`aquela` borda, `aquele` certificado, artefato e tick) e
  detecta borda errada/versão antiga — não substitui uma PKI.
- **O canônico não cobre `authority`/`effect`**: dois pedidos no mesmo tick e
  para o mesmo artefato, um com `200` e outro com `255`, produzem o mesmo
  `receipt_mac`. A autoridade continua barrada por `x-aether-hitl` e pela
  escada de veredito; o vínculo do conteúdo continua no `verdict_digest`.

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
imports = [ ./cortex-nix-ring.nix ];   # re-export; no checkout é ../nix/modules/
services.jarbasCortexRing.enable = true;   # já é o estado deste repo
# armRing/buildVmFirst/twoPhase/receiptSecretFile ficam nos defaults fail-closed
# (autoSwitch/requireHitlConfirm foram removidas em 2026-11-30: sem consumidor)
```

Para armar de verdade é preciso `armRing = true` (exporta `NOSD_NIX_RING=1`
para os helpers) **e** um AETHER vivo com `AETHER_HITL_TOKEN` — sem os dois, o
helper ignora o pedido e o gate não escreve `nix-confirm.request`.

### Perfil de bancada (`jarvis-lab`) e ensaio do helper root

O `flake.nix` deriva `nixosConfigurations.jarvis-lab` do mesmo conjunto de
módulos da ISO, com o anel armado — a distribuição (`jarvis-live`) segue
fail-closed:

```nix
services.jarbasCortexRing = {
  enable = true;
  armRing = true;
  receiptSecretFile = "/run/secrets/aether-hitl-secret";  # root:root 0400
};
```

O script do helper é um artefato construível (`system.build.nosd-nix-apply`),
então ele pode ser exercitado sem systemd e sem root:

```bash
nix build --print-out-paths \
  '.#nixosConfigurations.jarvis-lab.config.system.build.nosd-nix-apply'
scripts/nx1-helper-test.sh            # extrai via nix build e roda os cenários
scripts/nx1-helper-test.sh --helper /nix/store/…-nosd-nix-apply
```

Dois stubs apenas: `nixos-rebuild` (registra `build-vm`/`build`/`switch` e o
exit code) e `install` (o real exige root + grupo `nosd`; o stub registra o
argv e copia). O mesmo ensaio roda no `nix flake check` como
`checks.x86_64-linux.nix-ring-helper`.

## Testes

```bash
python -m unittest discover -s python/jarbas_system0/tests -v
```

`python -m unittest discover -s python/jarbas_system0/tests` roda a suíte
inteira (110 casos no momento desta nota). O gate cobre allowlist
(`boot.loader`, `openssh`), `_ = allowed` rejeitado, ReDoS (orçamento < 0,5 s
para 64 KiB de `a.b.c…`), JSON render/rejeições, fluxo completo 200/`Act`
(com asserção do header e do payload), bloqueio sob
403/`Abstain`/`Propose`/offline/token ausente, `Act` sem `effect_allowed`
booleano, TTL 600 s, recibo HMAC exigido com o anel armado e emissão de
rollback. `tests/test_nx_ring_shim.py` cobre o wrapper `scripts/nx-ring.py`
(aviso de depreciação, `validate`/`apply` desarmado e armado, `confirm` sem
HITL, `rollback`/`status`). O `opener` HTTP é injetado — nenhum teste depende
de um AETHER real nem de `nix` instalado (`parse_cmd=None`).
`tests/test_hud_feed.py` cobre o feed do painel (mutação bloqueada sem S0,
`IdentityAlert`/quarentena, cards com diff e ausência de escrita em disco).

O helper root é coberto em duas camadas: `scripts/nx1-helper-test.sh` (bancada,
46 asserções em 18 cenários, exit 0) e `checks.x86_64-linux.nix-ring-helper`
(o mesmo ensaio no sandbox do `nix build`).

## Verificação de eval (fecha o gap do `--parse`)

`--parse` só checa sintaxe; não vê `services.jarbas-cortex-ring` inexistente nem
atributo indefinido. O eval que prova o contrato (executado na WSL, ~3 s):

```bash
# caminho direto evita o `builtins.getFlake` recopiar a árvore para a store
cat > /tmp/nx1_eval.nix <<'EOF'
let
  nixpkgs = import <nixpkgs> { };
  lib = nixpkgs.lib;
  evalConfig = import <nixpkgs/nixos/lib/eval-config.nix>;
  repo = /mnt/c/Users/msrov/Documents/JARBAS;
  sys = evalConfig {
    system = "x86_64-linux";
    modules = [
      (repo + "/module/cortex-nix-ring.nix")          # re-export (layout checkout)
      { services.jarbasCortexRing.enable = true; }
    ];
  };
  c = sys.config;
in { inherit (c.services.jarbasCortexRing) enable armRing twoPhase;
     pathUnits = builtins.attrNames c.systemd.paths;
     exec = c.systemd.services.nosd-nix-apply.serviceConfig.ExecStart;
     nosdUnit = c.systemd.services ? nosd;
     env = c.systemd.services.nosd-nix-apply.environment; }
EOF
nix eval --impure --json --file /tmp/nx1_eval.nix
```

Resultado em 2026-11-29 (nixpkgs `26.05pre-git` da WSL):

| Checagem | Resultado |
|---|---|
| `services.jarbasCortexRing.enable` | `true` |
| `armRing` / `twoPhase` | `false` / `true` (defaults fail-closed) |
| units de path | `nosd-nix-apply`, `nosd-nix-rollback` |
| `nosd-nix-apply` | `Type=oneshot`, `ExecStart` = derivação `nosd-nix-apply`, `PATH` com `nixos-rebuild-ng` |
| `armRing = true` | injeta `NOSD_NIX_RING=1` (+ `NOSD_NIX_TWO_PHASE=1`) |
| `services.nosd` ausente | `systemd.services ? nosd` = `false` — **nenhuma** unit vazia |
| `/etc/nixos/ai-managed.nix` ausente | não importado (comportamento esperado no eval offline) |

O eval pegou um bug real: o `lib.mkIf (config.services ? nosd)` aplicado ao
atributo interno (`systemd.services.nosd.serviceConfig.Environment`) **criava**
`systemd.services.nosd` sem `ExecStart`. Trocado por `systemd.services =
lib.mkMerge [ { …units… } (lib.mkIf (config.services ? nosd) { …env… }) ]`.

## Limites honestos

- O `nixos-rebuild` do host **não** foi rodado depois da consolidação. O eval foi
  feito com `lib` do nixpkgs do canal da WSL (`26.05pre-git`), não com o pin do
  `flake.lock` — suficiente para o contrato do módulo, não para prometer o build
  do host. Rodar `nixos-rebuild build-vm` antes de armar o anel.

- `nixos-rebuild build-vm/build/switch` reais **não** foram executados. O
  **caminho** do helper (as três chamadas, o recibo, o TTL e o alvo) foi
  exercitado com `nixos-rebuild` stub — bancada
  `scripts/nx1-helper-test.sh` e `checks.nix-ring-helper` — mas o binário do
  NixOS continua sem rodar neste host Windows.
- O eval completo do módulo (`nixos-rebuild dry-build`) não rodou; a checagem
  foi sintática.
- O contrato com o AETHER foi provado por injeção do `opener`, não contra um
  servidor vivo nesta rodada (o gate real foi validado antes, em `f1cc5cf`; o
  caminho do recibo foi provado ao vivo em 2026-11-30, contra `48eb123`).
- `armRing` continua desligado por default: nada aqui "liga
  sozinho" numa instalação existente.
