#!/usr/bin/env bash
systemctl stop jarvis-frontend
sleep 3
pkill -9 -f 'vite --host' 2>/dev/null
pkill -9 -f 'npm run dev' 2>/dev/null
sleep 3
echo "=== processos node restantes ==="
ps -ef | grep -E "vite|npm" | grep -v grep | wc -l
echo "=== import bench apos parar frontend ==="
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
time .venv/bin/python -c "import openjarvis.learning.routing.complexity"
' 2>&1 | grep real
echo "=== D-state? ==="
ps -ef | awk '$8 ~ /jarvis/ {print $8, $9, $10}' | head -4
