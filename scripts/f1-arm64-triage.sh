#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/deployment/test_windows_arm64_desktop.py -q --tb=short 2>&1 | grep -E "^E |FAILED|passed|failed" | head -40
' 2>&1 | grep -v "^┌\|^│\|^└"
