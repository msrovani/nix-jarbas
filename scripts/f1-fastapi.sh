#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis
echo "=== pyproject 85-115 ==="
sed -n '85,115p' pyproject.toml
echo "=== fastapi import ==="
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c 'cd OpenJarvis && uv run python -c "import fastapi; print(fastapi.__version__)" 2>&1 | tail -3'
echo "=== pip list grep ==="
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c 'cd OpenJarvis && uv pip list 2>/dev/null | grep -iE "fastapi|uvicorn|pydantic" | head'
