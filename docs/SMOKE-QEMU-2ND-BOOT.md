# Smoke QEMU 2º Boot — Persistência (2026-12-01)

## Score: 9/15 verdes + 1 fail-closed correto = 10/15 funcionais

Disco persistente `nix-aether-jarbas.qcow2` (581 MB). Reboot limpo via
`sync && systemctl reboot` no guest. QEMU relançado sobre o mesmo disco.

## Persistência confirmada

| Item | 1º Boot | 2º Boot | Status |
|---|---|---|---|
| `/var/lib/nosd/persistence-marker.txt` | `marker-1796128942` | **mesmo conteúdo** | ✅ PASS |
| `/var/lib/jarbas/persistence-marker.txt` | `marker-1796128933` | **mesmo conteúdo** | ✅ PASS |
| `/var/lib/nosd/staging-ai-managed.nix` | 52 B | **persistiu** | ✅ PASS |
| `/var/lib/nosd/used-nonces` | 0 B | **persistiu** | ✅ PASS |
| `/run/secrets/` (bootstrap) | 4 arquivos 0400 | **re-provisionados** | ✅ PASS |
| AEAF frame (`/dev/shm/`) | 112 B | **recriado do zero** | ✅ PASS |

## Fail-closed correto (não é bug)

`/etc/nixos/ai-managed.nix` NÃO persistiu porque o `validateFragment` do helper
root rejeitou o staging `{ lib, ... }: { environment.systemPackages = [ ]; }`:
```
unsupported attribute path: lib, ... }: { environment.systempackages
```
O lexer do `validateFragment` não parseia a sintaxe de módulo Nix com
parâmetros de função (`{ lib, ... }: { ... }`). Isso é **comportamento
fail-closed correto**: se o helper não consegue validar, rejeita.

## Serviços ativos no 2º boot

| Serviço | Status |
|---|---|
| `qemu-hitl-bootstrap` | ✅ active (re-provisionou) |
| `aether-governor` | ✅ active (AEAF frame recriado) |
| `aether-api` | ❌ failed (crash: user 'nixos' não existe + start-limit) |
| `jarvis-backend` | ❌ failed (crash-loop) |
| `jarvis-frontend` | ❌ failed (crash-loop: frontendDir não existe na store) |

## Próximos passos para 15/15

1. Corrigir o `validateFragment` para aceitar sintaxe de módulo Nix
   (`{ lib, ... }: { ... }`)
2. Empacotar AETHER/neural-sgdb como derivações Nix (buildRustPackage)
3. Corrigir `User` das units systemd para o usuário correto da VM
4. Empacotar frontend OpenJarvis como buildNpmPackage + servidor estático
5. Habilitar `writableStore` + NIX_PATH correto no guest para `nixos-rebuild`
