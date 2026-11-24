#!/usr/bin/env bash
# Fase 1 — triagem das 46 falhas restantes
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
echo "########## 1. QUICKSTART (patch de PATH aplicado) ##########"
uv run pytest tests/install/test_quickstart_prerequisites.py -q --tb=line 2>&1 | tail -8
echo ""
echo "########## 2. UNINSTALL (8) ##########"
uv run pytest tests/install/test_uninstall.py -q --tb=short 2>&1 | grep -E "^E |FAILED|passed|failed" | head -25
echo ""
echo "########## 3. OPENAI_COMPAT_TOOLS (5) ##########"
uv run pytest tests/engine/test_openai_compat_tools.py -q --tb=short 2>&1 | grep -E "^E |FAILED|passed|failed" | head -25
echo ""
echo "########## 4. SINGLES ##########"
uv run pytest tests/cli/test_daemon_cmd.py::test_subprocess_registers_actual_python_pid tests/learning/agents/test_dspy_optimizer.py::test_importing_optimizer_does_not_load_optional_sdk tests/cli/test_digest_cmd.py::test_digest_process_does_not_exit_before_playback_finishes "tests/learning/routing/test_complexity.py::TestScoreComplexity::test_repeated_opening_word_does_not_block_scoring" -q --tb=short 2>&1 | grep -E "^E |FAILED|passed|failed" | head -30
' 2>&1 | grep -v "^┌\|^│\|^└"
