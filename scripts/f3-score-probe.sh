#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

cd "$JARBAS_ROOT" && NSGDB_BIN="$NSGDB_BIN" OPENJARVIS_NSGDB_BIN="$NSGDB_BIN" nix develop --command bash -c 'cd OpenJarvis && uv run python - <<PYEOF
import os
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = os.environ["NSGDB_BIN"]
DB = "/var/lib/jarbas/aether-sgdb/memory.db"
t = StdioTransport([BIN], env={"NEURAL_SGDB_DB": DB, "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas"})
c = MCPClient(t); c.initialize()
r = c.call_tool("recall", {"query": "capital Brasil", "scope_app": "AETHER",
                           "scope_run": "org:1/run:1", "k": 8, "format": "json"})
for h in (r.get("structuredContent") or {}).get("hits", []):
    print("score:", h.get("score"), "| authority:", h.get("authority"), "|", (h.get("text") or "")[:45])
t.close()
PYEOF' 2>&1 | tail -3
