# JARBAS — Plano e implementação

**Simbiose:** NixOS (corpo) ⟷ OpenJarvis (córtex) ⟷ neural-sgdb (hipocampo) ⟷ AETHER (cerebelo).

O plano completo está em [`PLANO-JARBAS.md`](PLANO-JARBAS.md).

## Estado das fases

| Fase | Descrição | Status |
|---|---|---|
| **0** | NixOS no WSL2 + flake base (`ollama-cpu`) | ✅ **CONCLUÍDA 2026-11-24** — `f0-check` 6/6 |
| 1 | Clone OpenJarvis + uv2nix + patches XDG + systemd | ⬜ |
| 2 | nsgdb adapter único (memory+traces+scheduler), SQLite zero | ⬜ |
| 3 | AETHER RouterPolicy + circuit-breaker | ⬜ |
| 4 | Issues → gates + `recall(path=*)` | ⬜ |
| 5 | Auto-melhoria (quarentena → flake check → geração) | ⬜ |
| 6 | Doutrina L4 + `commit_run` | ⟡ memória nsgdb já ativa (escopo `jarbas`) |
| 7 | Live USB 32 GB com GPU no first-boot | ⬜ |
| 8 | Auditoria hash-chain + telemetria JSONL | ⬜ |

## Estrutura

```
JARBAS/
├── PLANO-JARBAS.md          # plano completo (constituição, interfaces, fases, riscos)
├── flake.nix                # devShell CPU + nixosModules.jarbas (services.ollama)
├── .envrc                   # use nix (direnv)
├── scripts/
│   ├── f0-check.ps1         # valida ambiente (WSL, NixOS, flake, ollama)
│   ├── f0-enable-wsl.ps1    # habilita features WSL (elevado)
│   ├── f0-install-nixos.ps1 # pós-reboot: import nixos.wsl + flake check
│   └── nixos.wsl            # bundle NixOS-WSL 2605.7.2 (baixado)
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
