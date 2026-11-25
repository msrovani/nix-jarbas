#!/usr/bin/env bash
# Fase 4 — primeira rodada dos gates de anticorpos
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/gates/test_anticorpos_jarbas.py -q --tb=short 2>&1 | tail -30
' 2>&1 | grep -v "^┌\|^│\|^└"
