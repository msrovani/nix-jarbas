#!/usr/bin/env bash
set -u
echo "=== JARBAS ==="
cd /mnt/c/Users/msrov/Documents/JARBAS
git add -A
git commit -q -m "Fase 5: ciclo cycle-f5-20261125 executado (docs + metrics + scripts)"
git log --oneline | head -2
echo "=== CLONE OpenJarvis ==="
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
git add -A
git commit -q -m "JARBAS Fase 5: nenhum patch de codigo (fase de auto-melhoria: gates canonos)"
git status --porcelain | wc -l
