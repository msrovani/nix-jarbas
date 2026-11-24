#!/usr/bin/env bash
# Fase 3 — gate I3: AetherEngine (roteamento, fallback, breaker)
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/engine/test_aether_engine.py -q 2>&1 | tail -12
' 2>&1 | grep -v "^┌\|^│\|^└"
