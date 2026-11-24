#!/usr/bin/env bash
# Fase 1 — diagnostico de falhas do pytest (baseline)
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS

# entra no devshell e roda tudo dentro dele
nix develop --command bash -c '
set -u
cd OpenJarvis

echo "===== 1. ERROS DE IMPORT ====="
uv run pytest tests/analytics/test_opt_in.py tests/cli/test_preset_bind.py tests/server/test_daemon_lifecycle.py tests/server/test_research_planner.py tests/server/test_timezone_middleware.py tests/analytics/test_preferences.py -q 2>&1 | tail -40
'
