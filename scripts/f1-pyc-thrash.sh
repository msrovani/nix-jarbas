#!/usr/bin/env bash
# PyC thrash? (.so custoso?) — marca o prefixo, importa, ve o que regravou
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
export PYTHONPYCACHEPREFIX="${XDG_CACHE_HOME:-$HOME/.cache}/jarbas/pycache"

find "$PYTHONPYCACHEPREFIX" -name '*.pyc' -mmin -1 | wc -l > /tmp/changed_before.txt
echo "pycs alterados nos ultimos 1min ANTES: $(cat /tmp/changed_before.txt)"

echo "== import 1 (depois da marca):"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"

echo "pycs regravados durante import1: $(find "$PYTHONPYCACHEPREFIX" -name '*.pyc' -mmin -1 | wc -l)"

echo "== import 2:"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"

echo "== pydantic sozinho:"
time .venv/bin/python -c "import pydantic"
echo "== openai sozinho:"
time .venv/bin/python -c "import openai"
echo "== openjarvis top sozinho:"
time .venv/bin/python -c "import openjarvis"
