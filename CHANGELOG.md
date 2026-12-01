# JARBAS — Registro de implementação (2026-11-23 → 2026-11-30)

Organismo completo: NixOS (corpo) + OpenJarvis (córtex) + neural-sgdb (hipocampo) + AETHER (cerebelo).

## OPAR: auto-aprendizado sobre a base NixOS (engrenagens 1–3) — 2026-12-01

O NixOS como oráculo matemático determinístico: a IA aprende por ensaio
empírico fechado sem nunca tocar o hospedeiro sem recibo Ed25519. Desenho e
contrato: `docs/OPAR-NIX-SELF-LEARNING.md`.

- **`nix_memory.py`**: contrato único de memória Nix no nsgdb (`NsgdbNixMemory`
  via adapter MCP) com fallback JSONL append-only (`JsonlNixMemory`) para
  dev/teste. Separação epistêmica: `authority 96` (docs/schema/hipótese) vs
  `200` (verificado por build-vm + switch — promoção só explícita).
- **`nix_knowledge_indexer.py`**: `options.json` da geração pinada → nsgdb
  (key determinística `nix-option/<nome>`, supersede nativo) + módulos
  canônicos de `nix/modules/` com attr paths declarados. `recall_context()` =
  RAG local chamado antes de qualquer síntese. CLI: `index-options`,
  `index-modules`, `recall`, `stats`.
- **`device_recipes.py`**: semente DeviceRecipe — assinatura de hardware
  (`/sys/class/drm`, `/sys/bus/usb/devices`) → proposta JSON no formato do
  gate (pacote/kernelModules/firmware), zero tokens do System-2. Catálogo
  semeado como `nix-recipe` (7 receitas + 2 módulos no fallback local).
- **`nix_self_repair_loop.py`**: laço de síntese com auto-correção contra o
  gate (`propose_and_stage` com `arm_ring=False` — nunca emite request file);
  erro do avaliador realimenta o prompt (até 3 tentativas, `eval_cmd`
  opcional para `eval-config.nix`/`build-vm`); patch aprovado → `nix-patch`
  (96), falha final → `nix-antipattern` vinculada ao sha256 do candidato;
  pós-switch: `promote` (→ 200) e `record-rollback`.
- **Verificado:** 174/174 gates da suíte `jarbas_system0` (inclui 4 suítes
  novas: memória, indexador, receitas, loop) + `py_compile` nos módulos.

## Simbiose auditada: HITL Ed25519 + frame AEAF v2 — 2026-12-01

Fechamento das ondas 1–3 com quebra de protocolo controlada, smoke vivo e
validação Nix no WSL. Relatório: `docs/AUDITORIA-SIMBIOSE-2026-11-30.md`;
lições duráveis: `docs/LEARNINGS-AUDITORIA-2026-12-01.md`.

- **`aether.receipt/2`**: `authority=255`, `ts` e `nonce` entram no canônico
  assinado com Ed25519; o helper root carrega só a chave pública. `receipt_mac`
  v1 permanece como compatibilidade.
- **Frame `AEAF` v2 (112 B)**: leitor prefere S0+estado num único frame atômico;
  frame corrompido não faz fallback para v1; `mtime` antigo = `stale`.
- **Anel Nix**: lock/ledgers root-only, nonce one-time, allowlist revalidada no
  helper, `twoPhase` obrigatório quando armado, borda em `release-unwind`.
- **Verificado:** 118 testes Python, 295 Rust (AETHER), 2 Rust (nsgdb),
  `nix-instantiate --parse` nos 3 módulos, smoke ponta a ponta com veredito vivo.

## Auditoria tríade (ondas 1–3) — 2026-11-30

Auditoria completa de 3 personas (sistemas + ofensiva + minimalismo) com 7 áreas,
bug hunt adversarial e plano de remediação em 3 ondas. **Estado: Onda 1 (12/12) ✅,
Onda 2 (11/11) ✅, Onda 3 (6/7) ✅.**

### Onda 1 — Segurança/Bloqueadores (12/12)

- **P1-01/12**: auto-aprovação de ferramentas destrutivas em `cli/ask.py:338`
  removida → HITL (`click.confirm`, default=False). O `server` já tinha sido
  corrigido; o CLI estava como vetor de prompt-injection→RCE.
- **P1-02**: `shell_exec` `shell=True`→`shell=False` (`shlex.split` argv);
  `env_passthrough` com allowlist (rejeita segredos/loaders); `working_dir`
  `resolve(strict=True)` elimina TOCTOU; decode `utf-8`/`errors="replace"`.
- **P1-03**: SSRF já hardenado em Rust (`redirect(Policy::none())`, revalida
  cada `Location`, `SocketAddr` fixado, IP-literal validado).
- **P1-04**: `cargo audit` **10 vulnerabilidades → 0** (`quinn-proto 0.11.19`,
  `quinn-udp 0.5.16`, `url 2.5.9`, `anyhow 1.0.105`). `pyo3 0.29.3` OK;
  `hickory-resolver` não está na árvore.
- **P1-05**: `fastapi 0.136.3,<0.137` (teto do vllm) + `starlette>=1.0.1`
  pinado. Upgrade para 0.163.2 bloqueado por `vllm#69489` (aberto).
