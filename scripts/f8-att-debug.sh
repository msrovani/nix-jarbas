#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS
nix develop --command bash -c '
cd OpenJarvis
uv run pytest tests/connectors/test_pipeline_attachments.py::test_no_attachments_no_regression -q --tb=short 2>&1 | grep -E "^E |FAILED|assert" | head -10
' 2>&1 | grep -v "^┌\|^│\|^└"
