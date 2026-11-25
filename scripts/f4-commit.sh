#!/usr/bin/env bash
# Fase 4 — commits (JARBAS + patches no clone)
set -u
echo "=== JARBAS (repo do organismo) ==="
cd /mnt/c/Users/msrov/Documents/JARBAS
git add -A
git commit -q -m "Fase 4: 13 anticorpos verdes + I2 (recall(path=*) injeta regra e roda gate)"
git log --oneline | head -1
echo "=== patches no clone OpenJarvis (loop_guard, cloud, frontend, gates) ==="
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
git add -A
git commit -q -m "JARBAS Fase 4: LoopGuard deterministico (#1173), tool_calls flat em OpenRouter/AtlasCloud (#1088), authHeaders central no desktop (#1172), gates de anticorpos"
git log --oneline | head -1
git status --porcelain | wc -l