- **P1-06**: `litellm==1.109.1` é o patched de GHSA-2rwg-2wh4-7c4f.
- **P1-07**: `idna 3.20`, `certifi 2026.10.23`, `anyio 4.16` — patched.
- **P1-08**: CI do clone já usa `uv sync --frozen` + `uv lock --check`.
- **P1-09**: `@app.on_event`/`@router.on_event` → `lifespan` (`app.state._shutdown_hooks`).
- **P1-10**: `daemon/gateway.py` implementado (loop de vida, sinais, `wire_channel`).
- **P1-11**: `StartLimitIntervalSec`/`StartLimitBurst` + backoff nas units.

### Onda 2 — Arquitetura/Concorrência/Hot-Paths (11/11)

- **P2-05**: god-module `agent_manager_routes.py` (~2700 ln) dividido em
  6 módulos coesos (`managed_agents_admin`, `managed_agent_runtime`,
  `managed_channels`, `managed_tools`, `managed_schemas`,
  `agent_manager_security`); gate `_authorize_admin` vira decorador.
- **P2-06**: `unwrap/expect` de produção Rust **40 → 0** (clippy `--lib`).
  Todos com `#[allow]` + comentário de invariante ou correção real
  (`unwrap_or_default`, `expect` com prova, `Lazy` no lugar de recompilação).
- **P2-10**: SQLite scrub C concluído — os 6 arquivos de estado interno
  restantes (`agents/manager`, `connectors/store`,
  `connectors/embedding_store`, `connectors/sync_engine`,
  `learning/optimize/store`, `learning/spec_search/session_store`)
  migrados para JSONL-journal. `grep sqlite3` nesses = 0.
- **P2-11**: `total_cmp()` + `finite_or()` (~30 pontos PyO3) no Rust.

### Onda 3 — Simplificação/Testes/Build (6/7)

- **P3-04**: CI já tem `supply-chain-audit` (cargo-audit + pip-audit
  report-only) e `security-sast.yml`.
- **P3-05**: 4 testes de paridade nativa migrados de `pytest.skip`
  (invisível) para `pytest.xfail` (explícito). 101 passed, 81 xfailed.
- **P3-06**: cobertura por pacote no CI: security ≥85%, auth ≥70%,
  config ≥80%, global ≥60%.
- **P3-02**: `reqwest-ssrf-guard` decidido NÃO adotar (reqwest 0.12
  blocking vs crate 0.13 async); os 4 requisitos já presentes na impl atual.

### Verificação

- Python: **2574 passed / 11 skipped** (suite server+agents+connectors+learning)
- Rust: **485 passed / 0 failed** (cargo test --workspace --lib, 17 crates)
- Rust clippy: **0 warnings** (unwrap/expect em produção --lib)
- `cargo check --workspace --all-targets`: OK

## Sequência de boot do live USB e do disco instalado (2026-11-30)

Primeiro uso deixa de ser implícito no `f7-profile.sh` e passa a ter uma
máquina de estados explícita, com estado no próprio USB:

- **`python/jarbas_boot/` (novo, stdlib-only).** `state.py` define
  `DEGRADED_NO_PERSIST | FIRST_BOOT | RESUME_SAME_HW | RESUME_DIFFERENT_HW`,
  grava `state.json` de forma transacional (tmp + fsync + rename) e mantém os
  markers (`provisioned.ok`, `openjarvis.configured`, `hw-signature.json`,
  `last_boot_ok`). `hw.py` coleta CPU/RAM/DMI/GPU e reduz a uma assinatura
  SHA-256 estável (sem kernel, MAC, IP, hostname ou relógio). `firstboot.py`
  é a CLI: restaura/persiste NetworkManager, semeia `config.toml`/`SOUL.md`
  só quando ausentes, avalia o gate do OpenJarvis e escreve o estado.
- **`module/firstboot.nix` (novo módulo NixOS, exportado como
  `nixosModules.jarbas-firstboot`).** Monta a partição `JARBAS_PERSIST` por
  label em `/persist` (`nofail`, 10 s de timeout), cria o layout
  `/persist/jarbas/*`, roda `jarbas-firstboot.service` antes do f7/backend e
  faz bind-mount de `OPENJARVIS_HOME` para `<persist>/jarbas/var-lib` — é o
  que faz `config.toml`, `SOUL.md` e `model` sobreviverem ao reboot. Inclui
  `jarbas-wifi` (status/scan/connect sem eco de senha) e o serviço que salva
  as conexões do NetworkManager com `0600`.
- **`module/f7-profile.sh` deixa de conflitar.** O marker e o perfil passam a
  viver no persist (`markers/f7-profile.done`, `nixos/profile`); em
  `RESUME_SAME_HW` o script reaplica o perfil gravado e sai sem detectar GPU
  nem refazer o gate tok/s. Em HW diferente o `firstboot` invalida esses
  markers e o perfil é recalculado — sem apagar dados do usuário.
- **`module/live-usb.nix`.** As regras `tmpfiles C` de `config.toml`/`SOUL.md`
  saíram: com `/var/lib/jarbas` vindo do USB, copiar a cada boot sobrescrevia
  a configuração guardada. A semeadura agora é do `firstboot` e só ocorre
  quando o arquivo não existe.
