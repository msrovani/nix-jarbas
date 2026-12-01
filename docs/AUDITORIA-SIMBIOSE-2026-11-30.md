# Auditoria de Simbiose — 2026-11-30 (relatório + registro de implementação)

Escopo: 4 camadas acopladas — **NiX-AIOS/`nosd`** (clone somente-leitura @ `2f18f2a`),
**neural-sgdb** (local @ `947200e`, v1.7.6), **AETHER** (local; HEAD passou de
`48eb123` para `d2604f8`, v0.6.7 durante a auditoria), **JARBAS + OpenJarvis**
(local; HEAD `8c97925`, clone do upstream gitignored).

Modo da auditoria: somente-leitura nos repos; a **implementação posterior** foi
feita nos working trees, **sem commits**. Nenhum daemon/NixOS/metal foi executado.

---

## 1. Scorecard (8 frentes)

| # | Frente | Antes | Depois da implementação | Risco remanescente |
|---|---|---|---|---|
| 1 | Arquitetura/acoplamento | ATENÇÃO | ATENÇÃO | 4 decodificadores S0 divergentes; wasmi é da NiX-AIOS, não do OpenJarvis |
| 2 | Núcleo algorítmico | SAUDÁVEL (ressalvas) | SAUDÁVEL (ressalvas) | release `overflow-checks=false`; `M≤48` sem gate |
| 3 | Performance/cache | ATENÇÃO | ATENÇÃO | 2 writes+2 renames/quadro; sem mmap/io_uring no nsgdb |
| 4 | Concorrência/ciclo de vida | CRÍTICO | ATENÇÃO | S0/state ainda não atômicos entre si; sem fsync/staleness |
| 5 | Segurança/autoridade | CRÍTICO | **ATENÇÃO (mitigado)** | HITL ainda é segredo compartilhado; sem assinatura Ed25519 humana |
| 6 | nsgdb/reconciliação | ATENÇÃO | **ATENÇÃO (melhorado)** | UDP demo não-autenticado; anti-eco ≥2 raízes fora do nsgdb |
| 7 | Fail-closed/observabilidade | CRÍTICO | **ATENÇÃO (mitigado)** | S0 sem stale check; `proactive_agent` parcialmente logado |
| 8 | Testes/gates | ATENÇÃO | ATENÇÃO | NX.1 metal e2e não executado; stubs; matriz de testes defasada |

---

## 2. Achados (resumo com `arquivo:linha`)

### CRÍTICO
- **B-01** allowlist Nix bypass: `#` dentro de `''…''` em `nix_ring_gate.py:314-334`; RHS arbitrário (`:423-604`). PoC executado: `ok=True` com `systemd.services.pwn` oculto.
- **B-02** helper root não revalidava allowlist; request files sem MAC; fase-1 root antes do veredito (`nix/modules/cortex-nix-ring.nix:117-174`, `$DATA` 0770 root:nosd).
- **B-03** rollback não autenticado, repetível, emitido em denial (`nix_ring_gate.py:990-1019`, `cortex-nix-ring.nix:233-261`).
- **B-04** `nix-apply.lock` symlink → truncamento root (`cortex-nix-ring.nix:126`).
- **B-05** `twoPhase=false` desligava AETHER/HITL/MAC e fazia switch direto (`:168-174,219-224`).
- **B-07** S0 (80 B) e GovernorState (32 B) não atômicos entre si; `cert_digest` não verificado; sem staleness (`state_bridge.rs:241-249,342-348`, `system0.py:433-491`).
- **B-08** `FLAG_DEGRADED_LOCKED` consumido, nunca produzido (`aether_governor.rs:356`, `aether_daemon.rs:751`, `agent/degradation.rs`).
- **B-09** `/v1/aether/verdict` confiava em `degraded` do cliente (`api/mod.rs:2617-2618`); `AetherVerdictClient` descartava `result.ok` (`system0_gates.py:317-344`).
- **B-10** `nsgdb/doctrine` remoto aceito — PoC executado: `merge_remote_trusted(...)->Ok(Applied)`, payload `"PWNED"` (`neural-sgdb/src/sgdb.rs:6848-6970,7630`).
- **B-12** gate default `shadow` liberava efeito negado (`system0_gates.py:355,432-439`).

