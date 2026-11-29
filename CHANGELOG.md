# JARBAS — Registro de implementação (2026-11-23 → 2026-11-26)

Organismo completo: NixOS (corpo) + OpenJarvis (córtex) + neural-sgdb (hipocampo) + AETHER (cerebelo).

## Fases concluídas (8/8 + model-fit runtime)

| Fase | Data | Entrega | Evidência |
|---|---|---|---|
| 0 | 11-24 | NixOS-WSL 26.05 + flake + ollama-cpu + rollback | f0-check 6/6 |
| 1 | 11-24 | OpenJarvis 9991 testes verdes + backend/frontend systemd + `OPENJARVIS_HOME` | 9991 passed |
| 2 | 11-24 | nsgdb adapter I1 (memory+traces+scheduler) · 2 fixes nsgdb · 14/14 gates | `test_nsgdb_adapter` |
| 3 | 11-24 | AETHER I3 loop fechado: act com **0 tokens** · breaker · `aether-api.service` · #1332 | `test_aether_engine` 11/11 |
| 4 | 11-24 | **13 anticorpos** verdes · I2 `recall(path=)` injeta regra e roda gate · 3 fixes clone | 59 passed |
| 5 | 11-25 | Ciclo auto-melhoria: quarentena→gates→geração→pós-métrica nsgdb | `cycle-f5-20261125` |
| 6 | 11-26 | Doutrina L4 "sem pesos" + `commit_run` F5-retro + health/tensions/era | `f6-cycle.sh` |
| 7 | 11-26 | Live USB ISO 551MB + zram + GPU first-boot (`jarbas-f7-profile`) + degradado | `nix build .#nixosConfigurations.jarvis-live` |
| 8 | 11-26 | **SQLite zero no organismo** · v1: audit hash-chain JSONL · v2: telemetria JSONL-particionada · v3: 5 stores → JSONL | **10011 passed / 0 failed** |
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
| JARBAS | 15 commits (`f0..f8`) | sem remote (novo) |
| OpenJarvis (clone) | 4 commits de patches/gates | github.com/open-jarvis/OpenJarvis (upstream, PRs candidatas) |
| AETHER | `0.6.6` @ `195770c` (`v0.1.12-81-g195770c`, 2026-11-28) | github.com/msrovani/AETHER |
| neural-sgdb | `1.7.5` @ `50b09c0` (`v1.7.2-12-g50b09c0`, 2026-11-28) | github.com/msrovani/neural-sgdb |

> **Atualização 2026-11-29:** referências de versão/HEAD de AETHER e neural-sgdb sincronizadas com os repos locais em `C:\Users\msrov\Documents\AETHER` e `C:\Users\msrov\Documents\neural-sgdb`. As referências históricas a commits específicos (ex.: `3143c2c`, `e4e097f`, `1d6fdf0`) foram mantidas onde descrevem correções feitas naquela fase.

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
