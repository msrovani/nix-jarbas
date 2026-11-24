#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
echo "===== numpy __config__ existe? ====="
ls -la .venv/lib/python3.12/site-packages/numpy/__config__.py 2>&1
echo "===== versao numpy ====="
uv run python -c "import numpy; print(numpy.__version__)" 2>&1 | tail -3
echo "===== import direto ====="
uv run python -c "import numpy.__config__" 2>&1 | tail -5
echo "===== quais pacotes numpy tem ====="
uv pip list 2>/dev/null | grep -i numpy
echo "===== rmtree dos testes evals: cwd? ====="
head -40 tests/evals/datasets/test_external_agent_datasets.py
' 2>&1 | grep -v "^┌\|^│\|^└"
