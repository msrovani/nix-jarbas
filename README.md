# JARBAS — Plano e implementação

**Simbiose:** NixOS (corpo) ⟷ OpenJarvis (córtex) ⟷ neural-sgdb (hipocampo) ⟷ AETHER (cerebelo).

O plano completo está em [`PLANO-JARBAS.md`](PLANO-JARBAS.md).

## Estado das fases

| Fase | Descrição | Status |
|---|---|---|
| **0** | NixOS no WSL2 + flake base (`ollama-cpu`) | ✅ **CONCLUÍDA 2026-11-24** — `f0-check` 6/6 |
| **1** | Clone OpenJarvis + patches XDG/`OPENJARVIS_HOME` + units systemd | ✅ **CONCLUÍDA 2026-11-24** — pytest CI-equivalente **0 falhas** (marco da Fase 1: 9991 passed; baseline real verificado 2026-11-27: **10019 passed / 117 skipped**) · backend :8000 + frontend :5173 sob systemd hardened · estado 100% via `OPENJARVIS_HOME=/var/lib/jarbas` (empacotamento: venv uv em ext4; derivação uv2nix → Fase 8) |
| **2** | nsgdb adapter único (memory+traces+scheduler), SQLite zero **nas 3 portas** (scrub total parcial — veja Fase 8) | ✅ **CONCLUÍDA 2026-11-24** — **14/14 gates** (fato→supersede→recall) · 2 bugs do servidor nsgdb corrigidos (probe scope, CAS) · backend interno **não-SQLite** verificado · organismo rodando com `Memory/Scheduler: active` no nsgdb · `qwen3:0.6b` puxado |
| **3** | AETHER RouterPolicy + circuit-breaker | ✅ **CONCLUÍDA 2026-11-24** — loop I3 **fechado no organismo vivo**: fato→**act com 0 tokens de LLM**; fora de escopo→abstain→fallback; breaker 3 falhas→cooldown, 2 ciclos→kill-criteria · **#1332** resolvida via executor (fast path Rust desativado) · **48 gates verdes** · 3 fixes upstream (AETHER `3143c2c`, nsgdb `e4e097f`) |
| **4** | Issues → gates + `recall(path=*)` por arquivo | ✅ **CONCLUÍDA 2026-11-24** — **13/13 anticorpos verdes** (59 passed) · 3 correções no clone (#1173 LoopGuard, #1088 flat shape, #1172 authHeaders desktop) · **I2 vivo**: `f4-gate.sh <arquivo>` injeta a regra via `recall(path=)` e roda o gate |
| **5** | Auto-melhoria (quarentena → `flake check` + gates → geração) | ✅ **CONCLUÍDA 2026-11-25** — CICLO `cycle-f5-20261125`: gates 59 passed · organismo saudável · melhoria real (modelo `qwen3:0.6b` disponível) |
| **6** | Doutrina L4 + `commit_run` + health/tensions | ✅ **CONCLUÍDA** — `docs/L4-SEM_PESOS.md` (ADR sem pesos) · `commit_run` F5-retro + `f6-cycle.sh` · health/tensions/staleness no fluxo · constituição recuperável via `recall(scope=jarbas)` |
| **7** | Live USB 32 GB com GPU no first-boot | ✅ **CONCLUÍDA** — `nixosConfigurations.jarvis-live` (ISO `iso` via nixos-generators) · zram · `jarbas-f7-profile` primeiro-boot GPU/CPU · degradado · gate tok/s · veja §15 |
| **8** | Auditoria hash-chain + telemetria JSONL → SQLite zero (**parcial**) | 🟡 **V3-PARTE-1 CONCLUÍDA 2026-11-26; scrub C incompleto** — v1: auditoria → **journal append-only JSONL + Merkle** (18/18) + nsgdb canônico · v2: **telemetria JSONL-particionada** (store+aggregator sem sqlite3) · v3-parte1: 5 stores internos → JSONL · **restam ~10 arquivos de estado interno em SQLite** (~2.700 linhas de SQL complexo: `agents/manager`, `connectors/{store,embedding_store,sync_engine}`, `learning/optimize/store`, `spec_search/session_store`) — inventário honesto em `docs/F8-SQLITE-ZERO.md:51-78`. Baseline real 2026-11-27: suíte **10019 passed / 117 skipped**; gates **59 passed / 2 skipped** via `nix develop`. |

## Estrutura

```
JARBAS/
├── PLANO-JARBAS.md          # plano completo (constituição, interfaces, fases, riscos)
├── flake.nix                # devShell CPU + nixosModules.jarbas (services.ollama)
├── module/
│   ├── configuration.nix    # config do NixOS-WSL (imports os módulos do organismo)
│   ├── organismo.nix        # ollama + estado /var/lib/jarbas (tmpfiles)
│   └── services.nix         # jarvis-backend + jarvis-frontend (systemd, hardened)
├── OpenJarvis/              # clone do upstream (ignorado pelo git — patches no PLANO §10)
├── nix/modules/            # NX.1 two-phase (request files + gate AETHER) — opt-in, off por default
├── python/jarbas_system0/  # system0 (S0/gates) + nix_ring_gate + runtime_bridge — 70 testes
├── .envrc                   # use nix (direnv)
└── scripts/                 # f0-*/f1-* (automação das fases)
```

## Início rápido (Fase 0)

```powershell
# 1. Já executado: features WSL habilitadas (reboot necessário)
# 2. Após reboot:
.\scripts\f0-install-nixos.ps1
# 3. Validar:
.\scripts\f0-check.ps1
# 4. Entrar no devshell (dentro do NixOS):
wsl -d NixOS
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop
```

O devshell fornece **Node 24** (`nodejs_24`, npm ≥11.19) — não Node 22. O texto
`node22` no banner de boas-vindas do devshell (`flake.nix:68`) está desatualizado;
a correção do banner ficou pendente porque `flake.nix` está fora do escopo desta
rodada (ver `docs/STATUS-IMPLEMENTACAO.md`).

## NX.1 — autoridade única do anel declarativo

O anel que reescreve `/etc/nixos/ai-managed.nix` tem **uma** implementação:

| Papel | Arquivo |
|---|---|
| consumidor privilegiado (único) | `nix/modules/cortex-nix-ring.nix` — define `nosd-nix-apply`, `nosd-nix-rollback` e os watchers `systemd.path` de `/var/lib/nosd/nix-{apply,confirm,rollback}.request` |
| produtor único dos request files | `python/jarbas_system0/nix_ring_gate.py` — `propose_and_stage()`, `confirm_switch()`, `request_rollback()`, CLI `python -m jarbas_system0.nix_ring_gate` |
| superfície gerenciada | `nix/modules/ai-managed.nix` (seed; no host vale `/etc/nixos/ai-managed.nix`) |
| re-export de compatibilidade | `module/cortex-nix-ring.nix` — só `imports` do módulo canônico (dois layouts: checkout e `/etc/nixos/`) |
| shim de CLI deprecado | `scripts/nx-ring.py` — traduz argv e delega ao gate; sem validação/staging próprios |

Fluxo `G3.2`: `staging` → `nix-apply.request` → `build-vm` → `nixos-rebuild build`
(Fase 1 sem ativação — nenhum `activationScript` roda antes do veredito)
→ **veredito AETHER** (`POST /v1/aether/verdict` com `x-aether-hitl`,
`authority: 255`, `verdict_digest == sha256(ai-managed.nix)`) → `nix-confirm.request`
(TTL 600 s) → `nixos-rebuild switch`. Nada disso roda sem `armRing = true`.

Desenho e matriz fail-closed: `docs/NX1-TWO-PHASE-AETHER.md`.

Camada de auto-aprendizado sobre o anel (OPAR): indexador `options.json → nsgdb`
(`python/jarbas_system0/nix_knowledge_indexer.py`), loop de síntese com
auto-correção (`python/jarbas_system0/nix_self_repair_loop.py`), semente de
receitas de hardware (`python/jarbas_system0/device_recipes.py`) e o contrato
de memória com autoridade 96/200 (`python/jarbas_system0/nix_memory.py`) —
desenho completo em `docs/OPAR-NIX-SELF-LEARNING.md`.

Ponte viva (postura em tempo real, retenção em `DeepFocus` e cards HITL
`propose → approve → confirm`): `python/jarbas_system0/runtime_bridge.py` +
subcomandos `status`/`watch`/`nix-propose`/`nix-approve`/`nix-reject` de
`scripts/jarbas_socket_bridge.py` — desenho e evidência em
`docs/RUNTIME-BRIDGE.md`.

## Decisões-chave (detalhes no plano)

- **SQLite → zero** no OpenJarvis (nsgdb + journal hash-chain + JSONL)
- **GPU só no live USB** — WSL2 é dev CPU-only (elimina o elo fraco CUDA/WSL2)
- **GRPO fora por ADR-002** — pesos aprendíveis são textuais (prompts, skills, θ, config Nix)
- **AETHER = roteamento** com circuit-breaker vs baseline; kill-criteria: 2 ciclos vermelhos → remove
- **Quarentena LLM**: fatos exigem 2 fontes; ações no SO exigem só `nix flake check` + gates
