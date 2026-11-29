#!/usr/bin/env python3
"""Fase 2 — smoke do MCP do nsgdb: calibra shapes reais das respostas.

Roda com: uv run python /mnt/c/Users/msrov/Documents/JARBAS/scripts/f2-mcp-smoke.py
Requer: OPENJARVIS_NSGDB_BIN=<binario mcp_server>
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = os.environ["OPENJARVIS_NSGDB_BIN"]
DB = Path(tempfile.mkdtemp()) / "smoke.db"
SCOPE = "smoke"


def show(label: str, result: dict) -> None:
    sc = result.get("structuredContent")
    if sc is not None:
        print(f"--- {label} (structuredContent) ---")
        print(json.dumps(sc, ensure_ascii=False, indent=1)[:1200])
    else:
        print(f"--- {label} (content) ---")
        for c in result.get("content", []):
            print(c.get("text", "")[:900])


def main() -> None:
    env = {
        "NEURAL_SGDB_DB": str(DB),
        "NEURAL_SGDB_DEFAULT_SCOPE": SCOPE,
    }
    transport = StdioTransport([BIN], env=env)
    client = MCPClient(transport)
    caps = client.initialize()
    print("=== initialize caps:", json.dumps(caps)[:200])

    # 1. remember (fato L3)
    r = client.call_tool("remember", {
        "text": "Usuario prefere respostas concisas",
        "scope": SCOPE,
        "entities": ["user/fact", "source/auto"],
        "if_exists": "supersede",
    })
    show("remember fato", r)
    key1 = (r.get("structuredContent") or {}).get("key") or ""

    # 2. remember novo fato equivalente (supersede path)
    r = client.call_tool("remember", {
        "text": "Usuario prefere respostas concisas e diretas",
        "scope": SCOPE,
        "entities": ["user/fact", "source/auto"],
        "if_exists": "supersede",
    })
    show("remember supersede", r)

    # 3. recall por entities (list-all path)
    r = client.call_tool("recall", {
        "scope": SCOPE,
        "entities": ["user/fact"],
        "query": "",
        "k": 20,
        "pageSize": 20,
        "format": "json",
    })
    show("recall entities", r)

    # 4. remember EPISODICO (user+response → L2) com key cru + index_key
    r = client.call_tool("remember", {
        "user": "Qual a capital do Brasil?",
        "response": "Brasilia",
        "key": "trace/abc-123",
        "scope": SCOPE,
        "entities": ["trace", "agent/simple"],
        "index_key": True,
    })
    show("remember episodico L2", r)

    # 5. remember L3 json author=system (meta do trace)
    r = client.call_tool("remember", {
        "text": json.dumps({"trace_id": "abc-123", "total_tokens": 42,
                            "agent": "simple", "model": "qwen3"}),
        "type": "json",
        "author": "system",
        "layer": "L3",
        "key": "trace-meta/abc-123",
        "scope": SCOPE,
        "entities": ["trace", "agent/simple"],
        "index_key": True,
    })
    show("remember L3 json", r)

    # 6. get por key: explain
    if key1:
        r = client.call_tool("curate", {"op": "explain", "key": key1, "full": True})
        show("curate explain", r)

    # 7. get por query do key-token (index_key)
    r = client.call_tool("recall", {
        "query": "abc-123",
        "scope": SCOPE,
        "entities": ["trace"],
        "k": 5,
        "format": "json",
    })
    show("recall por key-token", r)

    # 8. feedback
    r = client.call_tool("curate", {
        "op": "feedback",
        "key": "md/L2/trace/abc-123",
        "positive": True,
        "amount": 0.2,
    })
    show("curate feedback", r)

    # 9. recall_temporal (at=)
    import time
    now = int(time.time() * 1000)
    r = client.call_tool("recall", {"at": now, "scope": SCOPE, "k": 5,
                                    "format": "json"})
    show("recall temporal", r)

    # 10. lexical search (busca full-text sobre L2/L3)
    r = client.call_tool("recall", {
        "query": "capital Brasil",
        "scope": SCOPE,
        "k": 5,
        "format": "json",
    })
    show("recall lexical", r)

    transport.close()
    print("=== SMOKE OK")


if __name__ == "__main__":
    sys.exit(main())