- **Verificação.** `checks.boot-tests` roda a suíte nova no `nix flake check`
  (15 testes: ramos de decisão, assinatura de HW, gate do OpenJarvis,
  persistência de Wi-Fi, CLI e modo degradado). `nix eval` de
  `jarvis-live.config.services.jarbasFirstboot` e do `ExecStart` da unit
  confirmam a fiação; ISO real, boot em VM e o `nixos-rebuild` do live
  continuam pendentes de bancada.

## Bancada do anel e feed do HUD (2026-11-30)

Fechamento dos três pontos que o smoke vivo não alcançava:

- **Perfil `jarvis-lab` no `flake.nix`.** `liveSystem.extendModules` habilita
  `services.jarbasCortexRing` com `armRing = true` e
  `receiptSecretFile = /run/secrets/aether-hitl-secret`; a ISO de
  distribuição (`jarvis-live`) continua fail-closed. Antes o serviço
  `nosd-nix-apply` nem existia na config, então não havia o que extrair.
- **Helper root exposto e exercitado (`system.build.nosd-nix-apply`).**
  `nix eval` só devolvia o caminho do `ExecStart` sem instanciar a derivação;
  o script passou a ser um artefato construível e `scripts/nx1-helper-test.sh`
  roda o **script real** contra 46 asserções (18 cenários): ring desarmado,
  staging sem campo/inexistente/symlink/fora de `$DATA/sem parse`, Fase 1
  (`build-vm` + `build`, nunca `switch`), TTL expirado, `verdict_digest`
  divergente, `verdict != Act`, recibo ausente/de outro segredo/cobrindo outro
  conteúdo e o caminho válido com `switch`. `nixos-rebuild` é stub que registra
  a chamada e `install` é substituído por um stub que registra o argv (o real
  exige root e o grupo `nosd`); todo o resto roda byte a byte.
- **`checks.nix-ring-helper`.** A bancada roda no sandbox do `nix flake check`
  (duas armadilhas resolvidas: `HOME=/homeless-shelter` fazia o
  `nix-instantiate` tentar criar `/nix/var/nix/profiles`, e não existe
  `/usr/bin/env` para o shebang dos stubs).
- **Feed do HUD (`python/jarbas_system0/hud_feed.py`, comando `hud`).**
  Snapshot `jarbas.hud/1` somente-leitura: postura, `mutations.allowed`
  (deny-default por `allows_effects`, com `reason` estável + `detail`), cards
  com `diff_preview` do staging e a fila diferida. Nenhuma escrita em disco no
  caminho de leitura; o painel Slint do `openjarvis` (read-only) ainda não
  consome o snapshot.

## Correções da auditoria — V-01..V-10, A2.1–A2.7, S-01..S-09 (2026-11-30)

Implementação do plano aprovado. Mudanças semânticas (não é refactor cosmético):

- **Fase 1 não ativa mais configuração não aprovada (V-01).** O helper trocou
  `nixos-rebuild test` por `nixos-rebuild build`; nenhum
  `system.activationScripts` roda antes do veredito/HITL. `switch` continua
  sendo a única ativação, na Fase 2.
- **Allowlist efetiva + validador linear (V-02/V-06/A2.2d).** `_ = allowed`
  virou erro (`attribute not allowlisted`); a extração de caminhos é linear
  (sem regex com backtracking — orçamento de 64 KiB em < 0,5 s no teste),
  ignora comentários e une continuações multilinha. Proposta JSON
  (`packages`, `kernelModules`, `firmware`, `nosd.enable`) é renderizada por
  template fixo; tipos estritos (`"false"` não é booleano).
- **Recibo conferido no root (V-03/V-09).** Com `armRing && twoPhase` o helper
  exige `receipt_mac` + `receipt_canonical`, recomputa o HMAC-SHA256 e amarra
  o `artifact_digest` do canônico ao `sha256(target)`. Segredo por
  `LoadCredential` (`receiptSecretFile`); sem segredo, Fase 2 recusa.
  `receipt_mac_required()` passou a valer por default com o anel armado.
- **TOCTOU do approve fechado (V-04).** `approve_hitl_card` recalcula digest e
  `(dev,ino,size)` do staging antes da rede; divergência vira
  `digest_mismatch`, card `denied`, nenhum `nix-confirm.request`.
- **`older_tick` ⇒ quarentena (V-05/A2.2a).** `admit("older_tick")` devolve
  `quarantine`; `allows_effects` passou a ser consequência da admissão (mais
  identidade/postura). Após 3 leituras com certificado novo o epoch é
  re-ancorado (`epoch_reset`), nunca "allow cego".
- **Gate fail-closed e política antes da rede (V-10/A2.3d/e).** Em `enforce`,
  tier reversível sem cliente de veredito é negado
  (`verdict_client_missing`); `Act` sem `effect_allowed is True` é
  `verdict_untrusted`; negação local não paga HTTP; `MODE_OFF` retorna antes de
  ler frames; `AetherVerdictClient` delega a `fetch_aether_verdict`.