### ALTO
- **B-06** replay do confirm (`ts` fora do MAC, sem nonce/single-use, `ts` futuro aceito).
- **B-11** `UdpTransport` do CRDT não-autenticado (`neural-sgdb/src/crdt.rs:772-834`).
- **B-13** S0 forjado com CRC válido: `niche_role=3`/`reserved[72]=0xFF` aceitos pelo consumidor (`contracts.py:67-110`).
- **B-14** código morto enganoso: `nix-build-vm.request`, `NOSD_NIX_REQUIRE_HITL`, `generation=`, `target=`.
- Sem seccomp na NiX-AIOS; Landlock opcional e ausente nos helpers root; helpers root sem sandbox.
- `authority=255` é segredo compartilhado (`x-aether-hitl`), `receipt_mac` HMAC — não assinatura pública; `api/mod.rs:104` diz 200 e `capgate.rs:41` diz 255.
- `overflow-checks=false` no release (`Cargo.toml:254`), compensado por `release-checks` semanal.
- `proactive_agent.py` engolia 3 exceções relevantes.

### Correções de premissa do prompt (honesty check)
- Escada real: `0/96/120/128/200/255`; **não existe `60`** (`capgate.rs:33-41`).
- `wasmi 0.40.0` está na **NiX-AIOS `nos-wasm`** (256 KiB / 100k fuel / `aios_ai.infer` stub); OpenJarvis usa Docker/Podman (`sandbox/runner.py:29-59`).
- `--multicast-port` **já existe** (`aether_daemon.rs:954-960`); a audit doc dizia o contrário.
- UDP real: `239.255.42.99:7777`, pacote **40 B** (`kuramoto_field.rs:52,94`); sem `7779`/72 B.
- ADRs 0052/0076/0088/0110 inexistentes; NiX-AIOS tem `docs/adr-addenda/0118-*`, `0091`, `0128`; AETHER tem `ADR-001..013`.
- `SleepCycle`, `TELEPHONY_MAX_INBOUND`, anti-eco ≥2 raízes, `remember_system`, `NoProto`, mmap/HugePages/io_uring, feromônio: **UNWIRED** no checkout auditado. `half_life_ms` é `e^{-1}`, não meia-vida.

---

## 3. CVEs verificados online (30/11/2026)

| Dependência | Fixada | Advisory | Veredito |
|---|---|---|---|
| wasmi (NiX-AIOS) | 0.40.0 | CVE-2025-66627 (afeta 0.41.0–1.0.0) | não afetada |
| tokio | AETHER 1.54.1 / OJ 1.51.6 | RUSTSEC-2026-0386 (patched ≥1.51.6/1.53.3) | não afetada; sem `AsyncFd::` |
| memmap2 | 0.9.12 | RUSTSEC-2026-0186 (patched ≥0.9.11) | não afetada; sem uso em `src/` |
| rusqlite/libsqlite3-sys | 0.41.1 / 0.39.1 | RUSTSEC-2026-0459 / CVE-2026-119375 | não afetada (SQLite 3.54.1) |

Fontes: GitHub Security Advisories, RustSec, NVD, crates.io.

---

## 4. Implementação realizada (working trees, sem commits)

| # | Arquivo | Mudança | Verificação |
|---|---|---|---|
| I-01 | `python/jarbas_system0/system0_gates.py` | `AetherVerdictClient.verdict` retorna `None` quando `result.ok=False` (B-09); `System0Gate.mode` default `MODE_ENFORCE` (B-12) | `test_runtime_gates.AetherVerdictFailClosedAuditTest` 2/2 OK |
| I-02 | `python/jarbas_system0/nix_ring_gate.py` | `secrets`; `nonce` no confirm; `ts` futuro recusado (B-06); rollback com `nonce`/`rollback_canonical`/`rollback_mac` HMAC cobrindo todos os campos (B-03); helpers `rollback_canonical_string`/`sign_rollback` + `__all__` | `test_nix_ring_gate` 34/34 OK |
| I-03 | `nix/modules/cortex-nix-ring.nix` | `assertions` proibindo `armRing && !twoPhase`; lock e ledgers root-only em `/run/lock/jarbas-nix`; `validateFragment` (léxidor `''…''` + allowlist) no helper root; `verifyRollback` com HMAC e checagem campo-a-campo; fase-2 rejeita `ts` futuro e recibo replayado; rollback consome nonce; sandbox conservador nas duas units root; `LoadCredential` também no rollback; mensagem do `nosd-nix-rollback-request` corrigida | **não executado**: `nix-instantiate` indisponível neste host Windows |
| I-04 | `nix/modules/ai-managed.nix` | doc漂移 corrigido (`build` não `test`; authority 255) | leitura |
| I-05 | `python/jarbas_system0/tests/test_nix_ring_gate.py` | +2 testes (ts futuro, MAC do rollback) | OK |
| I-06 | `python/jarbas_system0/tests/test_runtime_gates.py` | +2 testes (ok=False, default enforce) | OK |
| I-07 | `AETHER/src/api/mod.rs` | `/v1/aether/verdict` lê `st.degradation` do servidor; cliente pode aumentar cautela, nunca reabrir latch (F17/B-08 parcial) | `cargo check --offline --lib --features api` OK (2 warnings pré-existentes) |
| I-08 | `neural-sgdb/src/sgdb.rs` | rejeição de `nsgdb/doctrine`/key/scope remoto em `sanitize_remote_record` (B-10) | `cargo test --offline --test adversarial remote_doctrine_is_rejected_even_when_trusted` → 1 passed |
| I-09 | `neural-sgdb/tests/adversarial.rs` | + teste de regressão B-10 | OK |
| I-10 | `neural-sgdb/src/crdt.rs` | `TELEPHONY_MAX_INBOUND=256` aplicado ao dreno UDP; + teste | `cargo test --offline --lib telephony_inbound_cap_is_bounded` → 1 passed |
| I-11 | `OpenJarvis/src/openjarvis/agents/proactive_agent.py` | 3 `except …: pass` substituídos por `logger.warning` (F7 parcial) | leitura (suíte OpenJarvis não executada nesta rodada) |

