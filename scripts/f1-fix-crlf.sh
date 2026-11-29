#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 1 — normalizar line endings do clone (autocrlf do Windows gerou CRLF
# nos .sh -> testes quickstart/uninstall falham com "$'\r': command not found")
set -u
cd "$JARBAS_ROOT/OpenJarvis"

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