- **Higiene do helper (V-07/A2.6a).** `realpath -e` + contenção em `$DATA` +
  recusa de symlink; `install -o root -g nosd -m 0640` (sem `|| true`); log só
  no journal; `flock -w 900` em vez de sair 0 com request pendente;
  `/var/lib/nosd` 0770 root:nosd em `tmpfiles`, grupo `nosd` criado, e o path
  unit agora observa `nix-confirm.request` (antes a Fase 2 só acordava por
  `systemctl start` manual).
- **Escrita atômica única (V-08/A2.6b).** `mkstemp` no mesmo diretório +
  `fsync` + `os.replace`, `GateError` tipado; CLI reporta o erro sem traceback.
- **Contrato binário único (A2.1b/A2.2c/S-05).** Novo
  `python/jarbas_system0/contracts.py`; `system0.py`, a ponte e o CLI usam o
  mesmo layout, a mesma escada e a mesma checagem de versão (`bad_version`).
- **Leituras sem side effect (A2.3c/S-07).** `status()`/`get_card()` não
  reescrevem `pending-hitl.json`; expiração/GC só no caminho de escrita.
- **Performance (A2.3b/S-04).** `crc32` nativo (`zlib`) e `content_digest`
  cacheado por frame.
- **Build puro e hardening.** `flake.nix` usa o input `openjarvis-src` (fim do
  `--impure`/`JARBAS_OPENJARVIS_SRC`), deduplica tmpfiles via
  `module/organismo.nix`, ganha `checks.python-tests` e ruff/mypy/shellcheck no
  devShell; `module/aether-service.nix` usa `ExecStart` em lista,
  `packageHash` (sha256 verificado em `ExecStartPre`) e `hitlTokenFile` por
  `EnvironmentFile`, com hardening extra de systemd.
- **Inventário do laboratório:** `scripts/LAB-INVENTORY.md` classifica os 133
  scripts históricos (fases 0–8) e separa o que é operacional.
### Achados do smoke ao vivo (mesma rodada)

O ensaio real `nix-propose` → `nix-approve` contra o `aether` `48eb123`
(`governor --headless --no-lan` publicando `aether_s0.bin`, `aether-api` em
`127.0.0.1:18183`, `AETHER_HITL_TOKEN`) revelou três defeitos que os testes com
`tmp_path` não pegavam:

- **`--s0 <diretório>` não funcionava:** o leitor abria o diretório como
  arquivo (`error='io'`), o card nascia sem `cert_digest` e o approve recusava
  com `no_s0_certificate` — indistinguível de “AETHER mudo”. Agora diretório
  resolve para `aether_s0.bin`/`aether_state.bin` (regressão em
  `test_system0.py`).
- **`status`/`watch` sem `--managed` estouravam `TypeError` cru**
  (`Path(None)`). O CLI usa `--managed` → `NOSD_AI_MANAGED_PATH` →
  `/etc/nixos/ai-managed.nix`, e falha de configuração responde com mensagem +
  exit 2.
- **O card HITL mostrava o texto colado, não o staging:** com proposta JSON o
  humano veria o JSON cru e aprovaria o que não seria aplicado. O
  `diff_preview` passou a ser calculado sobre o arquivo de staging renderizado.

Resultado do ensaio: `HTTP 200`, `verdict=Act`, `effect_allowed=true`,
`receipt_mac=0bf626a4…` e `receipt_canonical` de 7 campos gravados no
`nix-confirm.request`; recomputo independente do HMAC `True`, segredo errado
recusado, `artifact_digest` do canônico == `sha256(staging)`. O helper root
(que roda o mesmo algoritmo via `LoadCredential`) não foi executado: exige
systemd em NixOS.
- **Limites honestos desta rodada:** single-writer/daemon root único (P2.1/P2.3)
  ficaram na forma mínima (lock do consumidor + escrita atômica) e a migração
  de propostas Nix livres antigas para JSON é manual. Não houve
  `nixos-rebuild`/systemd real (Windows/Git Bash): validação feita foi
  `nix-instantiate --parse` + eval dos dois módulos na WSL. Suíte: **102
  testes OK**.

## Recibo do veredito conferido no cliente (2026-11-30)

O `aether` `48eb123` passou a recusar `cert_digest` forjado/obsoleto (janela de
16 quadros) e a assinar o `Act` com `receipt_mac` (HMAC-SHA256 sobre
`aether.receipt/1|<tick>|<posture>|<cert_digest>|<artifact_digest|none>|<verdict>|<effect_allowed>`).
O gate agora fecha o outro lado da prova:

| Antes | Depois |
|---|---|
| `Act` aceito só com eco do `cert_digest` + `posture` medida | `AETHER_HITL_TOKEN` presente ⇒ `receipt_mac` recomputado sobre os campos ecoados; ausente ou divergente recusa (`invalid_or_missing_receipt_mac`) antes de qualquer escrita |
| `nix-confirm.request` sem o recibo | `verdict_tick` + `receipt_mac` + `receipt_canonical` gravados; o helper root confere o HMAC quando o anel está armado (ver seção de correções) |
| `fetch_aether_verdict` só julgava status/veredito | mesmo veredicto, agora com `receipt_secret` opcional ou `AETHER_HITL_TOKEN` do ambiente |

