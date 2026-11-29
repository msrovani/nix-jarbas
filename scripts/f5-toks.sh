#!/usr/bin/env bash
# W2-10: zero caminho hardcoded — raizes derivadas do diretorio do script.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JARBAS_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
AETHER_DIR="${AETHER_DIR:-$JARBAS_ROOT/../AETHER}"
AETHER_API_BIN="${AETHER_API_BIN:-$AETHER_DIR/target/release/aether-api}"
NSGDB_DIR="${NSGDB_DIR:-$JARBAS_ROOT/../neural-sgdb}"
NSGDB_BIN="${NSGDB_BIN:-$NSGDB_DIR/target/mcp-release/release/examples/mcp_server}"

# Fase 5 — benchmark: tok/s real do ollama (metric do gate F5)
set -u
cd "$JARBAS_ROOT"
nix develop --command bash -c '
sleep 6
python3 - <<PYEOF
import json, urllib.request, time

tags = json.load(urllib.request.urlopen("http://127.0.0.1:11434/api/tags"))
model = tags["models"][0]["name"]
print("modelo:", model)

payload = json.dumps({
    "model": model,
    "prompt": "Desenhe um céu estrelado de forma poética, bem longa, descrevendo o cenário à noite, pássaros e vento em 3 parágrafos detalhados.",
    "stream": False,
    "options": {"num_ctx": 2048, "temperature": 0.7},
}).encode()
req = urllib.request.Request("http://127.0.0.1:11434/api/generate", payload)
t0 = time.perf_counter()
resp = json.load(urllib.request.urlopen(req, timeout=600))
elapsed = time.perf_counter() - t0

eval_count = resp.get("eval_count", 0)
total_duration_s = resp.get("total_duration", 0) / 1e9
toks = (eval_count / total_duration_s) if total_duration_s else 0
print(f"wall: {elapsed:.2f}s | gen_eval: {eval_count} | tok/s: {toks:.1f}")
pe = resp.get("prompt_eval_count", 0)
print(f"prompt tokens aprox: {pe}")
PYEOF
' 2>&1 | grep -v "^┌\|^│\|^└"
