# `scripts/` — inventário do laboratório

Este diretório **não** é uma API: é o registro executável do que foi medido nas
fases 0–8 (instalação do NixOS-WSL, triagem de import/9p, benchmarks do
`neural-sgdb`, ciclos do organismo, depuração do AETHER). Os números da prosa
de `docs/` só são reproduzíveis enquanto estes arquivos existirem, então a
regra é: **não apagar sem substituto** e não promover nada daqui a produção.

## Classificação

| Grupo | Exemplos | Estado | Regra |
|---|---|---|---|
| `f0-*` (4) | `f0-install-nixos.ps1`, `f0-enable-wsl.ps1`, `f0-check.ps1`, `f0-features.log` | histórico (PowerShell, host Windows) | manter; é o registro do bootstrap do WSL |
| `f1-*` (21) | `f1-triage.sh`, `f1-importtime.sh`, `f1-venv-ext4.sh`, `f1-fix-crlf.sh` | histórico (medições de import/9p) | manter; citados em `docs/MEMORIA-*` |
| `f2-*` (19) | `f2-9p-bench.sh`, `f2-gate.sh`, `f2-mcp-smoke.py` | histórico (baseline do sgdb) | manter |
| `f3-*` (35) | `f3-*.sh` | histórico (bench do sgdb) | manter |
| `f4-*` (9) | `f4-*.sh` | histórico | manter |
| `f5-*`, `f6-*` (6) | `f5-cycle.sh`, `f5-metrics.py`, `f6-cycle.sh` | histórico (ciclo do organismo) | manter |
| `f7-*` (24) | `f7-*.sh` | histórico (GPU/live USB) | manter |
| `f8-*` (7) | `f8-auto-demo.sh`, `f8-survey.sh` | histórico (demo do AETHER) | manter |
| `nixos-*` (2) | `nixos-install-jarbas.sh`, `nixos-*.sh` | **operacional** no host | revisar antes de rodar como root |
| `nx-ring.py` | shim de CLI | **operacional** (deprecado) | delega a `python -m jarbas_system0.nix_ring_gate` |
| `jarbas_socket_bridge.py` | CLI da ponte | **operacional** | usa `jarbas_system0.contracts` |
| `jarvis-live.iso-link` | symlink para `/nix/store` | **quebrado no Windows** | não é lido por código; `git diff` falha (erro 1920) — usar paths explícitos |
| `final-*`, `jarvis-*`, `jarbas-*` | diversos | histórico | manter |

## O que é produção (fora daqui)

- Anel NX.1: `nix/modules/cortex-nix-ring.nix` + `python/jarbas_system0/nix_ring_gate.py`.
- Gate AETHER: `python/jarbas_system0/system0_gates.py`.
- Contrato binário: `python/jarbas_system0/contracts.py`.
- Módulos NixOS: `module/*.nix` e `nix/modules/*.nix`.

Se um script daqui virar dependência de produção, ele sai de `scripts/` e
ganha teste — não o contrário.
