#!/usr/bin/env bash
free -m | head -3
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
echo "import bench 1:"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
echo "import bench 2:"
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
echo "ps top memoria:"
ps aux --sort=-%mem | head -6
' 2>&1 | grep -E "^import|^real|^user|^sys|MiB Mem|^[A-Za-z].*  [0-9.]+%?" | head -14
