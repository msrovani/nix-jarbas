#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS && nix develop --command bash -c 'cd OpenJarvis && uv run python - <<PYEOF
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport
t = StdioTransport(["/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server"],
                   env={"NEURAL_SGDB_DB": "/var/lib/jarbas/aether-sgdb/memory.db",
                        "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas"})
c = MCPClient(t); c.initialize()
r = c.call_tool("recall", {"query": "capital Brasil", "scope": "jarbas", "k": 5, "format": "json"})
sc = r.get("structuredContent") or {}
print("hit_count:", sc.get("hit_count"))
for h in sc.get("hits", []):
    print(" -", (h.get("text") or "")[:70])
t.close()
PYEOF' 2>&1 | tail -6