**Total verificado nesta rodada:** 114 testes Python OK; `cargo check` AETHER OK; 2 testes Rust do nsgdb OK.

---

## 5. Pendências honestas (não implementadas)

| Item | Motivo |
|---|---|
| ~~Assinatura Ed25519 humana em `auth=255` + `authority` no helper~~ | **Implementada — vide §8** |
| ~~Frame único 112 B + staleness por idade~~ | **Implementado — vide §8** |
| `fsync`/dir-sync do frame v2 | `rename` cobre escrita parcial; durabilidade contra queda de energia ainda depende do FS |
| Borda em `--profile release-unwind` | `module/aether-service.nix` ainda aponta `target/release` (`panic=abort`); `catch_unwind` da borda continua ineficaz |
| `G-LAW/G-ABD/G-ISO/G-MORPH` em CI de release e NX.1 metal e2e | Host Windows sem NixOS; gates já existem no código mas não foram executados contra metal |
| Evaporação em E-Cores, pinning P/E efetivo, batching `io_uring` | Requer scheduler/host NixOS e validação de Hardware; nsgdb não tem io_uring/mmap |
| `aios_ai.infer` real (hoje stub de política) | Depende de modelo/host de inferência; fora do escopo de segurança imediata |
| `M≤48` do FHRR como gate | Semântica de `M` não verificada (teste existente usa `max_values=64`); endurecer quebraria teste sem evidência |
| Dedupe de schemas Rust↔Python, remoção de `nsgdb-embed` duplicado e da cópia do OpenJarvis | Arquivos tracked/upstream e worktree sujo — exclusão destrutiva não autorizada semvalidação de importadores |
| Matriz de testes auto-gerada; sanitizers ASAN/TSAN/Loom; F8 SQLite-zero restante | Escopo de CI/host; documentado como Onda 3 |

---

## 6. Plano de 3 ondas — status

- **Onda 1 (blindagem):** itens I-01…I-10 + recebimento v2/frame v2 (§8) implementados. Restam `fsync`/metal e2e.
- **Onda 2 (fiação/hot-path):** latch no `/verdict` implementado (I-07); telepathy cap (I-10); demais itens dependem de metal.
- **Onda 3 (minimalismo/gates):** I-11 (menos erro silencioso) e doc drift (I-04); dedupe/sanitizers/matriz pendentes.

---

## 7. Como reproduzir

```powershell
# Python (JARBAS)
$env:PYTHONDONTWRITEBYTECODE="1"
python -m unittest discover -s python/jarbas_system0/tests -v

# Rust (AETHER)
cargo check --offline --lib --features api

# Rust (neural-sgdb)
$env:CARGO_TARGET_DIR="<temp>\nsgdb-target-audit"
cargo test --offline --test adversarial remote_doctrine_is_rejected_even_when_trusted
cargo test --offline --lib telephony_inbound_cap_is_bounded
```

---

## 8. Continuação aprovada — itens 1 e 2 (quebra de protocolo controlada)

### 8.1 Recibo `aether.receipt/2` com assinatura Ed25519

