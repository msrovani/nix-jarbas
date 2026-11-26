#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/server/test_api_routes.py -q --tb=short 2>&1 | grep -E "^E |FAILED|passed|failed" | head -20
' 2>&1 | grep -v "^┌\|^│\|^└"
