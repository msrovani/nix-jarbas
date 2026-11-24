#!/usr/bin/env bash
set -u
systemctl start aether-api
sleep 3
systemctl is-active aether-api
echo "=== AETHER direto: query livre (esperado act + Brasília, experts=[memory]) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"Qual é a capital do Brasil?"}'; echo
echo "=== VIA ORGANISMO: model=aether-local (esperado act, tokens 0) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 900; echo
