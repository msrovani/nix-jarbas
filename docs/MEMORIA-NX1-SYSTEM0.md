# Memória — NX.1 two-phase + system0 internalizado (2026-11-29)

Aprendizados e armadilhas da rodada que trouxe o `system0` do OpenJarvis
(`13b69a1`, read-only) e o anel NX.1 two-phase do NiX-AIOS (`2f18f2a`,
read-only) para dentro do `nix-jarbas`. Commit `2378bc6`.

## Disciplina de repositório

- Três repos na mesa, só um escrevível. `C:/DEV/nix-aios` e
  `~/Documents/JARBAS/OpenJarvis` são **somente leitura**: nenhuma edição,
  nenhum `git add`. Prova: `git -C <repo> status --porcelain` no nix-aios
  voltou **0 linhas**.
- `OpenJarvis` tinha **184 arquivos modificados antes da rodada** (ex.:
  `src/openjarvis/core/events.py` com `+20/−5` reais). Isso é trabalho
  pré-existente do usuário, não sujeira desta sessão — ao reportar, distinguir
  "pré-existente" de "criado agora" em vez de dizer "read-only intacto" sem
  qualificar.
- O clone de destino se chama `JARBAS`, não `nix-jarbas`: o comando literal
  `python -m unittest discover -s nix-jarbas/...` não existe aqui. Rodar da
  raiz do repo (`-s python/jarbas_system0/tests`) ou do pai
  (`-s JARBAS/python/jarbas_system0/tests`).

## Python / unittest

- **`hash` de arquivo no Windows mente se o newline não for fixado.**
  `Path.write_text` traduz `\n` → `\r\n`; o sha256 calculado sobre bytes e
  depois sobre o arquivo lido divergem e o `verdict_digest` nunca casa.
  Regra: qualquer escrita cujo conteúdo seja hasheado usa
  `write_text(..., newline="\n")` (e/ou bytes). Foi o único defeito real
  apanhado pelos testes novos.
- **`unittest discover` não coloca o pai do pacote no `sys.path`.** Descobrir
  a partir de `python/jarbas_system0/tests` importa os módulos como top-level,
  então `from jarbas_system0...` falha sem `PYTHONPATH=python`. Fix mínimo:
  `tests/_bootstrap.py` (insere `parents[2]`) importado por cada módulo de
  teste — a suíte passou a rodar com o comando exato do pedido, sem variável
  de ambiente.
- **Copiar teste que depende do pacote original não é portar.** Os testes de
  runtime do OpenJarvis importavam `openjarvis.engine.aether`,
  `openjarvis.tools._stubs`, `core.types` e `_system0_gate`. Em vez de arrastar
  o pacote, `tests/_oj_shims.py` reimplementa só a superfície exercitada
  (`AetherEngine`, `ToolExecutor`, `BaseTool`, `ToolSpec`, `ToolCall`,
  `_system0_gate`) em stdlib. Efeito: 36 testes verdes sem dependência externa.
- Contagem é evidência: **36** (System-0) + **16** (NX: 10 gate + 6 shim) = **52**. Números em
  prosa envelhecem; conferir `Ran N tests` na saída, não a lembrança.

## Nix (sem NixOS no host)

- Windows + Git Bash não tem `nix`, mas **a WSL `NixOS` tem**:
  `wsl.exe -d NixOS -- bash -lc "cd /mnt/c/... && nix-instantiate --parse arq.nix"`.
  É a única verificação executável localmente; serve para sintaxe, **não** para
  tipos — eval completo exigiria `nixos-rebuild dry-build`.
- `writeShellScript` + `set -euo pipefail` é o padrão do repo para helper root;
  caminhos de binários sempre absolutos (`${pkgs.coreutils}/bin/...`), porque o
  `systemd.path` unit não herda PATH de login.
- `sha256sum | awk '{print $1}'` obriga a arrastar `pkgs.gawk`; `cut -d' ' -f1`
  do coreutils resolve e enxuga a lista de `path = [ ... ]`.
- Um `lib.mkIf cond` atribuído a `systemd.services.nosd.serviceConfig.Environment`
  **não** cria o attrset `nosd` quando `cond` é falso — por isso é seguro
  tocar o serviço do daemon só se `config.services ? nosd`.
