#!/usr/bin/env bash
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS
git add -A
git commit -q -m "Fase 2 concluida: adapter nsgdb I1 (14/14 gates), 2 fixes no servidor nsgdb, organismo no hipocampo" 2>&1 | head -2
git log --oneline | head -2
git status --porcelain | wc -l
