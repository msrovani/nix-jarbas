#!/usr/bin/env bash
# Fase 1 — uninstall restante + medição do import (9p latency)
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
echo "########## UNINSTALL: detalhes ##########"
uv run pytest tests/install/test_uninstall.py -q --tb=short 2>&1 | grep -E "^E |FAILED|passed|failed" | head -30
echo ""
echo "########## TEMPO DE IMPORT (9p) ##########"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity" 2>&1 | tail -3
echo "########## pycache existe? ##########"
find src/openjarvis -name "__pycache__" -type d | wc -l
' 2>&1 | grep -v "^┌\|^│\|^└"