- **AETHER `src/api/mod.rs`**: `receipt_v2()` assina o canônico de 10 campos
  `aether.receipt/2|<tick>|<posture>|<cert>|<artifact>|<verdict>|<effect_allowed>|<authority>|<ts>|<nonce>`
  com **chave privada humana separada** (PEM em `AETHER_HITL_SIGNING_KEY`) via
  `openssl pkeyutl -sign -rawin`. Resposta passa a trazer `receipt_schema`,
  `receipt_canonical` e `receipt_sig`; `receipt_mac` v1 permanece para
  compatibilidade. `/v1/aether/verdict` também passou a ler o `DegradationLatch`
  do servidor (cliente só pode aumentar cautela).
- **JARBAS `nix_ring_gate.py`**: `verify_receipt_v2_bindings` exige `authority=255`
  e que o canônico ecoado case com `tick/posture/cert/artifact/verdict/effect_allowed`;
  `verify_receipt_signature` usa `openssl pkeyutl -verify -rawin -pubin` com
  `AETHER_HITL_PUBLIC_KEY`; `receipt_canonical_v1_string` mantém o HMAC antigo.
  `confirm_switch` grava `receipt_canonical_v1`, `receipt_schema`, `receipt_sig` e `posture`.
- **Helper root `nix/modules/cortex-nix-ring.nix`**: `verifyReceipt` agora exige a
  assinatura Ed25519 quando o recibo é v2 (chave pública root-only via nova opção
  `receiptPublicKeyFile` + `LoadCredential nix-receipt-pub`), verifica `authority=255`,
  `ts` fresco (`≤600 s`, não futuro) e coerência com `verdict`/`effect_allowed`.
  `--profile release-unwind` continua recomendado na borda.
- **Prova local no WSL/NixOS:** `openssl genpkey -algorithm ED25519` →
  `pkeyutl -sign -rawin` → `pkeyutl -verify -rawin -pubin` → **Signature Verified Successfully**.

### 8.2 Frame `AEAF` v2 de 112 B (compatibilidade v1)

- **AETHER `src/platform/state_bridge.rs`**: `FrameV2Bridge` grava
  `aether_frame.bin` = `S0 v1 (80 B)` + `GovernorState v1 (32 B)` num **único**
  `write tmp + rename`; o magic vira `AEAF`, os CRCs são recalculados e os 4 bytes
  reservados do estado carregam `tick & 0xFFFFFFFF`. `decode()` exige que as duas
  metades sejam do mesmo tick. `AETHER_FRAME_V2=0` desliga; v1 continua publicado.
- **AETHER `src/bin/aether_governor.rs`**: publica o frame v2 a cada ciclo, junto
  dos frames v1.
- **JARBAS `contracts.py`/`system0.py`**: `unpack_frame_v2`, `decode_frame_v2` e
  `System0Reader(frame_path=..., max_age_s=2.0)` preferem o frame v2; frame v2
  corrompido **não** faz fallback silencioso para v1; `mtime` antigo = `stale` →
  `admission="quarantine"`. `JARBAS_S0_MAX_AGE_S=0` desliga (legado).
- **Correção adjacente:** `aether_decision::s0_consumer::admit(Some(OlderTick))`
  agora retorna `Quarantine` (antes podia retornar `Allow`); `_normalize_mode`
  inválido cai em `enforce`, não em `shadow`.

### 8.3 Validação

| Comando | Resultado |
|---|---|
| `python -m unittest discover -s python/jarbas_system0/tests` | **118 OK** |
| `cargo test --offline --workspace --lib` (AETHER) | **295 OK** |
| `cargo test --offline -p aether_decision --lib reconcile_sem_lww` | **1 OK** |
| `cargo test --offline --test adversarial remote_doctrine_is_rejected_even_when_trusted` (nsgdb) | **1 OK** |
| `cargo test --offline --lib telephony_inbound_cap_is_bounded` (nsgdb) | **1 OK** |
| `wsl -d NixOS -- nix-instantiate --parse nix/modules/cortex-nix-ring.nix` | **exit 0** (encontrou e corrigiu `''` dentro de string indentada) |
| `wsl -d NixOS -- nix-instantiate --parse nix/modules/ai-managed.nix` | **exit 0** |
| `wsl -d NixOS -- nix-instantiate --parse module/aether-service.nix` | **exit 0** |
| `py_compile` dos 3 scripts Python embutidos + `bash -n` nos 2 scripts shell | **OK** |
| PoC B-01 (`''a#b''` + `systemd.services.pwn`) contra `validateFragment` extraído | **rejeitado** (`exit 5`, `denied token in staging: systemd.services`) |
| Assinatura Ed25519 (openssl do nix store no WSL) | **Signature Verified Successfully** |