- Funções puras novas em `nix_ring_gate.py`: `receipt_canonical_string`,
  `verify_receipt_mac` (stdlib `hmac` + `hashlib`, `compare_digest`) e
  `receipt_secret_from_env`; `ConfirmResult` carrega `receipt_mac`/`verdict_tick`.
  `artifact_digest` continua viajando como `sha256(staging)`.
- Segredo do recibo: `receipt_secret` explícito → `AETHER_RECEIPT_SECRET` →
  `AETHER_HITL_TOKEN` → token do próprio pedido (só com
  `NOSD_NIX_REQUIRE_RECEIPT_MAC=1` ou `require_receipt_mac` no gate); pedir
  recibo sem segredo é recusado (`receipt_secret_unavailable`) antes da rede.
- Card confirmado guarda `receipt_mac`/`verdict_tick` em `pending-hitl.json`
  (e sobrevive a restart); recibo inválido mantém o card `pending`.
- Testes: 16 novos (`test_nix_ring_gate.py` 11, `test_runtime_bridge.py` 5) —
  canônico/HMAC, recibo válido, adulterado, ausente, segredo explícito,
  compatibilidade sem `AETHER_HITL_TOKEN`, fallback/precedência de segredo,
  `Abstain/stale_or_unknown_cert`, e a ponte mantendo o card `pending` e
  gravando a trilha do recibo quando confirma. Suíte: **86 testes OK**.
- Smoke ao vivo via CLI (`nix-propose`/`nix-approve`, `aether-governor` +
  `aether-api` em `127.0.0.1:18183`, `48eb123`): `Act` com `tick=78` e
  `receipt_mac` conferido por recomputo independente (segredo certo `True`,
  errado `False`), confirm com `verdict_tick`/`receipt_mac`, card `confirmed`
  com a trilha; `cert_digest` forjado ⇒ `Abstain/stale_or_unknown_cert`; borda
  falsa com recibo adulterado ou ausente ⇒ `invalid_or_missing_receipt_mac`
  sem escrever confirm. Processos encerrados e temp limpo.
- Limite honesto (AETHER §10.5): segredo compartilhado, não assinatura pública;
  o canônico não cobre `authority`; o S0 só tem `crc32` (sem assinatura), então
  o recibo prova emissão — não a autenticidade dos bytes do S0. No gate a
  verificação sem segredo fica desligada; no helper root ela é fail-closed
  quando o anel está armado (`requireReceiptMac`).

## Fase 2 amarrada ao certificado do S0 (2026-11-30)

Auditoria do `POST /v1/aether/verdict` em `f1cc5cf` (`src/api/mod.rs:2321`,
`src/core/verdict.rs:219`): o AETHER **não** compara o `cert_digest` recebido
com o certificado do S0. Ele só valida o formato (64 hex) e usa a presença como
`has_certificate`; um digest inventado satisfazia a condição. O que a borda
verifica de verdade é o segredo `x-aether-hitl` em `authority >= 255`, a
postura derivada do **seu** S0 e a invariante `Act ∧ effect_allowed`.

O gate mandava `sha256(staging)` no campo `cert_digest` — evidência que não
dizia nada sobre o estado do host. Agora:

| Antes | Depois |
|---|---|
| `cert_digest = sha256(staging)` no veredito | `cert_digest = S0Snapshot.cert_digest` (o digest que o AETHER publica em `aether_s0.bin`) |
| conteúdo sem nome próprio | `staging_digest` no gate/card e `artifact_digest` no corpo JSON (auditoria; a borda atual ignora chaves desconhecidas) |
| `nix-confirm.request` só com `verdict_digest` | `verdict_digest` (contrato do helper) + `staging_digest` + `cert_digest` |
| rollback só com `cert_digest` | `cert_digest` (S0) + `staging_digest` (conteúdo) |

- Fail-closed novo: sem certificado no S0 (ausente ou digest zerado), ou com
  valor que não seja sha256 hex, o gate recusa **antes da rede**; a resposta só
  vale com eco exato do `cert_digest` e `posture` não nula (S0 ausente ⇒
  `Abstain/posture=null`).
- API: `confirm_switch(..., cert_digest=...)`; CLI do gate ganhou
  `--cert-digest`; `StageResult.cert_digest` → `staging_digest`.
- Testes: 4 novos (cert ausente/malformado sem rede, eco divergente, `Act` sem
  postura) + o caminho feliz agora verifica `cert_digest` e `artifact_digest` no
  corpo enviado. Suíte: **70 testes OK**.
- Limite honesto: a amarração é de consistência (o cliente usa o digest que o
  servidor publicou), não criptográfica — o S0 tem CRC32, não assinatura. Fechar
  no servidor exigiria o AETHER comparar `cert_digest` com o S0 atual e assinar
  o par (cert, veredito); isso é mudança no AETHER, fora do escopo.

## Ponte viva — postura + retenção DeepFocus + HITL NX.1 (2026-11-29)

`python/jarbas_system0/runtime_bridge.py` (`JarbasRuntimeBridge`) une
`System0Reader` + `System0Gate` + `NixRingGate` **sem tocar no `openjarvis`**
(upstream read-only): postura em tempo real com transição, fila diferida de
notificações (`DeepFocus`/`IdentityAlert`/`DegradedLocked`) e cards HITL
persistidos em `<data_dir>/pending-hitl.json` (`card_id`, `cert_digest`,
`diff_preview`, TTL 600 s, `attempts`).

