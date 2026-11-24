#!/usr/bin/env bash
# Fase 1 — triagem: falhas sao ambientais ou reais?
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
echo "===== A) install/quickstart (22) ====="
uv run pytest tests/install/test_quickstart_prerequisites.py -q -x 2>&1 | tail -20
echo ""
echo "===== B) memory/test_sqlite (14) ====="
uv run pytest tests/memory/test_sqlite.py -q -x 2>&1 | tail -15
echo ""
echo "===== C) evals/datasets (6) ====="
uv run pytest "tests/evals/datasets/test_external_agent_datasets.py::test_external_provider_loads_and_iterates" -q -x 2>&1 | tail -12
' 2>&1 | grep -v "^┌\|^│\|^└"
