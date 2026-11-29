#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 6 — CYC94: ciclo F5 retroativo + commit_run F5 + health views
# W1-01: status de cada etapa capturado antes de filtrar a saída.
set -euo pipefail
cd "$JARBAS_ROOT"
LOG="$(mktemp)"
trap 'rm -f "$LOG"' EXIT
echo "===== F6-CYCLE (F5 retro + commit_run + health) ====="

echo ""
echo "=== 1. F5 (ciclo executado) ==="
set +e
bash scripts/f5-cycle.sh > "$LOG" 2>&1
rc=$?
set -e
grep -vE "^warning" "$LOG" || true
[ "$rc" -eq 0 ] || exit "$rc"

echo ""
echo "=== 2. commit_run F5 RETROATIVO (ADR-0010: fim da tarefa atômica) ==="
set +e
NSGDB_BIN="$NSGDB_BIN" OPENJARVIS_NSGDB_BIN="$NSGDB_BIN" nix develop --command bash -c 'cd OpenJarvis && uv run python - <<PYEOF
import os
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport
t = StdioTransport([os.environ["NSGDB_BIN"]],
                   env={"NEURAL_SGDB_DB": "/var/lib/jarbas/nsgdb/memory.db", "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas"})
c = MCPClient(t); c.initialize()
r = c.call_tool("curate", {"op": "commit_run", "scope_run": "jarbas-f5",
    "facts": [{"text": "Fase 5 concluida: modelo qwen3:0.6b disponivel, gates 59 passed, organismo saudavel",
               "entities": ["projeto/jarbas", "mom/fact", "fase5/status"]}]})
print("commit_run F5:", r.get("structuredContent", {}).get("written", "ok"))
t.close()
PYEOF' > "$LOG" 2>&1
rc=$?
set -e
grep -v "^┌\|^│\|^└" "$LOG" || true
[ "$rc" -eq 0 ] || exit "$rc"

echo ""
echo "=== 3. HEALTH views (F6) ==="
set +e
NSGDB_BIN="$NSGDB_BIN" OPENJARVIS_NSGDB_BIN="$NSGDB_BIN" nix develop --command bash -c 'cd OpenJarvis && uv run python - <<PYEOF
from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport
t = StdioTransport([os.environ["NSGDB_BIN"]],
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
PYEOF' > "$LOG" 2>&1
rc=$?
set -e
grep -v "^┌\|^│\|^└" "$LOG" || true
exit "$rc"
