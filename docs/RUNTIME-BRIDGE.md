# Runtime bridge — o organismo vivo (postura + proatividade + NX.1)

A ponte fecha o ciclo **Física (`aether-governor`) → Postura/Veredito
(`aether-api`) → Ponte/Governança (`jarbas_system0`) → Mutação declarativa
(NX.1 two-phase)** sem editar uma linha do `openjarvis` (upstream read-only).

```
python/jarbas_system0/runtime_bridge.py     # JarbasRuntimeBridge
python/jarbas_system0/hud_feed.py           # feed somente-leitura do HUD/daemon
scripts/jarbas_socket_bridge.py             # CLI/daemon operacional
python/jarbas_system0/tests/test_runtime_bridge.py
python/jarbas_system0/tests/test_hud_feed.py
```

## Por que composição, e não fork

O bridge **não importa** `openjarvis`. Ele recebe objetos duck-typed em
`bind_openjarvis_runtime(executor, engine, proactive_agent)` e injeta o
`System0Gate` por fora:

| Injeção | Efeito |
|---|---|
| `executor.execute`/`executor.run` | wrapper que consulta o gate **antes** da tool; em `enforce`, tool bloqueada devolve `{"ok": false, "blocked_by": "system0", "reason": …}` e nunca chega ao upstream |
| `executor.system0` | o gate, para consulta direta |
| `engine.system0` | orçamento de inferência (`check_inference`) |
| `proactive_agent.system0` / `notify` | proatividade que respeita `DeepFocus` (fila diferida) |

Atualizar o `openjarvis` não quebra nada, porque nada foi copiado para dentro
dele.

## Postura e proatividade

`poll_posture()` lê os dois frames (`aether_s0.bin` 80 B + `aether_state.bin`
32 B) via `System0Reader` e devolve snapshot com `posture`, `previous`,
`changed`, `admission`, `allows_effects`, `tick`, `cert_digest` etc.

- **Sem S0 assinado não há postura**: `DegradedLocked`, `allows_effects=false`
  (fail-closed herdado do núcleo).
- `notify(content, priority)` retém em `DeepFocus`/`IdentityAlert`/
  `DegradedLocked`; `urgent`/`critical`/`hitl` nunca são retidos.
- A fila é bounded (`MAX_DEFERRED`) e `flush_notifications()`/`maybe_flush()`
  a libera quando a postura volta a `Normal`.

## Cards HITL do NX.1

`propose_nix_patch(nix_text, reason)` executa a **Fase 1** do gate
(`propose_and_stage`) e cria um card pendente em
`<data_dir>/pending-hitl.json`:

| Campo | Conteúdo |
|---|---|
| `card_id` | id curto (12 hex) |
| `staged_path` / `apply_request_path` | staging e o request da Fase 1 |
| `staging_digest` | `sha256` do staging em UTF-8/LF (vínculo do conteúdo) |
| `cert_digest` | `S0Snapshot.cert_digest` do frame publicado pelo AETHER no momento da proposta (roda a cada frame; a Fase 2 usa o certificado corrente) |
| `diff_preview` | diff unificado contra o `ai-managed.nix` atual (≤40 linhas) |
| `expires_at` / `ttl_remaining_s` | TTL de 600 s (o mesmo `CONFIRM_TTL_S` do gate) |
| `attempts` | cada tentativa de aprovação (HTTP, veredito, motivo) |

`approve_hitl_card(card_id, token)` só chama `confirm_switch` — e só um
`HTTP 200 + verdict == "Act" + effect_allowed == true` **com eco do
`cert_digest` e `posture` medida** marca o card como `confirmed` e grava
`nix-confirm.request`. `403`/`Propose`/timeout **não** são terminais: o card
segue `pending` enquanto o TTL não vence. `reject_hitl_card` marca `rejected`
e grava `nix-rollback.request`.

