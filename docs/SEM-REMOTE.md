# Repositório JARBAS sem remote — nota operacional (W3-07)

> **Histórico (resolvido em 2026-11-29):** `origin` agora existe —
> `https://github.com/msrovani/nix-jarbas.git`, `master` rastreando
> `origin/master`, repo público. O texto abaixo descreve o período anterior e
> fica como registro do motivo de o repo ter nascido sem remote.

## Situação

`git remote -v` no checkout `C:\Users\msrov\Documents\JARBAS` **não retorna nada**:
o repo foi iniciado com `git init` na Fase 1 (motivo: o flake passou a copiar só
arquivos rastreados — avaliação de 10 min → 0,7 s; ver `PLANO-JARBAS.md` §10,
causa-raiz 9) e nunca recebeu um `origin`.

O clone `OpenJarvis/` é um repositório separado e está ignorado pelo JARBAS
(`.gitignore`); ele **tem** upstream (`github.com/open-jarvis/OpenJarvis`), é de onde
saem os workflows `autotag.yml` / `desktop.yml`. A ausência de remote é, portanto,
específica do repo JARBAS (plano, docs, módulos Nix, scripts).

## Impacto

- **CI**: não há workflow de CI/revisão para os arquivos do JARBAS — nada é
  disparado por `push` e nenhum PR pode ser aberto contra este repo.
- **Revisão**: mudanças ficam apenas no working tree local; não há diff, histórico
  compartilhado nem `git blame` externo para `docs/`, `module/`, `scripts/` e plano.
- **Backup/continuidade**: um problema no disco local elimina todo o histórico do
  organismo; o clone OpenJarvis e os repos AETHER/neural-sgdb têm remoto, o JARBAS não.
- **Rastreabilidade das Ondas 1–3**: os commits das fases 0–8 existem localmente,
  mas não são verificáveis por terceiros; ver `docs/STATUS-IMPLEMENTACAO.md`.

## Comando sugerido (NÃO executado nesta rodada)

A escolha do host, do nome do repo e da visibilidade é decisão do usuário — por
isso nenhum remote foi criado. Com essa decisão tomada:

```bash
cd /mnt/c/Users/msrov/Documents/JARBAS

# SSH (recomendado, se a chave já estiver configurada):
git remote add origin git@github.com:msrovani/JARBAS.git
# Alternativa HTTPS:
# git remote add origin https://github.com/msrovani/JARBAS.git

git push -u origin main
git remote -v        # confirma fetch/push
git status -sb       # confere o que sobrou fora do commit
```

Antes do `push`, revisar o working tree: há modificações das Ondas 1–3 ainda não
comitadas (`git status --short`) — especialmente `module/`, `scripts/` e `docs/`.
O ignore do clone (`OpenJarvis/`) e do bundle NixOS (`scripts/*.wsl`) deve ser
mantido: o clone tem histórico próprio e o bundle é binário de 551 MB.

## Por que não foi feito aqui

Criar remote e publicar o histórico é uma ação externa e irreversível na prática
(expõe o repo e define o upstream). Esta rodada se limitou a documentar o impacto
e deixar o comando pronto; a execução fica com o usuário.
