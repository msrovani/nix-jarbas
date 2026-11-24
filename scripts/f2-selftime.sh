#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
export PYTHONPYCACHEPREFIX="${XDG_CACHE_HOME:-$HOME/.cache}/jarbas/pycache"
.venv/bin/python -X importtime -c "import openjarvis.learning.routing.complexity" 2>&1 \
  | awk -F'|' 'NR>1 {gsub(/ /,"",$1); gsub(/ /,"",$2); print $1"\t"$3}' | sort -rn | head -20
