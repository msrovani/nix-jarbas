#!/usr/bin/env bash
# Fase 3 — gate #1332: shell_exec com fast path Rust desativado
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/tools/test_shell_exec.py -q 2>&1 | tail -6
' 2>&1 | grep -v "^┌\|^│\|^└"
