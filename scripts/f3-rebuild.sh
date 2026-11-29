#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 3 — rebuild do organismo com aether-api + verificação das 4 portas
set -u
# W2-10: imports relativos exigem todos os module/*.nix em /etc/nixos/.
cp "$JARBAS_ROOT"/module/*.nix /etc/nixos/
# NX.1: implementacao unica em nix/modules/ (module/cortex-nix-ring.nix re-exporta).
install -d /etc/nixos/nix/modules
cp "$JARBAS_ROOT"/nix/modules/*.nix /etc/nixos/nix/modules/
# Superficie gerenciada: seed so quando ainda nao existe (nao sobrescreve estado aprovado).
[ -f /etc/nixos/ai-managed.nix ] || cp "$JARBAS_ROOT"/nix/modules/ai-managed.nix /etc/nixos/ai-managed.nix
export JARBAS_FRONTEND_DIR="$JARBAS_ROOT/OpenJarvis/frontend"
export JARBAS_NSGDB_BIN="$NSGDB_BIN"
export JARBAS_AETHER_BIN="$AETHER_API_BIN"
nixos-rebuild switch 2>&1 | tail -3
echo "=== units ==="
systemctl is-active aether-api jarvis-backend jarvis-frontend
sleep 5
echo "=== aether :8100 ==="
curl -s -m 10 http://127.0.0.1:8100/health | head -c 200; echo
echo "=== backend :8000 ==="
curl -s -m 10 http://127.0.0.1:8000/health; echo
echo "=== failed ==="
systemctl --failed --no-pager --no-legend | head -3