- Paridade com o original importa mais que elegância: os defaults do NiX-AIOS
  (`armRing=false`, `buildVmFirst=true`, `twoPhase=true`,
  `requireReceiptMac=null`, `receiptSecretFile=null`) foram copiados
  literalmente. "Melhorar" um default de segurança ao portar é como se abre um
  buraco silencioso. `autoSwitch`/`requireHitlConfirm` saíram: não tinham
  consumidor no helper (o `switch` é sempre Fase 2 pós-veredito, e o HITL é
  sempre exigido quando `twoPhase`).

## Gate AETHER como barreira

- O ponto de inserção é **entre** a Fase 1 (`nixos-rebuild build`, sem
  ativação) e o `nixos-rebuild switch` — não antes do `build`, não depois do
  `switch`. Antes não há o que certificar (o staged ainda não virou derivação);
  depois é tarde. A Fase 1 usava `test`, que roda os `activationScripts` de uma
  configuração ainda não aprovada — trocado por `build` (V-01).
- `effect_allowed` só é `true` com `verdict == "Act"` no AETHER (`f1cc5cf`);
  logo o predicado correto é `http==200 and verdict=="Act" and effect_allowed
  is True` — checar só HTTP 200 aceitaria `Abstain` com `effect_allowed:false`.
- Desde `aether` `48eb123` o `Act` vem assinado (`receipt_mac`, HMAC-SHA256
  sobre `aether.receipt/1|<tick>|<posture>|<cert_digest>|<artifact|none>|<verdict>|<effect_allowed>`).
  O gate recomputa com `AETHER_RECEIPT_SECRET` → `AETHER_HITL_TOKEN` → token do
  pedido (só quando recibo é exigido) e recusa recibo ausente/divergente
  (`invalid_or_missing_receipt_mac`) **antes** de escrever o confirm. Comparar
  por `hmac.compare_digest`, nunca `==`, e não inventar `none`/tick — campo
  ausente invalida o canônico.
- Fail-closed tem dois lugares independentes: o gate (não escreve
  `nix-confirm.request`) e o helper (não faz `switch` sem recibo + TTL). Testar
  só o gate deixaria o buraco se alguém escrevesse o arquivo à mão.
- Token HITL vazio é verificado **antes** de qualquer I/O de rede; o teste
  afirma `opener` não chamado. Fail-closed barato não deve custar um timeout.

## Consolidação do anel (2026-11-29)

- **`cp module/*.nix /etc/nixos/` achata o deploy**: import relativo
  (`../nix/modules/…`) quebra no host. Re-export precisa descobrir o caminho em
  dois layouts (`builtins.pathExists` + `lib.findFirst`) e o deploy precisa
  copiar `nix/modules/` para `/etc/nixos/nix/modules/`.
- **Renomear opção não aparece no `--parse`**, só no eval: `--parse` valida
  sintaxe, não `services.jarbas-cortex-ring` inexistente. Eval barato na WSL:
  `import <nixpkgs/nixos/lib/eval-config.nix>` + path literal do repo (~3 s).
  `builtins.getFlake "/mnt/c/…"` recopia a árvore inteira para a store
  ("copying … to the store") e cada tentativa leva minutos.
- **`mkIf` no atributo interno materializa a unit**: `systemd.services.nosd.serviceConfig.Environment = lib.mkIf cond …` cria `nosd.service` sem `ExecStart` mesmo com `cond = false`. Usar `systemd.services = lib.mkMerge [ { … } (lib.mkIf cond { … }) ]`.
- **`imports` condicional de `/etc/nixos/ai-managed.nix` mora no módulo canônico**
  (path fixo, avaliado antes das opções) — o re-export não importa nada.
- **Testar o shim é testar contrato, não implementação**: 6 casos via
  `subprocess` em `scripts/nx-ring.py` provam que o request file só aparece pelo
  gate (armado) e que `confirm` sem HITL não escreve nada.
- Remover o guard pós-switch é mudança de comportamento: registrar no CHANGELOG
  que a barreira agora é o veredito AETHER + `nix-rollback.request` explícito.

## Higiene de commit

- `git diff` **falha** neste repo: `scripts/jarvis-live.iso-link` é link
  simbólico e o Windows responde "Function not implemented". Usar
  `git diff --cached --stat` depois do `git add` e escopo explícito por path
  (`git status --short -- python/jarbas_system0 nix/modules`).
- A árvore é grande e suja de propósito (dezenas de `module/*.nix`,
  `scripts/f1-*.sh` em ` M`). Commitar **só** os paths da rodada; nunca `-a`.
- Mensagem do repo: prefixo convencional (`feat(bridge):`, `chore(changelog):`)
  em português, corpo explicando o porquê.
