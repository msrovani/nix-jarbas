#!/usr/bin/env bash
set -u
export PATH="/home/nixos/.local/bin:$PATH"
cd /mnt/c/Users/msrov/Documents/JARBAS
echo "=== llmfit --version ==="
llmfit --version
echo "=== llmfit recommend --json (top 3 p/ ESTE hw) ==="
nix develop --command bash -c '
llmfit recommend --json 2>/dev/null | python3 -c "
import json, sys
doc = json.load(sys.stdin)
s = doc.get(\"system\", {})
print(\"HW:\", s.get(\"cpu_name\"), \"| ram_gb:\", s.get(\"total_ram_gb\"),
      \"| gpu:\", s.get(\"gpu_name\"), s.get(\"gpu_vram_gb\"), \"| backend:\", s.get(\"backend\"))
for m in doc.get(\"models\", [])[:3]:
    print(\"-\", m[\"name\"], \"| score\", m[\"score\"], \"| tps_est\", m[\"estimated_tps\"],
          \"| fit\", m[\"fit_level\"], \"| quant\", m.get(\"best_quant\"),
          \"| mem\", m[\"memory_required_gb\"], \"GB | moe_offload\", m.get(\"moe_offloaded_gb\"))
"
' 2>&1 | grep -v "^┌\|^│\|^└"
