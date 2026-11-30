# Status da implementação — Ondas 1–3 (2026-11-27/28)

Plano aprovado e executado. Registro definitivo do que foi implementado, validado
e do que permanece pendente. **Nenhum commit/push foi feito.**

## Verificação final consolidada

| Verificação | Resultado | RC |
|---|---|---|
| Suíte Python completa (`pytest tests/ -n auto -m "not live and not cloud and not hub"`) | **10148 passed / 119 skipped** (159,79 s) | 0 |
| Rust (`cargo check --workspace --all-targets` + `cargo test --workspace --lib`) | todos os crates OK, 0 falhas | 0 |
| Nix (`nix flake check`) | `all checks passed!` | 0 |
| Frontend (`npm test` + `npx tsc --noEmit`) | 25 arquivos / 126 testes | 0 |
| Scripts Python (`py_compile`) | OK | 0 |

Baseline antes das mudanças: **10019 passed / 117 skipped** (`docs/BASELINE-2026-11-27.md`).
As afirmações históricas "10011 passed" e "SQLite zero" foram uniformizadas.

## Onda 1 — verificabilidade e segurança (concluída)

| Item | Entrega |
|---|---|
| W1-01 | Todos os gates passam a propagar o status real do pytest (`set -euo pipefail` + captura antes de `tail`/`grep`). Prova comportamental: exit 7 propagado. |
| W1-02 | Documentação alinhada ao baseline; `npm audit` fail-closed (`audit_status >= 1`). |
| W1-03 | Auto-aprovação de `shell_exec` removida; confirmação HITL/fail-closed via `ApprovalStore`. |
| W1-04 | `BoundaryGuard` instanciado e injetado em todos os executores. |
| W1-05 / W1-07 / W1-12 / W1-14 | Fail-closed de auth/audit/scanners; guardrails com redação antes do `yield` (BLOCK sem entrega); chave Ed25519 0600; segredos mascarados no journal; AETHER exige autoridade/support/certificado; `inspect.signature` no orquestrador. |
| W1-08 | `expandvars` removido de headers HTTP; SSRF com `Policy::none()` + revalidação de redirects + IP fixado. |
| W1-09 | Capabilities Tauri sem `allow-spawn/open/kill/stdin-write`; comandos tipados; CSP com nonce; ATS por domínio. |
| W1-10 | Chave em keyring, ticket WebSocket monouso (endpoint `POST /v1/agents/ws-ticket` criado), flag de updater em runtime; live USB sem senha vazia/`wheel`. |
| W1-11 | File tools com `canonicalize`/raiz/ADS; mounts resolvidos; Wasmtime com deadline; `subprocess_sandbox` com `shell=False`. |
| W1-13 | Gates administrativos, IDOR, webhook allowlist, `/v1/cloud/reload` com allowlist+lock, ACL `/agent`, tokens Slack via `env=`. |
| W1-15 | Autopilot sem `systemctl stop/start` do AETHER; `argparse`; `close()` do cliente MCP; matching por tag completa. |
| W1-16 | Panics eliminados (UTF-8, timeout com abort, `Result` em DB Rust, `total_cmp`, `HeaderValue` validado). |
| W1-17 | Gate de organismo dividido em unidade + `live`; paridade nativa com skip explícito. |

## Onda 2 — arquitetura/performance/concorrência (concluída)

| Item | Entrega |
|---|---|
| W2-01 | EventBus (Rust) clona subscritores sob lock e solta antes de invocar. |
| W2-02 | ToolExecutor com timeout real e abate; pool saturável corrigido. |
| W2-03 | Shutdown com drain em `to_thread`; tasks/threads registradas; `close()` idempotente; `AsyncLoopRunner` sem loop fechado sob thread viva. |
| W2-04 | `SessionStore` com índice em memória e 1 `fsync` por operação — O(N²) eliminado (flaky de concorrência corrigido). |
| W2-05 | Descoberta MCP em `to_thread`/`AsyncClient` com cache negativo TTL. |
| W2-06 | Auditoria em fila com worker e batch `fsync`; histórico limitado; `ws_bridge` com métricas/unsubscribe. |
| W2-07 | Uploads com limite/streaming; `to_thread`; backend reutilizado; modelo por requisição via `ContextVar`. |
| W2-08 | Workflow O(V+E) + DFS iterativo; Pareto incremental; Regex `Lazy`; parse JSON com offset; 200 trials em orçamento. |
| W2-09 | Cadeia de hash transacional; `verify_chain()` falha em linha forjada/JSON inválito/`id` não contíguo. |
| W2-10 | Zero caminhos `/mnt/c/Users/msrov` no repo versionado; opções Nix parametrizadas. |
| W2-11 | Gate tok/s no first-boot do live USB (`F7_TOKS_THRESHOLD`), marker só no sucesso. |
| W2-12 | `useStorePackage` + derivação uv2nix preparada, **default desativado** (ver pendência). |
| W2-13 | `openjarvis.builders` extraído do CLI; SDK sem dependência de `cli.ask`; engine com lock; registry model-fit unificado. |
| W2-14 | Descoberta de engines limitada a 8 threads, `close()` no ramo de falha, cache por janela; `RUST_AVAILABLE` como métrica viva. |
| W2-15 | Gate G-1173 convertido para paridade; fast path só habilitado com paridade provada. |

