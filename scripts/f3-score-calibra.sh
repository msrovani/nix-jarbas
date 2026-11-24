#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS && nix develop --command bash -c 'cd OpenJarvis && uv run python - <<PYEOF
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server"
DB = "/var/lib/jarbas/aether-sgdb/memory.db"
t = StdioTransport([BIN], env={"NEURAL_SGDB_DB": DB, "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas"})
c = MCPClient(t); c.initialize()
for q in ["Qual é a capital do Brasil?", "Qual a previsão do tempo amanhã?", "zzzinexistente"]:
    r = c.call_tool("recall", {"query": q, "scope_app": "AETHER",
                               "scope_run": "org:1/run:0", "k": 8, "format": "json"})
    hits = (r.get("structuredContent") or {}).get("hits", [])
    print(f"{q[:35]!r}: {len(hits)} hits, scores:",
          [round(h.get("score", 0), 2) for h in hits])
t.close()
PYEOF' 2>&1 | tail -3