| Entrega | Evidência |
|---|---|
| bridge + CLI (`status`/`watch`/`nix-propose`/`nix-approve`/`nix-reject`) | `scripts/jarbas_socket_bridge.py` — legado `--self-test` continua 10/10 |
| testes da ponte | `python/jarbas_system0/tests/test_runtime_bridge.py` — **12 testes**; suíte **64 OK** |
| smoke ao vivo | `aether-governor --headless` + `aether-api 127.0.0.1:18183` com `AETHER_HITL_TOKEN`: `propose` para card; `approve` sem token bloqueado antes da rede; token errado = `HTTP 403/Propose` sem `nix-confirm.request`; token certo = `HTTP 200/Act` + `nix-confirm.request` com `verdict_digest` correto; `reject` = `nix-rollback.request` |

- Fase 2 só grava `nix-confirm.request` com `200 + verdict=="Act" +
  effect_allowed==true`; `403`/`Propose`/timeout mantêm o card `pending` (o
  humano pode tentar de novo) e TTL vencido marca `expired` sem escrever nada.
- `bind_openjarvis_runtime(executor, engine, proactive_agent)` injeta o gate por
  composição (executor embrulhado antes da tool, proatividade com `notify`
  diferido) — nenhuma alteração em `OpenJarvis/`.
- Limite honesto: nenhum `nixos-rebuild` rodou no smoke (request files em
  diretório temporário, sem `systemd.path` do host); posturas críticas foram
  exercitadas só com frames sintéticos nos testes.
- Detalhes: `docs/RUNTIME-BRIDGE.md`.

## NX.1 two-phase + system0 internalizado (2026-11-29)

Duas entregas no mesmo commit `2378bc6` (13 arquivos novos, +2900 linhas; nenhum arquivo rastreado alterado):

| Entrega | Arquivos | Evidência |
|---|---|---|
| `system0` internalizado (sai a dependência do pacote `openjarvis`) | `python/jarbas_system0/{system0,system0_gates,__init__}.py` + 5 módulos de teste | **36 testes** verdes, só stdlib |
| Anel NX.1 two-phase com gate AETHER | `nix/modules/cortex-nix-ring.nix`, `nix/modules/ai-managed.nix`, `python/jarbas_system0/nix_ring_gate.py` | **10 testes** verdes; `nix-instantiate --parse` OK nos 2 módulos |

- Modelo portado do NiX-AIOS (`2f18f2a`, read-only): request files em `/var/lib/nosd` observados por `systemd.path`, helpers root `nosd-nix-apply`/`nosd-nix-rollback`; o daemon nunca roda `nixos-rebuild`.
- Defaults preservados: `armRing=false`, `autoSwitch=false`, `requireHitlConfirm=true`, `buildVmFirst=true`, `twoPhase=true`. Opções em `services.jarbasCortexRing` (consolidado ainda em 2026-11-29: `module/cortex-nix-ring.nix` virou re-export e `scripts/nx-ring.py` virou shim — ver seção seguinte).
- Ponto de inserção do gate: entre `nixos-rebuild test` (Fase 1) e `nixos-rebuild switch` (Fase 2). `nix-confirm.request` só é gravado com HTTP 200 + `verdict=="Act"` + `effect_allowed==true` de `POST /v1/aether/verdict` com `x-aether-hitl`; o helper ainda confere `verdict_digest == sha256(/etc/nixos/ai-managed.nix)` e TTL de 600 s antes do switch.
- Suíte completa: `python -m unittest discover -s python/jarbas_system0/tests` → **46 testes OK** (36 + 10), sem `PYTHONPATH`.
- Detalhes: `docs/NX1-TWO-PHASE-AETHER.md`; aprendizados: `docs/MEMORIA-NX1-SYSTEM0.md`.
- Limite honesto: `nixos-rebuild build-vm/test/switch` não executados (host Windows); só parse. Contrato AETHER provado por injeção de `opener`, não contra servidor vivo nesta rodada.

## Consolidação do anel — uma autoridade só (2026-11-29)

Auditoria: `module/configuration.nix` importa `./cortex-nix-ring.nix`, `flake.nix`
(liveModules) importa o mesmo arquivo e `scripts/f2-wire-organismo.sh` /
`f3-rebuild.sh` instalavam `scripts/nx-ring.py` em `/etc/nixos/scripts/`. Havia
duas implementações concorrentes do anel e dois escritores possíveis de
`nix-{apply,confirm,rollback}.request` — bypass em potencial do veredito AETHER.

| Antes | Depois |
|---|---|
| `module/cortex-nix-ring.nix` (opções, units, guard de 30 s) | re-export de ~30 linhas: localiza `nix/modules/cortex-nix-ring.nix` (checkout ou `/etc/nixos/`) e só faz `imports` |
| `scripts/nx-ring.py` (850 linhas: allowlist, staging, HITL, switch, guard) | shim de ~35 linhas: `sys.path` + aviso de depreciação + `nix_ring_gate.cli()` |
| `module/ai-managed.nix` + `nix/modules/ai-managed.nix` | só `nix/modules/ai-managed.nix`; deploy copia como seed **sem sobrescrever** `/etc/nixos/ai-managed.nix` existente |
| `services.jarbas-cortex-ring.enable` | `services.jarbasCortexRing.enable` (já `true` em `module/configuration.nix`, inerte: `armRing=false`) |
| guard pós-switch de 30 s | rollback explícito via `nix-rollback.request` / `request_rollback()`; barreira antes do switch é o veredito AETHER |