### 8.4 Fechamento das três pendências finais

1. **`fsync`:** `FrameV2Bridge::write_now` agora usa `File::create → write_all →
   sync_all → rename` (durabilidade quando `AETHER_S0_DIR` não é tmpfs).
2. **Borda `release-unwind`:** `module/aether-service.nix` passou a apontar
   `target/release-unwind/aether-api` (`panic=unwind`), enquanto o núcleo T0
   permanece em `panic=abort`.
3. **Replay intra-janela:** `verifyReceipt` da Fase 2 registra o `nonce` do
   recibo v2 em `$DATA/used-nonces` (root-owned, validado contra symlink/owner),
   com poda das entradas fora da janela de 600 s. O ledger root-only
   `/run/lock/jarbas-nix/used-receipts` continua como segunda barreira.

### 8.5 Smoke vivo (Ed25519 + AEAF v2)

Processos temporários `aether-governor --headless --no-lan` e
`aether-api --addr 127.0.0.1:8100` (sem `--token`, com `AETHER_HITL_TOKEN`,
`AETHER_HITL_SIGNING_KEY` e o shim `openssl`), chaves Ed25519 geradas no WSL:

- **[1]** `System0Reader` leu `aether_frame.bin` de **112 B** `AEAF` (tick coerente,
  ambos os CRCs) → `admission=allow`, `source=.../aether_frame.bin`. ✅
- **[2]/[3]** `nix-propose` + `confirm_switch` contra o `/v1/aether/verdict` vivo:
  resposta `schema=aether.verdict/1`, `authority=255`,
  `receipt_schema=aether.receipt/2`, `receipt_sig` presente; verificação Ed25519
  positiva no Python (5ª tentativa por rotação de `cert_digest` a cada 250 ms). ✅
- **[4]** `verifyReceipt` extraído do módulo Nix aceitou o recibo (HMAC v1 +
  Ed25519 v2) e devolveu `artifact == verdict_digest`. ✅
- **[5]** nonce one-time: 1º consumo OK, 2º recusado (`exit 3`). ✅
- **[6]** adulteração de 1 byte em `receipt_canonical` → recusado. ✅

Processos encerrados; diretórios temporários removidos.

**Nota honesta sobre stdin:** o OpenSSL da borda recebe o canônico por um
arquivo `0600` em diretório `0700` — só o **caminho** vai para `argv`, nunca o
texto assinado. A tentativa de `-in /proc/self/fd/0` falhou neste host porque o
WSL não expõe o pipe ao OpenSSL (`Permission denied`); em Linux nativo o
comando permanece igual e o arquivo temporário é removido após o uso.

**Ainda não verificado:** `nixos-rebuild build-vm/build/switch` em metal (host
Windows / sem systemd).

### 8.6 Correção de honestidade: soberania assimétrica é parcial

O recibo **v2** é Ed25519 com chave privada fora do anel de execução, mas
`receipt_mac` (HMAC v1) **continua sendo emitido e verificado** para manter
compatibilidade com consumidores antigos. Portanto o helper root ainda carrega
`nix-receipt` (segredo HMAC) além de `nix-receipt-pub`. A assimetria completa
ocorre somente quando `receipt_mac` v1 for descontinuado e o helper passar a
exigir exclusivamente `receipt_sig` — decisão de migração a ser tomada com os
consumidores (`system0_gates`, `jarbas_socket_bridge`, `aether-decision`).

### 8.7 Checklist para bancada metal (NixOS)

1. Compilar a borda com unwind:
   ```bash
   cargo build --profile release-unwind --features api --bin aether-api
   ```
2. Provisionar a chave pública root-only (`0400`, `root:root`) apontada por
   `services.jarbasCortexRing.receiptPublicKeyFile` e validar sem ativar o host:
   ```bash
   sudo nixos-rebuild build-vm --flake .#jarvis-live
   ```
3. Após subir a VM ou a unidade, conferir a injeção de credencial:
   ```bash
   systemctl show nosd-nix-apply.service -p LoadCredential -p ExecStart
   ```

Nota operacional: no smoke vivo o veredito foi aceito na 5ª tentativa porque
`cert_digest` rotaciona a cada 250 ms e a borda só registra a janela
`CERT_WINDOW=16` quando recebe um POST. Em produção, reler o frame `AEAF`
imediatamente antes do POST (ou repetir uma vez em `stale_or_unknown_cert`)
evita o falso-negativo na primeira chamada.
