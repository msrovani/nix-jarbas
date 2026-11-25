#!/usr/bin/env bash
# Fase 6 — CYC94: ciclo F5 retroativo + commit_run F5 + health views
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS
echo "===== F6-CYCLE (F5 retro + commit_run + health) ====="

echo ""
echo "=== 1. F5 (ciclo executado) ==="
bash scripts/f5-cycle.sh 2>&1 | grep -vE "^warning"

echo ""
echo "=== 2. commit_run F5 RETROATIVO (ADR-0010: fim da tarefa atômica) ==="
nix develop --command bash -c 'cd OpenJarvis && OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server uv run python - <<PYEOF
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport
t = StdioTransport(["/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server"],
                   env={"NEURAL_SGDB_DB": "/var/lib/jarbas/nsgdb/memory.db", "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas"})
c = MCPClient(t); c.initialize()
r = c.call_tool("curate", {"op": "commit_run", "scope_run": "jarbas-f5",
    "facts": [{"text": "Fase 5 concluida: modelo qwen3:0.6b disponivel, gates 59 passed, organismo saudavel",
               "entities": ["projeto/jarbas", "mom/fact", "fase5/status"]}]})
print("commit_run F5:", r.get("structuredContent", {}).get("written", "ok"))
t.close()
PYEOF' 2>&1 | grep -v "^┌\|^│\|^└"

echo ""
echo "=== 3. HEALTH views (F6) ==="
nix develop --command bash -c 'cd OpenJarvis && OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server uv run python - <<PYEOF
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport
t = StdioTransport(["/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server"],
                   env={"NEURAL_SGDB_DB": "/var/lib/jarbas/nsgdb/memory.db", "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas"})
c = MCPClient(t); c.initialize()
for v in ("tensions", "staleness", "era"):
    r = c.call_tool("health", {"view": v})
    sc = r.get("structuredContent") or {}
    if v == "tensions":
        print("[tensions] open_conflicts=%s stale=%s unseen=%s" % (
            sc.get("open_conflicts", 0),
            len(sc.get("stale_candidates", []) or []),
            len(sc.get("unseen_scopes", []) or [])))
    elif v == "era":
        print("[era]", (sc.get("verdict", "?") + " | " + ", ".join(sc.get("model_ids", ["?"])))[:120])
    else:
        print("[staleness]", sc.get("note", ""), "count:", len(sc.get("items", []) or []))
t.close()
PYEOF' 2>&1 | grep -v "^┌\|^│\|^└"
