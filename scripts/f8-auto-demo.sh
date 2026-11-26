#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run python ../scripts/jarbas-intelligence.py \
  --run "Escreva uma funcao python fizzbuzz(n) que retorna uma lista de 1 a n seguindo as regras do fizzbuzz. Responda apenas o codigo." \
  --purpose codigo --show 2>&1 | tail -16
echo "=== STATUS ==="
uv run python ../scripts/jarbas-intelligence.py --status 2>&1 | tail -7
' 2>&1 | grep -v "^┌\|^│\|^└"
