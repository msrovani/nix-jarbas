#!/usr/bin/env bash
echo "=== /v1/aether/cue (client de transporte da api) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/cue \
  -H 'Content-Type: application/json' \
  -d '{"query":"capital Brasil"}' | head -c 400; echo
echo "=== agent de novo (agora com query exata do seed) ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"capital do Brasil"}' | head -c 300; echo
