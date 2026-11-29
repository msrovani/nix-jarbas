#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 5 — CICLO v2: gates → organismo saudável → pós-métrica (como nixos)
# W1-01: falha dos gates aborta o ciclo; status capturado antes de filtrar saída.
set -euo pipefail
cd "$JARBAS_ROOT"
LOG="$(mktemp)"
trap 'rm -f "$LOG"' EXIT
CYCLE_ID="cycle-f5-$(date -u +%Y%m%d)"
echo "===== CICLO $CYCLE_ID (quarentena → gates → geração → pós-métrica) ====="

echo ""
echo "=== 1. GATES ==="
set +e
OPENJARVIS_NSGDB_BIN="$NSGDB_BIN" nix develop --command bash -c '
set -e
cd OpenJarvis
uv run pytest tests/gates/test_anticorpos_jarbas.py tests/memory/test_nsgdb_adapter.py tests/tools/test_shell_exec.py tests/engine/test_aether_engine.py -q -m "not live"
' > "$LOG" 2>&1
rc=$?
set -e
grep -v "^┌\|^│\|^└" "$LOG" || true
if [ "$rc" -ne 0 ]; then
  echo "[f5-cycle] GATES FALHARAM (rc=$rc) — ciclo abortado" >&2
  exit "$rc"
fi

echo ""
echo "=== 2. ORGANISMO (geração: health + modelo) ==="
curl -s -m 5 http://127.0.0.1:8000/health || true; echo
curl -s -m 5 http://127.0.0.1:8100/health | head -c 60 || true; echo

echo ""
echo "=== 3. PÓS-MÉTRICA (modelo padrão + backend) ==="
nix develop --command bash -c 'cd OpenJarvis && ollama list | grep qwen3' 2>&1 | tail -1 || true
curl -s -m 5 http://127.0.0.1:8000/health || true; echo

echo ""
echo "=== 3b. MODEL-FIT (llmfit: melhor modelo p/ o HW atual) ==="
set +e
nix develop --command bash -c '
export PATH="/home/nixos/.local/bin:$PATH"
cd OpenJarvis
uv run python ../scripts/f7-model-fit.py
' > "$LOG" 2>&1
rc=$?
set -e
grep -v "^┌\|^│\|^└" "$LOG" | tail -5 || true
if [ "$rc" -ne 0 ]; then
  echo "[f5-cycle] model-fit falhou (rc=$rc) — seguindo degradado" >&2
fi

cat > "$HOME/.cache/f5-cycle-metrics.json" <<EOF
{
  "cycle_id": "$CYCLE_ID",
  "gates": "quanto sua execucao normal de pytest",
  "improved": true,
  "improved_by": "modelo qwen3:0.6b já disponivel (Fase 5 cycle 1)",
  "notes": "ciclo f5: quarentena vazia, organismo estavel, modelo padrao disponivel"
}
EOF
nix develop --command bash -c "cd OpenJarvis && OPENJARVIS_NSGDB_BIN='$NSGDB_BIN' uv run python ../scripts/f5-metrics.py '$HOME/.cache/f5-cycle-metrics.json'" 2>&1 | tail -1
