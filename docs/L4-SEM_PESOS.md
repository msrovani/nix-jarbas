# Doutrina L4 — organismos sem pesos (ADR JARBAS Fase 6)

## Premissa

O organismo melhora nos campos onde a governância de um agente vive — não
treinamos pesos em volta dele. Formulamos as regras de aprendizado têm textos,
regras numéricas próprias (θ EXP3/LinUCB) e configuração declarativa, e
garantimos audit via gates (anticorpos F4–5 + commit_run F5+). Treino de
pesos de NN continua bloqueado (ADR-002 do AETHER, mesma vibração:
não injeta funcionalidade misteriosa deixando de ser diffável/rollbackável).

## Os três campos executáveis

| Campo | O que aprende | Onde mora |
|---|---|---|
| **TEXTO** (prompts, skills, ferramentas, prompts) | Edições de texto — documentadas | Repo checkout (`/mnt/c/...`), audit via gates F4–5 (anticorpos, triggers I2) |
| **θ EXP3/LinUCB** | Pesos de roteamento (probe per expert) — contadores numéricos internos do organismo | Memória do nsgdb (entidade `aether/router/theta`) |
| **CONFIG Nix** | Valores declarativos — `nixos-rebuild` gera geração Nix/tag | `module/*.nix`, plano, configs |

## Règle L4 (ADR-0010) — end of atomic task → `commit_run`

A Fase 5 executa o ciclo F5 (`scripts/f5-cycle.sh`):
1. **Quarentena** — anti-patterns lidos do nsgdb (scope `jarbas`)
2. **Gates** — 59 passed / 2 skipped (anticorpos + adapter + shell_exec + aether)
3. **Organismo** — aether-api (sgdb:on) + jarvis-backend (health ok)
4. **Melhoria real** — aplicada sem texto; observável no restart/conta número
5. **Pós-métrica** — `curate(op=commit_run, scope_run=jarbas-F5-retro)`

## F6 — ciclo de cura em saúde (`scripts/f6-cycle.sh`)

1. Execute F5 (above) — F5 retroativo.
2. **health/staleness/era** — `curate` health via `health(view=...)`
   (tensions: alta = manual review; staleness: expire_ttl/decay/forget).
3. `commit_run` (rodar F6, séculos 4).
4. Rollback via geração Nix de mantêncas reconstruções.

## Documentação (docs/)

- `docs/L4-SEM_PESOS.md` — este documento (ADR de sem pesos).
