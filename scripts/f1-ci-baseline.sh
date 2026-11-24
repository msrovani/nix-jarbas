#!/usr/bin/env bash
# Fase 1 — baseline CI-equivalente: mesmos filtros do ci.yml linha 97
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/ -n auto -q --tb=short -m "not live and not cloud and not hub" 2>&1 | tail -40
' 2>&1 | grep -v "^┌\|^│\|^└"
