#!/usr/bin/env bash
# Onde vao os segundos do import? (importtime + pyc reuse + startup)
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
export PYTHONPYCACHEPREFIX="${XDG_CACHE_HOME:-$HOME/.cache}/jarbas/pycache"

echo "== pycs no prefix: $(find "$PYTHONPYCACHEPREFIX" -name '*.pyc' 2>/dev/null | wc -l)"
echo "== startup (python -c pass):"
time .venv/bin/python -c "pass"
echo "== top15 modulos por tempo acumulado:"
.venv/bin/python -X importtime -c "import openjarvis.learning.routing.complexity" 2>&1 \
  | awk -F'|' 'NR>1 {gsub(/ /,"",$2); print $2"\t"$3}' | sort -rn | head -15
echo "== total importtime:"
.venv/bin/python -X importtime -c "import openjarvis.learning.routing.complexity" 2>&1 | tail -1
