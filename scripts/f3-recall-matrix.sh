#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

cd "$JARBAS_ROOT" && NSGDB_BIN="$NSGDB_BIN" OPENJARVIS_NSGDB_BIN="$NSGDB_BIN" nix develop --command bash -c 'cd OpenJarvis && uv run python - <<PYEOF
import os
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = os.environ["NSGDB_BIN"]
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
