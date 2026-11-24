#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS && nix develop --command bash -c 'cd OpenJarvis && uv run python - <<PYEOF
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server"
DB = "/var/lib/jarbas/aether-sgdb/memory.db"
t = StdioTransport([BIN], env={"NEURAL_SGDB_DB": DB, "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas"})
c = MCPClient(t); c.initialize()
r = c.call_tool("recall", {"query": "capital Brasil", "scope_app": "AETHER",
                           "scope_run": "org:1/run:1", "k": 8, "format": "json"})
for h in (r.get("structuredContent") or {}).get("hits", []):
    print("score:", h.get("score"), "| authority:", h.get("authority"), "|", (h.get("text") or "")[:45])
t.close()
PYEOF' 2>&1 | tail -3
