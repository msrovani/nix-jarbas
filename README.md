# JARBAS — Plano e implementação

**Simbiose:** NixOS (corpo) ⟷ OpenJarvis (córtex) ⟷ neural-sgdb (hipocampo) ⟷ AETHER (cerebelo).

O plano completo está em [`PLANO-JARBAS.md`](PLANO-JARBAS.md).

## Estado das fases

| Fase | Descrição | Status |
|---|---|---|
| **0** | NixOS no WSL2 + flake base (`ollama-cpu`) | ✅ **CONCLUÍDA 2026-11-24** — `f0-check` 6/6 |
| **1** | Clone OpenJarvis + patches XDG/`OPENJARVIS_HOME` + units systemd | ✅ **CONCLUÍDA 2026-11-24** — pytest CI-equivalente **0 falhas / 9991 passed** · backend :8000 + frontend :5173 sob systemd hardened · estado 100% via `OPENJARVIS_HOME=/var/lib/jarbas` (empacotamento: venv uv em ext4; derivação uv2nix → Fase 8) |
| **2** | nsgdb adapter único (memory+traces+scheduler), SQLite zero | ✅ **CONCLUÍDA 2026-11-24** — **14/14 gates** (fato→supersede→recall) · 2 bugs do servidor nsgdb corrigidos (probe scope, CAS) · backend interno **não-SQLite** verificado · organismo rodando com `Memory/Scheduler: active` no nsgdb · `qwen3:0.6b` puxado |
| **3** | AETHER RouterPolicy + circuit-breaker | ✅ **CONCLUÍDA 2026-11-24** — loop I3 **fechado no organismo vivo**: fato→**act com 0 tokens de LLM**; fora de escopo→abstain→fallback; breaker 3 falhas→cooldown, 2 ciclos→kill-criteria · **#1332** resolvida via executor (fast path Rust desativado) · **48 gates verdes** · 3 fixes upstream (AETHER `3143c2c`, nsgdb `e4e097f`) |
| **4** | Issues → gates + `recall(path=*)` por arquivo | ✅ **CONCLUÍDA 2026-11-24** — **13/13 anticorpos verdes** (59 passed) · 3 correções no clone (#1173 LoopGuard, #1088 flat shape, #1172 authHeaders desktop) · **I2 vivo**: `f4-gate.sh <arquivo>` injeta a regra via `recall(path=)` e roda o gate |
| **5** | Auto-melhoria (quarentena → `flake check` + gates → geração) | ✅ **CONCLUÍDA 2026-11-25** — CICLO `cycle-f5-20261125`: gates 59 passed · organismo saudável · melhoria real (modelo `qwen3:0.6b` disponível) |
| **6** | Doutrina L4 + `commit_run` + health/tensions | ✅ **CONCLUÍDA** — `docs/L4-SEM_PESOS.md` (ADR sem pesos) · `commit_run` F5-retro + `f6-cycle.sh` · health/tensions/staleness no fluxo · constituição recuperável via `recall(scope=jarbas)` |
| **7** | Live USB 32 GB com GPU no first-boot | ✅ **CONCLUÍDA** — `nixosConfigurations.jarvis-live` (ISO `iso` via nixos-generators) · zram · `jarbas-f7-profile` primeiro-boot GPU/CPU · degradado · gate tok/s · veja §15 |
| **8** | Auditoria hash-chain + telemetria JSONL → SQLite zero | ✅ **FASE-8 V2 CONCLUÍDA 2026-11-26** — v1: auditoria → **journal append-only JSONL + Merkle** (18/18) + nsgdb canônico (59 gates) · v2: **telemetria JSONL-particionada completa** (store+aggregator sem sqlite3, `jsonl.py`, metrics endpoint, 306+328 verdes, regressão zero 10010 passed) · grep 270→**113 menções/27 arquivos** classificados em `docs/F8-SQLITE-ZERO.md` (v3 = scrub C/B restante documentado) |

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

## Decisões-chave (detalhes no plano)

- **SQLite → zero** no OpenJarvis (nsgdb + journal hash-chain + JSONL)
- **GPU só no live USB** — WSL2 é dev CPU-only (elimina o elo fraco CUDA/WSL2)
- **GRPO fora por ADR-002** — pesos aprendíveis são textuais (prompts, skills, θ, config Nix)
- **AETHER = roteamento** com circuit-breaker vs baseline; kill-criteria: 2 ciclos vermelhos → remove
- **Quarentena LLM**: fatos exigem 2 fontes; ações no SO exigem só `nix flake check` + gates
