# Smoke E2E em QEMU — 2026-12-01 (1º boot + mutação + reboot + 2º boot)

## Resultado: 8/15 verdes, 1 amarelo, 6 vermelhos (causa raiz única: closure Nix)

Ambiente: WSL NixOS (`/dev/kvm` disponível), flake temporário em
`/tmp/jarbas-qemu-src` (cópia sem `.git`/`.gitignore`), disco persistente
`nix-aether-jarbas.qcow2` (581 MB), 4096 MB RAM, 2 cores, SSH porta 2222.

---

## Gates verdes (8)

| # | Gate | Evidência |
|---|---|---|
| 1 | NixOS boot + root autologin | `root@nixos:~#` no tty1 (GTK) e ttyS0 (serial) |
| 2 | `qemu-hitl-bootstrap` | `active` — 4 segredos HITL em `/run/secrets/` (`0400 root:root`) |
| 3 | Frame AEAF v2 (112 B) | `aether-governor` publica `/dev/shm/aether_frame.bin`, magic `41 45 41 46`, tick monotônico |
| 4 | `aether-api` v0.6.8 healthy | `GET /health` → `{"status":"ok","engine":"aether","version":"0.6.8","sgdb":"on","agent":true}` |
| 5 | Verdict `Act` (HITL) | `effect_allowed=True, authority=255, receipt_schema=aether.receipt/2, receipt_sig=Ed25519, receipt_mac=HMAC` |
| 6 | Anel NX.1 fase-1 | Helper copiou staging → `/etc/nixos/ai-managed.nix` (kill switch, flock, allowlist, parse OK) |
| 7 | Persistência `/var/lib` | `/var/lib/nosd/` + `/var/lib/jarbas/` + `/etc/nixos/` sobreviveram ao reboot no qcow2 |
| 8 | SSH (porta 2222) | `ssh -p 2222 root@localhost` (senha: qemu-test) |

## Gate amarelo (1)

| # | Gate | Evidência |
|---|---|---|
| 9 | `used-nonces` | Arquivo existe em `/var/lib/nosd/used-nonces` (0 bytes — fase 2 não alcançada pois `nixos-rebuild` falhou no guest) |

## Gates vermelhos (6) — causa raiz única: artefatos fora do `/nix/store`

| # | Gate | Erro | Causa raiz |
|---|---|---|---|
| 10 | `nixos-rebuild` no guest | `nixpkgs/nixos not found in NIX_PATH` | Guest não tem nixpkgs no NIX_PATH; `/nix/store` é virtiofs ro |
| 11 | `jarvis-backend` | crash-loop (`start-limit-hit`) | OpenJarvis não empacotado como derivação Nix na VM |
| 12 | `jarvis-frontend` | crash-loop (`start-limit-hit`) | Vite/Node não no closure; `frontendDir` inexistente |
| 13 | GUI porta 5173 | HTTP `000` | Frontend não está rodando |
| 14 | API porta 8000 | HTTP `000` | Backend não está rodando |
| 15 | Fase 2 do anel | Não alcançada | Depende do gate 10 (`nixos-rebuild`) |

## Log serial — trechos-chave

### Boot 1: Helper fase-1
```
nosd-nix-ring[1130]: copied /var/lib/nosd/staging-ai-managed.nix -> /etc/nixos/ai-managed.nix
nosd-nix-ring[1130]: build-vm (pre-switch)
error: file 'nixpkgs/nixos' was not found in the Nix search path
nosd-nix-ring[1130]: FAIL build-vm FAIL - switch abortado
```

### Boot 1: HITL verdict
```
attempt=57 tick=65549 verdict=Act reason=certified
verdict=Act
effect_allowed=True
authority=255
receipt_schema=aether.receipt/2
receipt_sig=9aa4615536e2...  ← Ed25519 presente
receipt_mac=ebdf40f6d766...  ← HMAC v1 também
HITL_ACT_OK
```

### Boot 1: AETHER API health
```
{"status":"ok","engine":"aether","version":"0.6.8","invariants":{"tokens":0,"backprop":0},"sgdb":"on","agent":true}
```

### Boot 2: Persistência
```
cat /var/lib/nosd/persistence-marker.txt → nosd-nonce-marker-1796099345
cat /var/lib/jarbas/persistence-marker.txt → jarbas-config-marker-1796099345
cat /etc/nixos/ai-managed.nix → { lib, ... }: { environment.systemPackages = [ ]; }
readlink -f /run/current-system → /nix/store/rsap0w9...nixos-system-nixos-26.11...
```

## Correções aplicadas durante o smoke (não versionadas — flake temporário)

1. `virtualisation.vmVariant` com bootstrap de segredos + AETHER binaries
2. Port forwards (2222, 5173→15173, 8000→18000, 8100→18100)
3. SSH habilitado com root/password
4. Root autologin via `mkVMOverride`
5. OpenSSL no PATH (`pkgs.openssl`)
6. `nsgdbBin` → `pkgs.bash` (mock placeholder)
7. `ExecStart` como string única (não lista)
