#!/usr/bin/env python3
"""Debug dos 3 gaps: create_only conflito, lexical em L3 json, rewrite same-key."""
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


def dump(label, r):
    sc = r.get("structuredContent")
    print(f"--- {label}: isError={r.get('isError')}")
    print(json.dumps(sc if sc is not None else r.get("content"), ensure_ascii=False)[:600])


payload = json.dumps({"trace_id": "t-1", "query": "Qual a capital do Brasil?",
                      "agent": "simple", "total_tokens": 7})
c.call_tool("remember", {
    "text": payload, "type": "json", "author": "system", "layer": "L3",
    "key": "trace-meta/t-1", "scope": "smoke",
    "entities": ["trace", "trace/t-1", "agent/simple"], "index_key": True,
    "create_only": True,
})
print("== A) create_only DUPLICADO (mesma key, texto igual):")
dump("create_only 2x", c.call_tool("remember", {
    "text": payload, "type": "json", "author": "system", "layer": "L3",
    "key": "trace-meta/t-1", "scope": "smoke",
    "entities": ["trace", "trace/t-1", "agent/simple"], "index_key": True,
    "create_only": True,
}))

print("== B) recall lexical puro (sem entities):")
dump("lexical", c.call_tool("recall", {
    "query": "capital Brasil", "scope": "smoke", "k": 5, "format": "json"}))

print("== C) rewrite same-key (sem create_only), muda payload:")
dump("rewrite", c.call_tool("remember", {
    "text": json.dumps({"trace_id": "t-1", "query": "x", "feedback": 0.9}),
    "type": "json", "author": "system", "layer": "L3",
    "key": "trace-meta/t-1", "scope": "smoke",
    "entities": ["trace", "trace/t-1", "agent/simple"], "index_key": True,
}))
dump("recall entity depois do rewrite", c.call_tool("recall", {
    "query": "", "scope": "smoke", "entities": ["trace/t-1"],
    "k": 20, "format": "json"}))

t.close()
