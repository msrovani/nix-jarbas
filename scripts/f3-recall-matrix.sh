#!/usr/bin/env bash
cd /mnt/c/Users/msrov/Documents/JARBAS && nix develop --command bash -c 'cd OpenJarvis && uv run python - <<PYEOF
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server"
DB = "/var/lib/jarbas/aether-sgdb/memory.db"

t = StdioTransport([BIN], env={"NEURAL_SGDB_DB": DB, "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas"})
c = MCPClient(t); c.initialize()

def probe(label, args):
    r = c.call_tool("recall", {**args, "query": "capital Brasil", "k": 8, "format": "json"})
    sc = r.get("structuredContent") or {}
    hits = sc.get("hits") or []
    texts = [ (h.get("text") or "")[:40] for h in hits ]
    print(f"{label}: {len(hits)} hits {texts}")

probe("A. como o expert faz (scope_app+run, sem scope)",
      {"scope_app": "AETHER", "scope_run": "org:1/run:1"})
probe("B. scope legado jarbas", {"scope": "jarbas"})
probe("C. scope_app so", {"scope_app": "AETHER"})
probe("D. all_scopes", {"all_scopes": True})
t.close()
PYEOF' 2>&1 | tail -6