- `scripts/tests/test_nx_ring.py` (que exercitava os internos do script) saiu;
  entrou `python/jarbas_system0/tests/test_nx_ring_shim.py` (6 casos: aviso de
  depreciação, `validate` ok/denylist, `apply` armado e desarmado, `confirm` sem
  HITL, `rollback`/`status`).
- Suíte: **52 testes OK** (`python -m unittest discover -s python/jarbas_system0/tests`).
- `nix-instantiate --parse` OK em `nix/modules/{cortex-nix-ring,ai-managed}.nix`,
  `module/cortex-nix-ring.nix`, `module/configuration.nix` e `flake.nix`.
- **Eval executado** (fecha o gap do `--parse`): `nix eval` via
  `import <nixpkgs/nixos/lib/eval-config.nix>` sobre
  `module/cortex-nix-ring.nix` + `services.jarbasCortexRing.enable = true` →
  `enable=true`, unidades `nosd-nix-apply`/`nosd-nix-rollback` com
  `Type=oneshot` e `ExecStart` válido (PATH com `nixos-rebuild-ng`),
  `armRing=true` injetando `NOSD_NIX_RING=1`. Receita no
  `docs/NX1-TWO-PHASE-AETHER.md`.
- O eval pegou um bug real: `lib.mkIf (config.services ? nosd)` no atributo
  interno criava `systemd.services.nosd` sem `ExecStart`; agora o módulo usa
  `systemd.services = lib.mkMerge [ … (lib.mkIf …) ]` e nenhuma unit vazia
  aparece quando `services.nosd` não existe.
- Contrato registrado em três lugares: docstring de `nix_ring_gate.py`, cabeçalho
  de `nix/modules/cortex-nix-ring.nix` e seção "NX.1 — autoridade única" do `README.md`.
- Limite honesto: nenhum `nixos-rebuild` foi executado após a troca de opção e do
  re-export; o eval usou o nixpkgs do canal da WSL (`26.05pre-git`), não o pin do
  `flake.lock`. Validar com `nixos-rebuild build-vm` antes de armar o anel.

## Fases concluídas (8/8 + model-fit runtime)

| Fase | Data | Entrega | Evidência |
|---|---|---|---|
| 0 | 11-24 | NixOS-WSL 26.05 + flake + ollama-cpu + rollback | f0-check 6/6 |
| 1 | 11-24 | OpenJarvis 9991 testes verdes + backend/frontend systemd + `OPENJARVIS_HOME` | 9991 passed (marco da Fase 1); baseline real 2026-11-27: **10019 passed / 117 skipped** |
| 2 | 11-24 | nsgdb adapter I1 (memory+traces+scheduler) · 2 fixes nsgdb · 14/14 gates | `test_nsgdb_adapter` |
| 3 | 11-24 | AETHER I3 loop fechado: act com **0 tokens** · breaker · `aether-api.service` · #1332 | `test_aether_engine` 11/11 |
| 4 | 11-24 | **13 anticorpos** verdes · I2 `recall(path=)` injeta regra e roda gate · 3 fixes clone | 59 passed |
| 5 | 11-25 | Ciclo auto-melhoria: quarentena→gates→geração→pós-métrica nsgdb | `cycle-f5-20261125` |
| 6 | 11-26 | Doutrina L4 "sem pesos" + `commit_run` F5-retro + health/tensions/era | `f6-cycle.sh` |
| 7 | 11-26 | Live USB ISO 551MB + zram + GPU first-boot (`jarbas-f7-profile`) + degradado | `nix build .#nixosConfigurations.jarvis-live` |
| 8 | 11-26 | **SQLite — scrub parcial (v1/v2/v3-parte1)** · v1: audit hash-chain JSONL · v2: telemetria JSONL-particionada · v3-parte1: 5 stores → JSONL · **~10 arquivos de estado interno ainda em SQLite** (pendência documentada) | baseline real 2026-11-27: suíte **10019 passed / 117 skipped**; gates **59 passed / 2 skipped** via `nix develop` |
| 7b | 11-26 | **model-fit runtime (llmfit)**: registry multi-propósito geral/visão/emb/reason/codigo | `f7-model-fit.py` |

## Arquitetura final

```
jarbas-intelligence.py (autopilot: necessidade → llmfit → download → uso → cache disco → nsgdb)
    │
    ▼
AetherEngine (aether-local) ──► AETHER api :8100 (EXP3 + MemoryExpert + sgdb view)
    │ act/abstain                    │
    │ 0 tokens (fatos)               │ sgdb visão própria + outbox I4
    ▼                                ▼
OpenJarvis backend :8000 ◄──────── neural-sgdb MCP :stdio
    │                               (organismo: /var/lib/jarbas/nsgdb/memory.db)
    ├── traces → nsgdb L2+L3
    ├── scheduler → nsgdb L3
    ├── memory → nsgdb L3 (supersede #1189)
    ├── audit → journal JSONL hash-chain
    └── telemetria → JSONL particionado por dia
```

