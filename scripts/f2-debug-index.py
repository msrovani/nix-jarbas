#!/usr/bin/env python3
"""Debug: o que o lexical indexa (L3 text vs L3 json vs L2 episódico)?"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = os.environ["OPENJARVIS_NSGDB_BIN"]
DB = Path(tempfile.mkdtemp()) / "dbg.db"

t = StdioTransport([BIN], env={"NEURAL_SGDB_DB": str(DB),
                               "NEURAL_SGDB_DEFAULT_SCOPE": "smoke"})
c = MCPClient(t)
c.initialize()

# 1. L3 text
c.call_tool("remember", {"text": "girassol amarelo vogal", "type": "text",
                         "scope": "smoke", "entities": ["x/text"]})
# 2. L3 json
c.call_tool("remember", {"text": json.dumps({"animal": "girassol-vogal-j"}),
                          "type": "json", "author": "system", "layer": "L3",
                          "scope": "smoke", "entities": ["x/json"]})
# 3. L2 episódico
c.call_tool("remember", {"user": "girassol amarelo vogal-u",
                         "response": "resposta girassol-vogal-a",
                         "scope": "smoke", "entities": ["x/epi"]})

for q in ["girassol", "vogal-j", "vogal-u", "vogal-a"]:
    r = c.call_tool("recall", {"query": q, "scope": "smoke", "k": 5,
                               "format": "json"})
    sc = r.get("structuredContent") or {}
    hits = sc.get("hits") or []
    print(f"query '{q}': {len(hits)} hits ->",
          [h.get("key", "")[-28:] + ":" + (h.get("payload_type") or "?") for h in hits])

t.close()
