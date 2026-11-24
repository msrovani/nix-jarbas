#!/usr/bin/env python3
"""Debug: batch remember com if_exists=supersede — segunda escrita."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = os.environ["OPENJARVIS_NSGDB_BIN"]
DB = Path(tempfile.mkdtemp()) / "debug.db"

transport = StdioTransport([BIN], env={
    "NEURAL_SGDB_DB": str(DB),
    "NEURAL_SGDB_DEFAULT_SCOPE": "smoke",
})
client = MCPClient(transport)
client.initialize()

args = {
    "memories": [{
        "text": "Prefere respostas concisas",
        "entities": ["user/fact", "source/auto", "ts/1700000000000"],
        "type": "text",
    }],
    "scope": "smoke",
    "if_exists": "supersede",
}
print("== primeira ==")
r = client.call_tool("remember", dict(args))
print(json.dumps(r.get("structuredContent") or r.get("content"), ensure_ascii=False)[:500])

args["memories"][0]["entities"] = ["user/fact", "source/auto", "ts/1700000001000"]
print("== segunda (texto igual) ==")
r = client.call_tool("remember", dict(args))
print(json.dumps(r.get("structuredContent") or r.get("content"), ensure_ascii=False)[:800])

print("== recall ==")
r = client.call_tool("recall", {"query": "", "scope": "smoke",
                                "entities": ["user/fact"], "k": 20,
                                "pageSize": 20, "format": "json"})
sc = r.get("structuredContent") or {}
print("hit_count:", sc.get("hit_count"))
for h in sc.get("hits", []):
    print(" -", h["key"], "|", h.get("provenance", {}).get("state"), "|", h.get("text")[:40])
transport.close()
