#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
echo "import quente 1:"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
echo "import quente 2:"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
' 2>&1 | grep -E "import quente|real|user|sys"
