#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/server/test_session_store.py -q --tb=line 2>&1 | grep -E "^E |FAILED|assert" | head -20
' 2>&1 | grep -v "^┌\|^│\|^└"