A evidência da Fase 2 é o **certificado do S0**, não o digest do staging: o
AETHER só confere o formato de `cert_digest` (ver
[`NX1-TWO-PHASE-AETHER.md`](NX1-TWO-PHASE-AETHER.md#o-que-o-aether-verifica-de-fato-auditoria-em-f1cc5cf)),
então o bridge recusa antes da rede quando o S0 não tem certificado (digest
zerado conta como ausente) e o gate exige o eco do valor enviado. O conteúdo
continua amarrado em `staging_digest`/`verdict_digest`.

TTL vencido ⇒ card `expired`, `nix-confirm.request` nunca escrito.

## Feed do HUD / daemon (`hud_feed.py`)

O HUD do produto é Slint dentro do `openjarvis` upstream (read-only), então a
integração não copia código para lá: a ponte publica **um contrato de leitura**
(`jarbas.hud/1`) e o widget/daemon consome.

| Campo | Conteúdo | Regra |
|---|---|---|
| `posture` | projeção de `poll_posture()` (`posture`, `admission`, `allows_effects`, `tick`, `cert_digest`, `identity_confidence`, `error`, `state_error`, …) | campo ausente continua `null`; nada é inventado |
| `mutations.allowed` | `bool` = `allows_effects` | **único** sinal que habilita gatilho de mutação de sistema na interface |
| `mutations.reason` | `ok` / `s0_unavailable` / `admission_quarantine` / `admission_require_hitl` / `posture_identityalert` / `posture_degradedlocked` | motivo estável para o painel; `detail` guarda o diagnóstico cru |
| `cards.items[]` | `card_id`, `reason`, `status`, `ttl_remaining_s`, `staging_digest` (+`_short`), `cert_digest` (+`_short`), `receipt_mac`, `verdict_tick`, `attempts` (contagem), `diff_preview` | o humano aprova o que foi assinado (Nix renderizado do staging) |
| `deferred` | `count` + `tail` da fila diferida | proatividade retida em `DeepFocus` |
| `paths` | `data_dir`, `managed`, `cards` | para o painel apontar os arquivos |

`build_hud_snapshot(bridge)` e `render_card(card)` **não escrevem em disco**:
expiração de card e GC continuam exclusivos do caminho de escrita da ponte
(A2.3c). Chamar o snapshot em loop é seguro e idempotente; `posture.changed`
só vira `true` na transição.

```python
from jarbas_system0.hud_feed import build_hud_snapshot, render_card

snapshot = build_hud_snapshot(bridge)
if snapshot["mutations"]["allowed"]:
    ...  # habilita propor/confirmar NX.1 e tools de efeito
for card in snapshot["cards"]["items"]:
    painel.texto = render_card(card)
```

## CLI (`scripts/jarbas_socket_bridge.py`)

Subcomandos novos, aditivos (o legado `--self-test`/`--posture`/`--decide`
continua idêntico):

```bash
# postura viva + fila + cards pendentes
python scripts/jarbas_socket_bridge.py status --data-dir /var/lib/nosd

# snapshot somente-leitura para o HUD/daemon (postura + mutação + cards)
python scripts/jarbas_socket_bridge.py hud --data-dir /var/lib/nosd

# loop (Ctrl+C sai)
python scripts/jarbas_socket_bridge.py watch --interval 2 --count -1

# Fase 1: valida, faz staging e emite o card (`--arm-ring` grava nix-apply.request)
python scripts/jarbas_socket_bridge.py nix-propose --file proposta.nix \
    --reason "trocar modelo base" --arm-ring

# Fase 2: veredito AETHER real (token por --hitl-token ou AETHER_HITL_TOKEN)
python scripts/jarbas_socket_bridge.py nix-approve --card <id>

# descarta + rollback explícito
python scripts/jarbas_socket_bridge.py nix-reject --card <id>
```

Opções compartilhadas dos subcomandos: `--data-dir`, `--managed`, `--cards`,
`--url`, `--s0`, `--state`, `--mode off|shadow|enforce`.

## Smoke test ao vivo (2026-11-29)

`aether-governor --headless --no-lan` + `aether-api 127.0.0.1:18183` com
`AETHER_HITL_TOKEN` e `AETHER_S0_DIR` num diretório temporário (nada tocado em
`/etc/nixos`), executor dos dois processos encerrado depois:

| Passo | Resultado real |
|---|---|
| `GET /v1/aether/posture` | `200` — `DeepFocus`, `identity_confidence ≈ 0.996`, `source` = S0 temporário |
| `status` (ponte) | postura `DeepFocus`, `signed=true`, `admission=allow`, `cert_digest` do S0 |
| `nix-propose --arm-ring` | card `8b0c14c06359`, `ttl=600`, `nix-apply.request` escrito |
| `nix-approve` sem token | bloqueado **antes da rede**: `missing hitl_token` |
| `nix-approve` com S0 sem certificado | bloqueado **antes da rede**: `no_s0_certificate` (fail-closed) |
| `nix-approve --hitl-token errado` | `HTTP 403`, `verdict=Propose`, `nix-confirm.request` **não** escrito |
| `nix-approve --hitl-token smoke-hitl-token` | `HTTP 200`, `verdict=Act`, `effect_allowed=true` → `nix-confirm.request` com `verdict_digest` = sha256 do staging |
| `nix-reject` | card `rejected`, `nix-rollback.request` com `reason=hitl_rejected:<id>` |

Nenhum `nixos-rebuild` rodou neste smoke: os request files foram escritos num
diretório temporário, sem o watcher `systemd.path` do host.

Reexecutado em 2026-11-30 contra `48eb123` com o anel armado
(`NOSD_NIX_RING=1 NOSD_NIX_TWO_PHASE=1`) e proposta JSON (D1=A): staging saiu
como template Nix renderizado, `nix-confirm.request` com `receipt_mac` +
`receipt_canonical` (7 campos) e HMAC conferido por recomputo independente;
card `confirmed` com `verdict_tick`. O ensaio encontrou e corrigiu três
defeitos de caminho/CLI — ver o CHANGELOG (“Achados do smoke ao vivo”).

## Limites honestos

- A prova é do contrato e do fluxo, não do metal: `build-vm`/`test`/`switch`
  continuam não executados (host Windows). O switch real exige o anel armado na
  bancada NixOS.
- O smoke usou o `aether-governor` recém-iniciado (postura `DeepFocus`
  transitória). `IdentityAlert`/`DegradedLocked` só são exercitados nos testes
  unitários (frames sintéticos), não contra o servidor vivo.
- `bind_openjarvis_runtime` foi testado com executor/proativo falsos. O feed
  do HUD tem contrato próprio (`hud_feed.py`, `jarbas.hud/1`) e testes, mas o
  painel Slint do `openjarvis` (read-only) ainda **não** consome o snapshot:
  falta ligar o widget ao comando `hud`. Nenhum código foi copiado para dentro
  do upstream.