## Estado dos repos

| Repo | Versão / HEAD | Remoto |
|---|---|---|
| JARBAS | `master` (`f0..f8` + bridge + NX.1) | github.com/msrovani/nix-jarbas (público) |
| OpenJarvis (clone) | 4 commits de patches/gates | github.com/open-jarvis/OpenJarvis (upstream, PRs candidatas) |
| AETHER | `0.6.6` @ `195770c` (`v0.1.12-81-g195770c`, 2026-11-28) | github.com/msrovani/AETHER |
| neural-sgdb | `1.7.5` @ `50b09c0` (`v1.7.2-12-g50b09c0`, 2026-11-28) | github.com/msrovani/neural-sgdb |

> **Atualização 2026-11-29:** referências de versão/HEAD de AETHER e neural-sgdb sincronizadas com os repos locais em `C:\Users\msrov\Documents\AETHER` e `C:\Users\msrov\Documents\neural-sgdb`. As referências históricas a commits específicos (ex.: `3143c2c`, `e4e097f`, `1d6fdf0`) foram mantidas onde descrevem correções feitas naquela fase.

> **JARBAS com remote (2026-11-29):** `origin = https://github.com/msrovani/nix-jarbas.git`
> configurado com `master` rastreando `origin/master`; `7928ab1` e o commit NX.1
> foram enviados. O repo é público. `docs/SEM-REMOTE.md` descreve o período
> anterior (sem CI/backup externo) e não é mais o estado atual.

## PRs candidatas a upstream

- **OpenJarvis**: #1088 (flat shape), #1332 (shell fast path), #1173 (LoopGuard determinístico), #1175 (loader), gates de anticorpos (`tests/gates/`)
- **neural-sgdb**: `1d6fdf0` (probe scope), `e4e097f` (stop-words)
- **AETHER**: `3143c2c` (MemoryExpert na API), coherence/calibração

## Pendências honestas (v3-continuação + infra)

1. SQLite scrub C final: ~6 arquivos (agents/manager 872l, connectors/store 585l, learning 812l, sync_engine 288l) — SQL de consulta complexa, cada um é um PR médio
2. **Migração ext4** do workspace (elimina a classe 9p inteira)
3. Live USB em hardware real: flash + boot + chat <3min + tok/s GPU + raiz-ro/`/persist`
4. uv2nix (empacotamento puro) → Fase 8+
5. Replay I4 (outbox → EXP3 cross-substrato)
6. Windows binary do nsgdb (pré-fix) + recompressão memory.db dev (159MB)
7. ~~Configurar `origin` do JARBAS~~ — **feito 2026-11-29**: `github.com/msrovani/nix-jarbas`, `master` com tracking, push normal (sem force/amend)
8. Banner `node22` em `flake.nix:68` (devshell usa `nodejs_24`; arquivo fora do escopo desta rodada)

## Boot — ensaio em VM e mitigações (2026-11-30)

- **Ensaio de boot em VM** (`nix build .#firstboot-vm-test`, NixOS test com
  `/dev/kvm`): sobe o módulo real e valida, na unit de verdade, `FIRST_BOOT`
  (markers + assinatura + persona semeada), `RESUME_SAME_HW` preservando
  edição do usuário, salvar/restaurar conexão do NetworkManager com `0600` e
  `DEGRADED_NO_PERSIST` sem persist gravável. Fica fora de `checks` por
  exigir KVM.
- `jarbas-firstboot.service` passou a ordenar-se antes de
  `NetworkManager.service` (Wi-Fi restaurado precisa existir antes do NM) e
  antes de `ollama.service` (bind-mount do `OPENJARVIS_HOME`).
- `f7-profile`: falha do `nixos-rebuild switch` no live (raiz squashfs) não
  aborta mais o boot — registra `failed` em `<persist>/jarbas/nixos/rebuild-status`,
  segue em cpu (default do ISO) e deixa `model-fit`/chat funcionando.
- `jarvis-pull-model` consulta o catálogo local antes de puxar o modelo
  (modelos continuam não persistidos — decisão de tamanho).
- **ISO com fonte explícita**: `scripts/build-live-iso.sh` constrói
  `jarvis-live` com `--override-input openjarvis-src`, porque o input
  `path:./OpenJarvis` não resolve numa árvore `git+file:` (o repo externo é
  ignorado pelo git daqui) e o build morria em "do not know how to unpack".
  O script também atualiza `scripts/jarvis-live.iso-link`.
- O ensaio em VM ganhou um segundo nó em modo `installed` (persist default
  `/var/lib/jarbas-persist`): valida que o disco instalado reaproveita o mesmo
  fluxo, com `FIRST_BOOT` virando `RESUME_SAME_HW`.

## Ondas 1–3 (verificabilidade, segurança e documentação)

O resumo do que foi implementado e do que ficou pendente está em
`docs/STATUS-IMPLEMENTACAO.md`; o ponto de partida é `docs/BASELINE-2026-11-27.md`
(**10019 passed / 117 skipped**, com gates 59 passed / 2 skipped).
