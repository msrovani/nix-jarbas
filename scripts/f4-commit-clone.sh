#!/usr/bin/env bash
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
git config user.name "JARBAS"
git config user.email "jarbas@local"
git add -A
git commit -q -m "JARBAS Fase 4: LoopGuard deterministico (#1173), tool_calls flat em OpenRouter/AtlasCloud (#1088), authHeaders central no desktop (#1172), gates de anticorpos"
git log --oneline | head -1
git status --porcelain | wc -l
