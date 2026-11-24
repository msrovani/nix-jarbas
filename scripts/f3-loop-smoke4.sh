#!/usr/bin/env bash
# Fase 3 — rebuild com memory expert no agente + re-teste do loop I3
set -u
systemctl stop aether-api
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c 'cd /mnt/c/Users/msrov/Documents/AETHER && cargo build --release --bin aether-api --features api 2>&1 | tail -2'
systemctl start aether-api
sleep 3
systemctl is-active aether-api
echo "=== AETHER direto: query livre (esperado act + Brasília) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}'; echo
echo "=== VIA ORGANISMO: model=aether-local (esperado zero tokens) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 900; echo
