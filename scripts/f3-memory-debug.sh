#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

journalctl -u aether-api --since '5 minutes ago' --no-pager 2>/dev/null | tail -12
echo "=== probe: query com outro token ==="
curl -s -m 15 -X POST http://127.0.0.1:8100/v1/aether/agent \
  -H 'Content-Type: application/json' \
  -d '{"query":"capital do Brasil"}'; echo
echo "=== sgdb da visão AETHER: recall direto ==="
cd "$JARBAS_ROOT" && NSGDB_BIN="$NSGDB_BIN" OPENJARVIS_NSGDB_BIN="$NSGDB_BIN" nix develop --command bash -c 'cd OpenJarvis && python3 - <<PYEOF
import os
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport
t = StdioTransport([os.environ["NSGDB_BIN"]],
                   env={"NEURAL_SGDB_DB": "/var/lib/jarbas/aether-sgdb/memory.db",
                        "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas"})
c = MCPClient(t); c.initialize()
r = c.call_tool("recall", {"query": "capital Brasil", "scope": "jarbas", "k": 5, "format": "json"})
sc = r.get("structuredContent") or {}
print("hit_count:", sc.get("hit_count"))
for h in sc.get("hits", []):
    print(" -", h.get("text"))
t.close()
PYEOF' 2>&1 | tail -6
