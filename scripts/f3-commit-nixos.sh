#!/usr/bin/env bash
# Fase 3 — commits como nixos (dubious ownership quando root)
set -u
echo "=== commit AETHER ==="
cd /mnt/c/Users/msrov/Documents/AETHER
git add src/api/mod.rs src/agent/experts.rs
git commit -q -m "feat(api): agente da borda ganha o especialista de memória quando --sgdb

O AgentConfig.sgdb já existia (None = desligado) mas a API usava
AgentConfig::default() — o MemoryExpert nunca era montado e Task::Memory
abstinha sempre (experts=[]). Passar o spec do --sgdb para o agente.

MemoryExpert: claims em grupos próprios (subject=storage_key) — fatos
DIFERENTES não podem se acusar de contradição por compartilharem o
especialista; e calibração BM25→confiança score/(score+2): score cru não
é 0..1 e o clamp destruiria a abstenção calibrada (stop-words com IDF~0
davam act em query irrelevante). Encontrado no ciclo JARBAS Fase 3 (I3)."
git log --oneline | head -1

echo "=== commit nsgdb ==="
cd /mnt/c/Users/msrov/Documents/neural-sgdb
git add src/lexical.rs
git commit -q -m "fix(lexical): tokenizer remove stop-words pt/en e tokens de 1 char

Stop-words com IDF~0 inflam o BM25 — 'previsão do tempo amanhã' casava
fatos de capital só por causa de 'a'/'do', quebrando a abstenção
calibrada dos consumidores (achado do ciclo JARBAS Fase 3). Índices são
rebuildados do storage no boot, sem migração."
git log --oneline | head -1

echo "=== commit JARBAS ==="
cd /mnt/c/Users/msrov/Documents/JARBAS
git add -A
git commit -q -m "Fase 3: loop I3 fechado — AetherEngine (roteamento aprendido + breaker), aether-api.service, gate #1332"
git log --oneline | head -2
git status --porcelain | wc -l
