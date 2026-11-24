#!/usr/bin/env bash
# Fase 1 — commit dos scripts + flake (limpa "Git tree is dirty" do nix)
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS
git add -A
git commit -q -m "Fase 1: triagem 136->0 falhas (PATH/OLLAMA_HOST/unzip/pycache/venv-ext4), services.nix npm+frontdir" 2>&1 | head -2
git log --oneline | head -2
git status --porcelain | wc -l