## Onda 3 — testes/higiene (concluída)

| Item | Entrega |
|---|---|
| W3-01 | Testes de contrato SSRF com `wraps=real_check` + `assert_called_once_with`. |
| W3-02 | Sleeps substituídos por `Event`/`Condition` e relógio fake. |
| W3-03 | `uv sync --frozen` + `uv lock --check` na CI; Python 3.13 na matriz Linux; `target-version=py311`. |
| W3-04 | Testes de texto-fonte substituídos por comportamento/artefato; lifecycle real da GUI. |
| W3-05 | Versões Tauri/npm/Cargo sincronizadas via `autotag.yml`; gates de cobertura por pacote (85/70/80). |
| W3-06 |Conversas no desktop só com IDs; flag de updater em runtime. |
| W3-07 | Docs reordenadas e uniformizadas; `docs/SEM-REMOTE.md`; baseline registrado. |
| W3-08 | Código morto mapeado/classificado; leitores externos legítimos preservados. |

## Imagem do live USB

- Build: `nix build .#nixosConfigurations.jarvis-live --out-link result-live-usb`
- Artefato: `result-live-usb/iso/nixos-26.11.20261121.2786a2a-x86_64-linux.iso` (~620 MB)
- Autologin restabelecido **sem** `wheel` e sem senha vazia (boot → console `jarbas@nixos`), mantendo a correção W1-10.
- VM emulada: QEMU KVM + VNC `:0` → websockify `:6080`; tela acessível em `http://localhost:6080/vnc.html`.

## Pendências explícitas

1. ~~**uv2nix (W2-12)**~~ — **CONCLUÍDO (2026-11-28)**: OpenJarvis empacotado na store (`packages.openjarvis`), dependências resolvidas via `nixpkgs/python312Packages` (equivalente funcional do uv2nix sem os inputs extras). O live USB usa `useStorePackage = true` — o `jarvis` existe DENTRO da ISO. Detalhes: `src` = input de flake `openjarvis-src` (`path:./OpenJarvis`) — build puro, sem `--impure`/`JARBAS_OPENJARVIS_SRC` desde 2026-11-30; `openai` removido do pacote (checks com numpy/scipy/isort estouram OOM no WSL e o Ollama não o precisa em runtime); `watchfiles` com `doCheck=false` (teste upstream quebrado).
2. **Boot → chat no live USB (concluído)**: o shell do usuário `jarbas` É o chat (`jarbas-console` → `jarvis chat --engine ollama --model qwen3:0.6b --num-ctx 4096`), autologin sem `wheel` e sem senha vazia. Modelo baixado no primeiro boot por `jarvis-pull-model` (retry ×12, `journal+console`); sem `HOME` o CLI do ollama dá `panic: $HOME is not defined` — corrigido. Validação real: ISO 664 MB, QEMU/KVM, login automático, `/help` e resposta do modelo no chat (`http://localhost:6080/vnc.html`).
3. **Paridade Rust/Python do LoopGuard** — G-1173 faz skip explícito: as regras nativas divergem de fato; fast path permanece desligado até correção.
4. **Remote do JARBAS** — sem `origin`; comando sugerido em `docs/SEM-REMOTE.md` (decisão do usuário).
5. **SQLite scrub C** — **CONCLUÍDO (Onda 2 desta rodada)**: os 6 arquivos de estado interno que ainda usavam SQLite foram migrados para o padrão JSONL-journal (`agents/manager.py`, `connectors/store.py`, `connectors/embedding_store.py`, `connectors/sync_engine.py`, `learning/optimize/store.py`, `learning/spec_search/storage/session_store.py`). `grep sqlite3` nesses arquivos = 0.
6. **CI do `autotag.yml`** — não executado em CI real; versão sincronizada por leitura/escrita local.
7. **Live USB em hardware real (GPU/tok/s)** — validado só em QEMU; em emulação a GPU é sempre 0% (não há passthrough), então o gate tok/s precisa de bare metal.
8. **`tests/server/test_connector_test_isolation.py::test_delayed_sync_finishes_before_database_paths_are_restored`** — falha de isolamento pré-existente (tmp compartilhado, `sync_state.db`); não relacionado às mudanças deste plano.
9. **`pin-utils 0.1.0` unmaintained** — transitivo de `futures`; sem patch upstream. Opção: silenciar com `cargo-audit.toml ignore`.
10. **P2-06** — **CONCLUÍDO (2026-11-30)**: clippy `unwrap_used`/`expect_used` em produção Rust = **0 warnings** (antes: 40 sites — security 20, agents 12, learning 7, tools 3). Todos os sites corrigidos: regexes estáticos em `Lazy` com `#[allow]` + comentário de invariante, `grpo.rs` `unwrap_or_default()`, `sqlite.rs` `expect` com prova, `native_openhands.rs` recompilado por chamada movido para `Lazy`. `cargo check` OK, 485 testes passando.
11. **P3-04** — **CONCLUÍDO**: CI já tem job `supply-chain-audit` (cargo-audit + pip-audit report-only) e `security-sast.yml` (SAST + lock audit). `frontend.yml` fail-closed.
12. **P3-05** — **CONCLUÍDO**: 4 testes de paridade nativa migrados de `pytest.skip` (invisível) para `pytest.xfail` (explícito no relatório): `test_capabilities.py`, `test_rate_limiter.py`, `test_optional_native_security.py`, `test_scanner.py`. Resultado: 101 passed, 81 xfailed (antes: skips invisíveis).
13. **P3-06** — **CONCLUÍDO**: gates de cobertura por pacote já implementados no CI: security ≥85%, auth_middleware ≥70%, core.config ≥80%, global ≥60%.

