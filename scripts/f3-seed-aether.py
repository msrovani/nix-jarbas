#!/usr/bin/env python3
"""Fase 3 — semeia fatos no sgdb visão do AETHER (antes do aether-api subir)."""
from __future__ import annotations

import os
import sys

from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server"
DB = "/var/lib/jarbas/aether-sgdb/memory.db"

transport = StdioTransport([BIN], env={
    "NEURAL_SGDB_DB": DB,
    "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas",
})
client = MCPClient(transport)
client.initialize()

facts = [
    "A capital do Brasil é Brasília.",
    "A capital da França é Paris.",
    "O AETHER é um coprocessador cognitivo que não usa backpropagation.",
    "O OpenJarvis é o córtex do organismo JARBAS.",
]
r = client.call_tool("remember", {
    "memories": [{"text": t, "type": "text"} for t in facts],
    # dims que o MemoryExpert do AETHER consulta: SgdbConfig default
    # (scope_app="AETHER") + wire::scope_run(ScopeId::new(1,0,1)) que na
    # verdade renderiza "org:1/run:0" (o debug do infer() confirmou)
    "scope_app": "AETHER",
    "scope_run": "org:1/run:0",
    "scope": "jarbas",
    "entities": ["fato", "fonte/seed-fase3"],
    "if_exists": "supersede",
})
sc = r.get("structuredContent") or {}
print("seed:", "wrote", sc.get("wrote"), "| skipped", sc.get("skipped"))

# Autoridade de OPERADOR (não é saída de LLM — doutrina: operador pode 160;
# 255 é HITL). Sem isso a coerência do AETHER não age (act exige >=128).
results = sc.get("results") or []
for item in results:
    key = item.get("storage_key")
    if key:
        c = client.call_tool("curate", {"op": "set_authority",
                                        "key": key, "authority": 160})
        print("authority:", key, "->", 160)
transport.close()
