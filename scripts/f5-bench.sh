#!/usr/bin/env bash
# Fase 5 — benchmark de tok/s do ollama (fator "gate tok/s")
set -u
sleep 8
MODEL=$(curl -s -m 10 http://127.0.0.1:11434/api/tags | grep -o '"name":"[^"]*"' | head -1 | cut -d'"' -f4)
echo "modelo disponivel: $MODEL"
T0=$(date +%s.%N)
COUNTER=$(curl -s -m 300 -X POST http://127.0.0.1:11434/api/generate \
  -H 'Content-Type: application/json' \
  -d "{\"model\":\"$MODEL\",\"prompt\":\"Desenhe um céu estrelado de forma poética, bem longa, descrevendo o cenário à noite, pássaros e vento em 3 parágrafos detalhados.\",\"stream\":false}" \
  | grep -o '"total_duration":[0-9]*' | cut -d: -f2)
T1=$(date +%s.%N)
TOT=$(python3 -c "print(f'{$T0 - $T1:.2f}')" 2>/dev/null || echo "?")
echo "curl wall-time: $(date +%s.%N)" 
echo "opa"
