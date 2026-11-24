#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/ -q -n auto 2>&1 | grep "^FAILED" | sed "s/FAILED //; s/::.*//" | sort | uniq -c | sort -rn
' 2>&1 | grep -v "^┌\|^│\|^└"
