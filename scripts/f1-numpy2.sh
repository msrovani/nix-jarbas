#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
echo "===== traceback COMPLETO do numpy ====="
uv run python -c "
import sys
try:
    import numpy.__config__
except BaseException:
    import traceback
    traceback.print_exc()
" 2>&1 | tail -30
echo ""
echo "===== pytest config (markers/addopts) ====="
grep -n -A 25 "\[tool.pytest" pyproject.toml | head -40
' 2>&1 | grep -v "^┌\|^│\|^└"
