#!/usr/bin/env bash
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS
git add -A
git commit -q -m "Fase 1 concluida: pytest 0/9991, backend+frontend systemd (hardened), docs §10" 2>&1 | head -2
git log --oneline | head -3
git status --porcelain | wc -l
