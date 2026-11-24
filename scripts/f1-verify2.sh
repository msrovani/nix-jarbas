#!/usr/bin/env bash
# Fase 1 — verificação: uninstall(PATH) + import time com pycache em ext4
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
echo "########## 1. UNINSTALL ##########"
uv run pytest tests/install/test_uninstall.py -q --tb=line 2>&1 | tail -3
echo "########## 2. PYCACHE PREFIX ##########"
echo "PYTHONPYCACHEPREFIX=$PYTHONPYCACHEPREFIX"
echo "primeira execucao (compila pyc em ext4):"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
echo "segunda execucao (quente):"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
' 2>&1 | grep -v "^┌\|^│\|^└"
