#!/usr/bin/env bash
# Fase 1 — verificação pós-fix: quickstart(LF+PATH), uninstall(LF), openai_compat(OLLAMA_HOST), complexity(solo)
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
echo "########## 1. QUICKSTART ##########"
uv run pytest tests/install/test_quickstart_prerequisites.py -q --tb=line 2>&1 | tail -4
echo "########## 2. UNINSTALL ##########"
uv run pytest tests/install/test_uninstall.py -q --tb=line 2>&1 | tail -4
echo "########## 3. OPENAI_COMPAT_TOOLS ##########"
uv run pytest tests/engine/test_openai_compat_tools.py -q --tb=line 2>&1 | tail -4
echo "########## 4. COMPLEXITY (solo) ##########"
uv run pytest "tests/learning/routing/test_complexity.py::TestScoreComplexity::test_repeated_opening_word_does_not_block_scoring" -q --tb=line 2>&1 | tail -4
' 2>&1 | grep -v "^┌\|^│\|^└"
