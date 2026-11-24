#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest "tests/learning/routing/test_complexity.py::TestScoreComplexity::test_repeated_opening_word_does_not_block_scoring" tests/tools/test_tool_timeout.py -q 2>&1 | tail -5
' 2>&1 | grep -v "^┌\|^│\|^└"
