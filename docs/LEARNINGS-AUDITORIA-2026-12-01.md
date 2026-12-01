# Lições aprendidas — auditoria de simbiose (2026-11-30 → 2026-12-01) — v1.1

Memória durável da tríade systems/security/minimalismo. Complementa
`docs/AUDITORIA-SIMBIOSE-2026-11-30.md` (relatório completo, scorecard e PoCs).

## 1. Invariantes que valem para sempre

- **Contrato binário é sagrado.** `S0Snapshot v1` = 80 B `AES0`, CRC-32 IEEE
  sobre `[0..76)`; `GovernorState v1` = 32 B, CRC sobre `[0..28)`. `cert_digest`
  vive em `[40..72)` e **não é assinatura**: é SHA-256 do frame de 32 B no
  governor (e da matriz de fase no daemon). `auth_tiers = [96,120,128,200]`.
- **A escada real é `0/96/120/128/200/255`. Não existe `auth=60`.** Nunca auditar
  contra a descrição do prompt sem antes confrontar `core/capgate.rs`.
- **AEAF v2 = 112 B** (`S0 80 + state 32`) com um único `rename`, magic `AEAF` e
  `tick&0xFFFFFFFF` nos reservados do estado. CRC de cada metade é recalculado
  **com o magic AEAF**; só depois se normaliza para `AES0` no decodificador v1.
- **Anti-LWW é uma lei das duas pontas:** `older_tick → Quarantine`,
  `same_tick_different_digest → RequireHitl`. Qualquer consumidor que aceite
  `older_tick → Allow` é bug, não divergência de implementação.
- **Fail-closed de verdade exige três coisas:** (a) dado íntegro, (b) dado
  fresco, (c) autoridade com origem verificável. Uma só não basta.

## 2. Fronteiras que costumam ser mal compreendidas

- `wasmi` é da **NiX-AIOS** (`nos-wasm`, 0.40.0, 256 KiB/100k fuel); o sandbox
  do OpenJarvis é **Docker/Podman**. `aios_ai.infer` é stub de política.
- `SITE_POLICY` existe na NiX-AIOS, **não** no JARBAS. O anel do JARBAS
  re-implementa e endurece o modelo (HMAC + `verdict_digest` + root-only lock).
- `nosd.sock` real: `/run/nosd/nosd.sock`. `--multicast-port` **já existe** no
  daemon; UDP real é 40 B em `239.255.42.99:7777` (sem 72 B / 7779).
- ADRs: AETHER `ADR-001..013` + docs nomeados; NiX-AIOS `docs/adr-addenda/0118-*`,
  `0091`, `0128`. ADRs 0052/0076/0088/0110 não existem neste checkout.

## 3. Armadilhas operacionais descobertas

1. **Nix indented string:** `''` dentro de `pkgs.writeText "... '' ... ''"` fecha a
   string. Em código Python embutido, use `S2 = "'" * 2` — nunca aspas simples
   duplicadas literais. Validar sempre com
   `wsl -d NixOS -- nix-instantiate --parse <arquivo>`.
2. **Ordem de funções no shell:** um guard que chama `log` antes de `log(){}`
   estar definido quebra em runtime, mas passa no `--parse`.
3. **HMAC v1 ≠ assinatura v2:** `receipt_mac` cobre o canônico de 7 campos;
   `receipt_sig` cobre o de 10. O helper precisa de **ambos** os canônicos
   (`receipt_canonical_v1` e `receipt_canonical`) durante a migração.
4. **`cert_digest` rotaciona a cada 250 ms** (`sha256(frame32)`). Um smoke que lê
   o certificado uma vez e só depois faz o POST leva `stale_or_unknown_cert`;
   reler imediatamente antes do POST e repetir algumas vezes.
5. **OpenSSL no WSL não lê `/proc/self/fd/0`** (`Permission denied`). Para não
   expor o canônico em `argv`, use arquivo `0600` em diretório `0700` e remova-o.
6. **PowerShell + pipe:** `cmd | Select-Object` devolve `Exit code 1` mesmo quando
   o comando interno passou; verificar sempre o texto `test result: ok`.
7. **Worktrees vivos:** o HEAD do AETHER mudou (`48eb123 → d2604f8`) no meio da
   auditoria. Registrar HEAD no início e no fim; nunca assumir pin estático.
8. **Limite de provedor:** subagentes podem morrer por cota; refazer o trabalho
   diretamente preserva o resultado e evita perda de evidência.

## 4. Decisões de segurança que devem sobreviver a refactors

- Chave **privada** Ed25519 do HITL nunca entra no anel de execução; o helper
  root recebe só a pública (`receiptPublicKeyFile` / `LoadCredential`).
- `authority=255` tem de ser **verificado no helper**, não confiado do request.
- Nonce de recibo é **single-use** com poda por janela de frescor; TTL sozinho
  permite replay intra-janela.
- Lock e ledger de replay ficam **fora** de `$DATA` (dir 0770 root:nosd) para
  impedir symlink controlado pelo grupo; `used-nonces` é root-owned e validado.
- `twoPhase=false` com `armRing=true` é falha de avaliação Nix, não opção.
- Gate com modo inválido cai em `enforce`, nunca em `shadow`.

## 5. Como reproduzir o essencial

```powershell
# Python (JARBAS)
python -m unittest discover -s python/jarbas_system0/tests

# Rust (AETHER + aether-decision)
cargo test --offline --workspace --lib

# Nix (WSL)
wsl -d NixOS -- nix-instantiate --parse nix/modules/cortex-nix-ring.nix
wsl -d NixOS -- nix-instantiate --parse module/aether-service.nix
```

## 6. Incremento v1.1 (fechamento pós-commit)

- **Soberania assimétrica ainda é parcial:** `receipt_sig` Ed25519 é assimétrico,
  mas `receipt_mac` v1 continua emitido/verificado por compatibilidade; o helper
  root carrega **duas** credenciais (`nix-receipt` + `nix-receipt-pub`). Só
  remova o segredo HMAC quando todos os consumidores migrarem para v2.
- **Janela de certificado não se auto-preenche:** a `aether-api` registra
  `CERT_WINDOW=16` somente quando recebe um POST. Com `cert_digest` rotacionando
  a cada 250 ms, ler o frame uma vez e demorar para o POST gera
  `stale_or_unknown_cert`; reler imediatamente antes do POST e/ou repetir uma vez.
- **OpenJarvis é clone gitignored com remote upstream:** commits locais de
  auditoria ficam em `main` (`ahead`), mas **nunca** devem ser empurrados para
  `open-jarvis/OpenJarvis`. Para publicar, é preciso um fork do usuário.
- **Checklist de metal vive no relatório:** §8.7 de
  `docs/AUDITORIA-SIMBIOSE-2026-11-30.md` (`release-unwind`, chave `0400`,
  `build-vm`, `systemctl show ... -p LoadCredential`). É a única pendência
  restante — depende de host NixOS com systemd.

### Estado registrado (2026-12-01)

| Repo | Commit | Remote |
|---|---|---|
| `nix-jarbas` | `f4dd581` | sincronizado |
| `AETHER` (0.6.8) | `e5a0943` | sincronizado |
| `neural-sgdb` (1.7.7) | `c54b228` | sincronizado |
| `OpenJarvis` | `480c52d` | local (`ahead 7`), **não publicado** |
