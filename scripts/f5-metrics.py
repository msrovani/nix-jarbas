#!/usr/bin/env python3
"""Fase 5 — f5-cycle: grava métricas do ciclo (PÓS-MÉTRICA para o nsgdb).

Uso: uv run python ../scripts/f5-metrics.py <arquivo_json>
Formato: {"cycle_id", "gates": "PASS/FAIL", "tok_s": float,
         "ollama_models": [...], "action": "melhorou/piorou/sem_melhoria"}
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict

from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = os.environ.get(
    "OPENJARVIS_NSGDB_BIN",
    "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server",
)
DB = os.environ.get("OPENJARVIS_NSGDB_DB", "/var/lib/jarbas/nsgdb/memory.db")


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else ""
    data: Dict[str, Any] = {}
    if path:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)

    transport = StdioTransport([BIN], env={
        "NEURAL_SGDB_DB": DB,
        "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas",
    })
    client = MCPClient(transport)
    client.initialize()
    r = client.call_tool("remember", {
        "text": json.dumps(data, ensure_ascii=False, indent=1),
        "scope": "jarbas",
        "entities": ["fase5/metrica", "organismo/metrica"],
        "type": "json",
        "author": "system",
        "layer": "L3",
        "key": f"metrica/ciclo-{data.get('cycle_id', 'noid')}",
        "index_key": True,
    })
    key = (r.get("structuredContent") or {}).get("storage_key", "")
    print("metrica gravada:", key)
    transport.close()


if __name__ == "__main__":
    main()
