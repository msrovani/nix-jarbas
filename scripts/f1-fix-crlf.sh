#!/usr/bin/env bash
# Fase 1 — normalizar line endings do clone (autocrlf do Windows gerou CRLF
# nos .sh -> testes quickstart/uninstall falham com "$'\r': command not found")
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS/OpenJarvis

echo "=== antes ==="
grep -c $'\r' scripts/quickstart.sh scripts/install/jarvis-uninstall.sh 2>/dev/null || true
ls -la .gitattributes 2>/dev/null || echo "(sem .gitattributes)"

git config core.autocrlf false
git checkout-index -f -a

echo "=== depois ==="
grep -c $'\r' scripts/quickstart.sh scripts/install/jarvis-uninstall.sh 2>/dev/null || echo "0 (sem CR)"
echo "=== git status (deve estar limpo) ==="
git status --porcelain | head -5
echo "=== bash -n quickstart ==="
bash -n scripts/quickstart.sh && echo "PARSE OK"
