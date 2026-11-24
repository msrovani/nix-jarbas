#!/usr/bin/env bash
# Fase 3 — restart backend (health always-true) + smoke final do organismo
set -u
systemctl restart jarvis-backend
sleep 10
echo "=== model do boot ==="
journalctl -u jarvis-backend --since '1 minute ago' --no-pager 2>/dev/null | grep -E "Model:" | tail -1
echo "=== 1. ORGANISMO: relevante (zero tokens esperado) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital do Brasil?"}]}' | head -c 600; echo
echo "=== 2. ORGANISMO: irrelevante (fallback LLM) ==="
curl -s -m 40 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Escreva um haiku sobre o mar."}]}' | head -c 400; echo
echo "=== 3. ORGANISMO: França (zero tokens) ==="
curl -s -m 20 -X POST http://127.0.0.1:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"aether-local","messages":[{"role":"user","content":"Qual é a capital da França?"}]}' | head -c 500; echo
