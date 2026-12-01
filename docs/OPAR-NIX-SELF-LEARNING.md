# OPAR — Auto-aprendizado do JARBAS sobre a base NixOS

> Engrenagens 1–3 do plano OPAR (2026-12-01): a verdade do hospedeiro vive no
> `nsgdb`, a síntese Nix se auto-corrige contra o oráculo determinístico do
> Nix e o loop nunca toca o hospedeiro sem recibo Ed25519 do HITL.
> **Verificado:** 174/174 gates da suíte `jarbas_system0` (inclui os novos
> `test_nix_memory` / `test_nix_knowledge_indexer` / `test_device_recipes` /
> `test_nix_self_repair_loop`).

O princípio estrutural: NixOS **é** o oráculo matemático (`nix-instantiate`,
`eval-config.nix`, `nixos-rebuild build-vm`) — a IA aprende por ensaio
empírico fechado sem jamais quebrar o hospedeiro. O gate NX.1
(`nix_ring_gate.py`) continua sendo a **autoridade única** do anel; este
documento descreve as três peças que se acoplam a ele.

---

## Peça 1 — `nix_knowledge_indexer.py` (options.json → nsgdb)

Catálogo **exato** das opções do `nixpkgs` pinado no `flake.lock` + módulos
canônicos do repo, indexados no nsgdb (mesma base de memory/traces/scheduler
do organismo). Antídoto contra alucinação de opções (`services.*`,
`hardware.*`) de versões antigas.

```bash
# gerar o schema da geração atual (hospedeiro NixOS):
nix-build '<nixpkgs/nixos>' -A optionsJSON --no-out-link
# indexar (opcional: path do options.json; default /run/current-system/...):
python -m jarbas_system0.nix_knowledge_indexer index-options [path]
python -m jarbas_system0.nix_knowledge_indexer index-modules [nix/modules]
python -m jarbas_system0.nix_knowledge_indexer recall  "gpu nvidia kernelModules"
python -m jarbas_system0.nix_knowledge_indexer stats
```

* Key determinística `nix-option/<nome>` — re-indexar após `switch` faz
  supersede (nunca duplica).
* Entidades de recall: `nix-option`, `nix-module`, `nix-recipe`, `nix-patch`,
  `nix-antipattern` + `domain/<seg0>` (`hardware`, `services`, `boot`, ...).
* `recall_context()` é o RAG local chamado **antes** de qualquer síntese
  (Fase 2 do OPAR: consulta associativa antes de acionar a LLM).

## Memória (`nix_memory.py`) — separação epistêmica

* `AUTHORITY_DOCS = 96` — schema do nixpkgs, receita semeada, patch staged,
  anti-pattern observado (documentação lida / hipótese).
* `AUTHORITY_VERIFIED = 200` — somente configuração que passou por
  `build-vm` + `switch` com NOSD_SCORE saudável; promoção **explícita**
  (`mark_verified` / CLI `promote`), nunca automática.
* Backend: `NsgdbNixMemory` (organismo, via adapter MCP) ou `JsonlNixMemory`
  (dev/teste, `$JARBAS_NIX_MEMORY_DB` — mesmo contrato, journal append-only).

## Peça 2 — `NixSelfRepairLoop` (auto-correção fechada)

Orquestrador acoplado ao `NixRingGate.propose_and_stage()`:

1. Injeta no sintetizador (slot Coder do System-2): contexto do nsgdb +
   allowlist exata do `ai-managed.nix` + feedback do erro anterior.
2. Laço de até 3 tentativas: gera candidato → gate valida (allowlist
   efetiva + `nix-instantiate --parse`) → stderr realimenta o prompt.
   Avaliação semântica (`eval-config.nix`/`build-vm`) via `eval_cmd` com
   placeholder `{candidate}`.
