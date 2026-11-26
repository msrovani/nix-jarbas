#!/usr/bin/env python3
"""Fase 7/5 — model-fit runtime: o JARBAS escolhe o melhor modelo p/ o HW.

Usa `llmfit recommend --json` (contrato estável, docs/json-output.md) para
perfil de hardware + catálogo de modelos, filtra por categoria útil
(Chat/General/Reasoning), escolhe o top por score e:

1. compara com o modelo atualmente servido pelo ollama;
2. se diferente → `ollama pull <modelo>` (melhoria candidata — quarentena
   do ciclo F5 decide aplicar);
3. registra a escolha no nsgdb (hipocampo lembra o fit deste hardware).

Uso: uv run python ../scripts/f7-model-fit.py [--apply]
Sem --apply: apenas recomenda e registra (dry-run).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from typing import Any, Dict, List

LLMFIT = os.environ.get("LLMFIT_BIN", "/home/nixos/.local/bin/llmfit")
NSGDB_BIN = os.environ.get(
    "OPENJARVIS_NSGDB_BIN",
    "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server",
)
NSGDB_DB = os.environ.get("OPENJARVIS_NSGDB_DB", "/var/lib/jarbas/nsgdb/memory.db")
OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
USEFUL_CATEGORIES = {"Chat", "General", "Reasoning"}


def llmfit_recommend() -> Dict[str, Any]:
    # LLMFIT_BIN="uvx" → roda via uvx (live USB, sem install prévio)
    cmd = ([LLMFIT] if LLMFIT.endswith("llmfit") else [LLMFIT, "llmfit"])
    out = subprocess.run(
        cmd + ["recommend", "--json"],
        capture_output=True, text=True, timeout=300,
    )
    if out.returncode != 0:
        raise RuntimeError(f"llmfit recommend falhou: {out.stderr[-300:]}")
    return json.loads(out.stdout)


def ollama_models() -> List[str]:
    try:
        data = json.load(urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=10))
        return [m["name"] for m in data.get("models", [])]
    except Exception:
        return []


def ollama_pull(model: str) -> bool:
    try:
        subprocess.run(["ollama", "pull", model], timeout=1800, check=True)
        return True
    except Exception as exc:
        print(f"  pull falhou: {exc}")
        return False


def pick(recommend: Dict[str, Any]) -> Dict[str, Any] | None:
    """Top modelo ÚTIL (Chat/General/Reasoning) que caiba no HW."""
    for m in recommend.get("models", []):
        if m.get("category") in USEFUL_CATEGORIES and m.get("fit_level") not in (
            "Incompatible",
        ):
            return m
    return None


def main() -> int:
    apply = "--apply" in sys.argv
    rec = llmfit_recommend()
    system = rec.get("system", {})
    chosen = pick(rec)
    if chosen is None:
        print("nenhum modelo útil cabe neste hardware")
        return 1
    name = chosen["name"]
    served = ollama_models()
    has_base = any(s.startswith(name.split("/")[0]) for s in served) or name in served

    print(f"HW: {system.get('cpu_name')} | ram {system.get('total_ram_gb')}GB | "
          f"gpu {system.get('gpu_name')} {system.get('gpu_vram_gb')}GB | "
          f"backend {system.get('backend')}")
    print(f"recomendado: {name} | score {chosen['score']} | "
          f"tps_est {chosen['estimated_tps']} | quant {chosen.get('best_quant')} | "
          f"mem {chosen['memory_required_gb']}GB | fit {chosen['fit_level']}")
    print(f"ollama serve hoje: {served}")

    action = "ja-presente" if has_base else ("pull-aplicado" if apply else "pull-pendente")
    if not has_base and apply:
        action = "pull-aplicado" if ollama_pull(name) else "pull-falhou"

    # hipocampo: o organismo lembra o fit deste hardware
    from openjarvis.mcp.client import MCPClient
    from openjarvis.mcp.transport import StdioTransport

    transport = StdioTransport([NSGDB_BIN], env={
        "NEURAL_SGDB_DB": NSGDB_DB,
        "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas",
    })
    client = MCPClient(transport)
    client.initialize()
    record = {
        "hw": {"cpu": system.get("cpu_name"), "ram_gb": system.get("total_ram_gb"),
               "gpu": system.get("gpu_name"), "vram_gb": system.get("gpu_vram_gb"),
               "backend": system.get("backend")},
        "escolhido": {"name": name, "score": chosen["score"],
                      "tps_est": chosen["estimated_tps"],
                      "quant": chosen.get("best_quant"),
                      "mem_gb": chosen["memory_required_gb"]},
        "ollama_atual": served,
        "action": action,
    }
    client.call_tool("remember", {
        "text": json.dumps(record, ensure_ascii=False),
        "type": "json",
        "author": "system",
        "layer": "L3",
        "key": "model-fit/atual",
        "scope": "jarbas",
        "entities": ["model-fit", f"hw/{system.get('backend', 'cpu').lower()}"],
        "if_exists": "supersede",
    })
    transport.close()
    print(f"nsgdb: model-fit/atual registrado (action={action})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
