#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Instala websockify no venv do OpenJarvis e roda noVNC
set -u
cd "$JARBAS_ROOT"

echo "=== websockify no venv ==="
nix develop --command bash -c 'cd OpenJarvis && uv add websockify 2>&1 | tail -3'

echo ""
echo "=== rodando websockify (VNC 5900 → WebSocket 6080 + noVNC) ==="
nix develop --command bash -c 'cd OpenJarvis && nohup uv run websockify --web /tmp/novnc 6080 localhost:5900 </dev/null > /tmp/websockify.log 2>&1 & disown; echo WSPID=$!; sleep 3; kill -0 $! 2>/dev/null && echo WS-RODANDO || { echo WS-MORREU; cat /tmp/websockify.log; }'

echo ""
echo "════════════════════════════════════════════"
echo "  ABRE NO BROWSER: http://localhost:6080"
echo "════════════════════════════════════════════"