## Rodada 2 da auditoria (tríade: sistemas + ofensiva + minimalismo) — 2026-11-28

Plano de 3 ondas aprovado. Estado da **Onda 1**:

| ID | Item | Estado |
|---|---|---|
| P1-01/P1-12 | `cli/ask.py:338` auto-aprovação → `_hitl_confirm` (HITL, default False) | ✅ 832 testes verdes |
| P1-02 | `shell_exec`: `shell=False` + `shlex.split` + recusa de construtos; `env_passthrough` com allowlist (rejeita segredos/loaders); `working_dir` `resolve(strict=True)` (TOCTOU); decode `utf-8`/`errors="replace"` | ✅ 1844 testes verdes |
| P1-04 | `cargo audit`: 10 vulns → **0**; `quinn-proto 0.11.19`, `quinn-udp 0.5.16`, `url 2.5.9`, `anyhow 1.0.105`; `pyo3 0.29.3` já OK; `hickory-resolver` **não está na árvore** (reqwest sem `hickory-dns`) | ✅ 488 testes Rust |
| P1-05 | `fastapi 0.136.3,<0.137` (teto do vllm) + `starlette>=1.0.1` pinado; upgrade para 0.163.2 bloqueado por `vllm#69489` | ✅ decisão fundamentada |
| P1-07 | `idna 3.20`, `certifi 2026.10.23`, `anyio 4.16` | ✅ |
| P1-08 | `uv sync --frozen` + `uv lock --check` no CI do clone | ✅ (docs.yml com o agente Nix) |
| P1-09 | `@app.on_event`/`@router.on_event` → `lifespan` (app.py, ws_bridge.py); drain W2-03 no lifespan | ✅ 583 testes |
| P1-10 | `daemon/gateway.py` real (loop de vida, sinais, wire_channel, `python -m openjarvis.daemon`) | ✅ |
| P1-11 | `StartLimitIntervalSec`/`StartLimitBurst` + backoff nas units | ✅ |
| P1-06 | litellm: pin 1.109.1 é o patched; proxy endpoints não expostos | ✅ documentado |
| P2-11 | `total_cmp()` + `finite_or()` em ~30 pontos de entrada PyO3 | ✅ |
| P2-06 | 40 `unwrap/expect` de produção (security 20, agents 12, learning 7, tools 3) | ⏳ agente |
| P2-07 | 263 `except: pass` (sweep com regras: guarda de import vs supressão) | ⏳ agente |
| P2-05 | split do módulo-Deus `agent_manager_routes.py` | ⏳ agente |
| P2-10 | SQLite scrub C (~10 arquivos) | ⏳ agente |
