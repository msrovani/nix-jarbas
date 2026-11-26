# Fase 8 — Auditoria hash-chain + telemetria JSONL → SQLite zero (status honesto)

## ✅ Fase-8 v1 ENTREGUE (neste session)

### 1. Auditoria → journal append-only com hash-chain próprio
`src/openjarvis/security/audit.py` reescrito:
- **append-only JSONL** (uma evento por linha, `fsync`); nada é reescrito;
- **hash-chain idêntico**: `row_hash = sha256(prev_hash | timestamp | event_type | findings_json | content_preview | action_taken)`, `prev_hash` linka à anterior, `verify_chain()` replay + primeiro link quebrado;
- **lock cross-processo** + releitura do tail no disco (reuse `_cross_process_lock`): concorrência nunca quebra a chain;
- contrato preservado (`query`, `tail_hash`, `count`, `_migrate_schema` no-op, `close`, EventBus handlers idênticos);
- **18/18 testes** (test_audit + test_merkle_audit);
- db padrão agora `audit.jsonl` (vs `audit.db`).

### 2. memory + traces + scheduler → nsgdb canônico no organismo
Fase 2 (adapter) + organismo ligado (`OPENJARVIS_TRACES_BACKEND=nsgdb`, `OPENJARVIS_SCHEDULER_BACKEND=nsgdb`, `[memory] backend=nsgdb`). DB `/var/lib/jarbas/nsgdb/memory.db` (formato próprio, não-SQLite). **59 gates verdes**.

## ❌ `grep sqlite` NÃO está vazio — status honesto (não escondido)

`grep -riE 'sqlite3|sqlite' src --include=*.py`: **270 menções / 28 arquivos** (era 274/29; `security/audit.py` removido).

### Categorias
- **(A) Leitura de bancos EXTERNOS** — não é estado do OpenJarvis; remover quebraria features:
  `connectors/apple_calendar`, `apple_contacts`, `apple_health`, `apple_notes`, `imessage`, `imessage_daemon`, `tools/apple_calendar`, `tools/db_query`, `tools/knowledge_sql`, `evals/...`
- **(B) Backend OPCIONAL / scratch** — removível como feature, mas testado upstream:
  `tools/storage/sqlite.py` (memory backend escolhível), `tools/storage/knowledge_graph`, `knowledge_graph`, `memory` hybrid local
- **(C) Estado interno ainda SQLite** (não coberto pela Fase 2 nem pela Fase 8 v1):
  `agents/digest_store`, `agents/manager`, `connectors/attachment_store`, `connectors/embedding_store`, `connectors/store`, `connectors/sync_engine`, `learning/optimize/store`, `learning/spec_search/.../session_store`, `server/session_store`, `sessions/session`, `tools/approval_store`, `telemetry/store`, `telemetry/aggregator`
- **(D) SQL removido no traces/scheduler/memory/audit mas código SQLite fica como default/fallback**:
  `traces/store`, `scheduler/store` (nosso clone mantém SQLite default + nsgdb path; organismo = nsgdb)
- **(E) Telemetria → JSONL particionado: IMPLEMENTAÇÃO v2** (abaixo).

## ⏳ Fase-8 v2 (deferido explicitamente, sem esconder)

1. **Telemetria → JSONL particionado**: reescrever `telemetry/store.py` (writes→JSONL dia, `$XDG_STATE_HOME/openjarvis/telemetry/`) + `telemetry/aggregator.py` (queries SQL → agregação Python sobre JSONL) + ~50 testes. Bloco isolado restante.
2. **Scrub (C)**: mover `sessions/approval/agent-manager/learning/...` para nsgdb (ou outra estrutura sem SQLite) + adaptar testes.
3. **Remover (B)** `tools/storage/sqlite.py` como backend + tests.
4. **grep sqlite = vazio** como portão, documentando apenas (A) external-read + (nsgdb).

**Organismo JARBAS hoje: 0 SQLite nas quatro portas de estado (memory/traces/scheduler/audit)** — audit JSONL próprio, resto nsgdb, telemetria... ver v2.

## ✅ Fase-8 v2 ENTREGUE (2026-11-26) — telemetria JSONL-particionada completa

- **`telemetry/jsonl.py`** (novo) — partições diárias em `<db_path>.d/` (`telemetry-YYYYMMDD.jsonl`, `mining-YYYYMMDD.jsonl`), append + fsync, leitura em ordem temporal, `clear_partitions`.
- **`telemetry/store.py`** reescrito — **zero sqlite3**: batched writes → partições diárias; interface idêntica (`record`, `record_mining_stats`, `flush`, `list_recent`, `list_recent_mining_stats`, `subscribe_to_bus`, `close`, `_fetchall` compat); **metadata continua string JSON** (compat); `iter_records()` novo (o aggregator consome).
- **`telemetry/aggregator.py`** reescrito — **zero sqlite3**: `_safe_col`/SQL → agregação Python sobre as partições; mesmos resultados (`ModelStats`, `EngineStats`, `AggregatedStats`, `per_model_stats`, `per_engine_stats`, `top_models`, `summary` com weighted avg, `per_batch_stats`, `export_records`, `record_count`, `clear`).
- **`server/api_routes.py`** — `/metrics` lê as partições (`<db_path>.d`), não o arquivo legado.
- **Testes**: `tests/telemetry/` **306 passed / 1 skipped** + `test_api_routes` 19/19 — 9 testes atualizados aos contratos JSONL (PRAGMA→partições, índice posicional→nome de coluna, leitor separado→aggregator próprio, close no-op idempotente, metadata string-JSON mantido).
- **Regressão zero confirmada**: suíte completa **10010 passed** (após ajustar `test_ask_e2e` ao contrato de partições).
- **grep**: `telemetry/` = **0 arquivos com sqlite3**; total geral **270 → 113 menções** (27 arquivos).

## ⏳ Fase-8 v3 (o que resta do scrub — explícito)

- **(C)** ainda SQLite: `sessions/session`, `server/session_store`, `tools/approval_store`, `agents/manager`, `agents/digest_store`, `learning/optimize/store`, `learning/spec_search/.../session_store`, `connectors/{store,embedding_store,attachment_store,sync_engine}` (~10 arquivos de estado interno) → mover para nsgdb/JSONL + adaptar testes.
- **(B)** `tools/storage/sqlite.py` (memory backend opcional) + `knowledge_graph` — remover ou reempacotar.
- **(A)** leitores de bancos EXTERNOS (Apple/macOS, `db_query`, `knowledge_sql`, evals) — **permanecem por design** (não são estado do OpenJarvis).
- **(D)** fallbacks SQLite de traces/scheduler no clone upstream — o organismo roda nsgdb; remoção do fallback = PR upstream.

**grep atual (pós-v2): 113 menções / 27 arquivos** (era 270/28 no início da Fase 8; audit + telemetry já fora).

## Correções upstream honestas desta sessão (Fases 6→8)
- nsgdb `e4e097f`, `1d6fdf0`; AETHER `3143c2c`; OpenJarvis clone `5ae615b` + F8 audit.
