#!/usr/bin/env python3
"""Fase 4 — I2 demo/runner: recall(path=<arquivo>) injeta a regra certa.

Uso: uv run python ../scripts/f4-gate.py <caminho-do-arquivo>
Imprime a regra injetada e o comando de gate correspondente.
"""
from __future__ import annotations

import json
import os
import sys

from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = os.environ.get(
    "OPENJARVIS_NSGDB_BIN",
    "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server",
)
DB = os.environ.get(
    "OPENJARVIS_NSGDB_DB", "/var/lib/jarbas/nsgdb/memory.db"
)

GATE_FILES = {
    "g1332": "tests/tools/test_shell_exec.py",
    "g1173": "tests/gates/test_anticorpos_jarbas.py::test_g1173",
    "g1088": "tests/gates/test_anticorpos_jarbas.py::test_g1088",
    "g1172": "tests/gates/test_anticorpos_jarbas.py::test_g1172",
    "g1074": "tests/memory/test_nsgdb_adapter.py",
    "g1189": "tests/memory/test_nsgdb_adapter.py",
    "g472": "tests/gates/test_anticorpos_jarbas.py::test_g472",
    "g1175": "tests/gates/test_anticorpos_jarbas.py::test_g1175",
    "g1077": "tests/gates/test_anticorpos_jarbas.py::test_g1077",
    "g274": "tests/gates/test_anticorpos_jarbas.py::test_g274",
    "g1212": "tests/gates/test_anticorpos_jarbas.py::test_g1212",
    "g1062": "tests/gates/test_anticorpos_jarbas.py::test_g1062",
    "g475": "tests/gates/test_anticorpos_jarbas.py::test_g475",
    "g106211841211": "tests/gates/test_anticorpos_jarbas.py::test_g1062",
}


def main() -> int:
    if len(sys.argv) < 2:
        print("uso: f4-gate.py <arquivo> [mais arquivos...]")
        return 2
    transport = StdioTransport([BIN], env={
        "NEURAL_SGDB_DB": DB,
        "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas",
    })
    client = MCPClient(transport)
    client.initialize()

    gates: list[str] = []
    for path in sys.argv[1:]:
        r = client.call_tool("recall", {
            "path": path,
            "scope": "jarbas",
            "k": 8,
            "format": "json",
        })
        hits = (r.get("structuredContent") or {}).get("hits", [])
        print(f"── {path}")
        if not hits:
            print("   (nenhuma regra injetada — arquivo sem anticorpo)")
            continue
        for hit in hits:
            text = hit.get("text", "")
            import re

            m = re.search(r"GATE (G-\d+(?:/\d+)*)", text)
            gid = (m.group(1).replace("/", "").replace("-", "").lower()
                   if m else "g?")
            gates.append(gid)
            print(f"   [{gid}] {text[:150]}")
    transport.close()

    nodes = sorted({GATE_FILES[g] for g in gates if g in GATE_FILES})
    if nodes:
        print("── GATE:")
        print("uv run pytest " + " ".join(nodes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