3. Sucesso → staging (com `arm_ring=False`: **o loop nunca emite request
   file** — `switch` exige HITL `auth=255` Ed25519). Registro `nix-patch`
   (authority 96). Falha final → `nix-antipattern` vinculada ao sha256 do
   candidato, classificada (`error/syntax|allowlist|eval`).
4. Pós-switch: `promote --staging-digest` sobe o patch a 200;
   `record-rollback` registra a memória negativa do watchdog.

```bash
python -m jarbas_system0.nix_self_repair_loop run \
  --need "GPU NVIDIA conectada sem driver" \
  --synth-cmd "python /caminho/coder_slot.py" \
  --eval-cmd "nix-instantiate <nixpkgs/nixos> -A system -I nixos-config={candidate}"
python -m jarbas_system0.nix_self_repair_loop promote --staging-digest <sha256_16>
python -m jarbas_system0.nix_self_repair_loop record-rollback --reason "NOSD_SCORE caiu"
```

## Peça 3 — `device_recipes.py` (DeviceRecipe → Nix, sem LLM)

Mapeamento determinístico assinatura de hardware → proposta JSON no formato
que o gate aceita (template fixo). Casos frequentes resolvidos em
milissegundos, zero tokens do System-2:

* GPU por vendor em `/sys/class/drm` (`0x10de`→nvidia, `0x1002`→amd,
  `0x8086`→intel);
* USB-serial por `(idVendor,idProduct)` em `/sys/bus/usb/devices`
  (FTDI/CP210x/PL2303/CH341);
* Catálogo semeado no nsgdb como `nix-recipe` (recall associativo).

Escopo honesto: as receitas cobrem **pacote/módulo de kernel/firmware**
(allowlist do gate). Driver completo (ex.: `services.xserver` para NVIDIA)
continua no módulo principal do repo e no caminho HITL.

## Níveis de autonomia (CapGate)

| Operação | Gate |
| --- | --- |
| Observar/diagnosticar/indexar | Auto (somente leitura) |
| `build-vm`/eval na sandbox (`propose_and_stage` com `arm_ring=False`) | Auto |
| `nixos-rebuild switch` | HITL Ed25519 (`aether.receipt/2`, `auth=255`) |
| Tuning de kernel/boot | Escalate + HITL |

## Aprendizados duráveis (2026-12-01)

* **O extrator linear do gate é linha-a-linha**: uma atribuição Nix que termina
  no *mesmo* bloco do `=` (ex.: `services.x = true;` como único conteúdo) não é
  reconhecida como caminho de atributo quando o `;` final sobra à esquerda do
  corte — o formato canônico que passa na allowlist é o do template: módulo com
  braces + **uma atribuição por linha** (`environment.systemPackages = with
  pkgs; [ ... ]`). Sintetizadores devem seguir o estilo do `render_proposal`;
  o caminho JSON estruturado (`parse_proposal_json`) é o atalho seguro.
* **JSONL fallback = latest-by-key**: o journal é append-only e a leitura vence
  sempre pela última versão da key; instâncias de `JsonlNixMemory` carregam o
  índice uma vez (`_loaded`) — depois de um `promote`/`remember` externo, criar
  instância nova (ou re-ler o arquivo) para ver o estado atual.
* **Recall lexical exige overlap**: consultas sem token em comum com o texto
  indexado não retornam nada (por design, precision-first). O contexto de
  síntese deve citar os termos do domínio (`environment.systemPackages`,
  `kernelModules`, nome do device) — não prosa genérica.
* **nsgdb entities são tags, não caminhos**: filtros de recall são
  interseção de entidades (`nix-option` + `domain/services`); a ordem das
  entidades devolvidas preserva a provenance (não ordenar — os testes amarram
  o contrato).
* **Fakes de parse/eval por marcador**: para testar o loop sem binário Nix, o
  fake de `nix-instantiate` falha somente quando o candidato contém um
  marcador (`SYNTAX_BROKEN_MARKER`) — comentários Nix cruzam o gate intactos
  (o extrator os remove) e permitem acionar seletivamente o caminho de erro.
