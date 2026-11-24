#!/usr/bin/env bash
# Fase 3 — rebuild (calibração) + smoke final do gate I3
set -u
systemctl stop aether-api
sleep 2
su nixos -c 'cd /mnt/c/Users/msrov/Documents/JARBAS && nix develop --command bash -c "cd /mnt/c/Users/msrov/Documents/AETHER && cargo build --release --bin aether-api --features api 2>&1 | tail -2"'
systemctl start aether-api
sleep 3
echo "=== 1. AETHER direto: relevante (esperado act + Brasília) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}'; echo
echo "=== 2. AETHER direto: irrelevante (esperado abstain) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual a previsão do tempo amanhã?"}' | head -c 250; echo
echo "=== 3. VIA ORGANISMO: relevante (esperado zero tokens) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 800; echo
echo "=== 4. VIA ORGANISMO: irrelevante (esperado fallback com resposta do LLM) ==="
curl -s -m 40 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Escreva um haiku sobre o mar."}]}' | head -c 500; echo
