#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/engine/test_cloud.py::TestOpenRouterToolForwarding tests/agents/test_loop_guard.py::TestLoopGuard::test_identical_calls_blocked tests/cli/test_skill_run_security.py::test_default_deny_blocks_real_shell_before_dispatch tests/engine/test_cloud_atlascloud.py::TestAtlasCloudGenerate::test_tool_calls_are_normalised -q --tb=short 2>&1 | grep -E "^E |FAILED|passed|failed" | head -30
' 2>&1 | grep -v "^┌\|^│\|^└"
