#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 3 — rebuild final do aether-api (debug removido) + commits
set -u
systemctl stop aether-api
su nixos -c "cd $JARBAS_ROOT && nix develop --command bash -c \"cd $AETHER_DIR && cargo build --release --bin aether-api --features api 2>&1 | tail -1\""
systemctl start aether-api
sleep 3
echo "=== sanity ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}' | head -c 220; echo
systemctl is-active aether-api jarvis-backend jarvis-frontend

echo "=== commit AETHER ==="
cd "$AETHER_DIR"
git add src/api/mod.rs src/agent/experts.rs
git commit -q -m "feat(api): agente da borda ganha o especialista de memória quando --sgdb

O AgentConfig.sgdb já existia (None = desligado) mas a API usava
AgentConfig::default() — o MemoryExpert nunca era montado e Task::Memory
abstinha sempre (experts=[]). Passar o spec do --sgdb para o agente.

MemoryExpert: claims em grupos próprios (subject=storage_key) — fatos
DIFERENTES não podem se acusar de contradição por compartilharem o
especialista; e calibração BM25→confiança score/(score+2): score cru não
é 0..1 e o clamp destruiria a abstenção calibrada (stop-words com IDF~0
davam act em query irrelevante). Encontrado no ciclo JARBAS Fase 3 (I3)." 2>&1 | head -2
git log --oneline | head -2

echo "=== commit nsgdb ==="
cd "$NSGDB_DIR"
git add src/lexical.rs
git commit -q -m "fix(lexical): tokenizer remove stop-words pt/en e tokens de 1 char

Stop-words com IDF~0 inflam o BM25 — 'previsão do tempo amanhã' casava
fatos de capital só por causa de 'a'/'do', quebrando a abstenção
calibrada dos consumidores (achado do ciclo JARBAS Fase 3). Índices são
rebuildados do storage no boot, sem migração." 2>&1 | head -2
git log --oneline | head -2

echo "=== commit JARBAS ==="
cd "$JARBAS_ROOT"
git add -A
git commit -q -m "Fase 3: loop I3 fechado — AetherEngine (roteamento aprendido + breaker), aether-api.service, gate #1332" 2>&1 | head -2
git log --oneline | head -2
git status --porcelain | wc -l
