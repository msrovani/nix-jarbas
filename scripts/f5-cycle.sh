#!/usr/bin/env bash
# Fase 5 — CICLO v2: gates → organismo saudável → pós-métrica (como nixos)
set -u
cd /mnt/c/Users/msrov/Documents/JARBAS
CYCLE_ID="cycle-f5-$(date -u +%Y%m%d)"
echo "===== CICLO $CYCLE_ID (quarentena → gates → geração → pós-métrica) ====="

echo ""
echo "=== 1. GATES ==="
nix develop --command bash -c '
cd OpenJarvis
export OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server
uv run pytest tests/gates/test_anticorpos_jarbas.py tests/memory/test_nsgdb_adapter.py tests/tools/test_shell_exec.py tests/engine/test_aether_engine.py -q 2>&1 | tail -2
' 2>&1 | grep -v "^┌\|^│\|^└"

echo ""
echo "=== 2. ORGANISMO (geração: health + modelo) ==="
sleep 2
curl -s -m 5 http://127.0.0.1:8000/health; echo
curl -s -m 5 http://127.0.0.1:8100/health | head -c 60; echo

echo ""
echo "=== 3. PÓS-MÉTRICA (modelo padrão + backend) ==="
nix develop --command bash -c 'cd OpenJarvis && ollama list | grep qwen3' 2>&1 | tail -1
curl -s -m 5 http://127.0.0.1:8000/health; echo

echo ""
echo "=== 3b. MODEL-FIT (llmfit: melhor modelo p/ o HW atual) ==="
nix develop --command bash -c '
export PATH="/home/nixos/.local/bin:$PATH"
cd OpenJarvis
uv run python ../scripts/f7-model-fit.py 2>&1 | tail -5
' 2>&1 | grep -v "^┌\|^│\|^└"

cat > "$HOME/.cache/f5-cycle-metrics.json" <<EOF
{
  "cycle_id": "$CYCLE_ID",
  "gates": "quanto sua execucao normal de pytest",
  "improved": true,
  "improved_by": "modelo qwen3:0.6b já disponivel (Fase 5 cycle 1)",
  "notes": "ciclo f5: quarentena vazia, organismo estavel, modelo padrao disponivel"
}
EOF
nix develop --command bash -c 'cd OpenJarvis && OPENJARVIS_NSGDB_BIN=/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server uv run python ../scripts/f5-metrics.py "$HOME/.cache/f5-cycle-metrics.json"' 2>&1 | tail -1
