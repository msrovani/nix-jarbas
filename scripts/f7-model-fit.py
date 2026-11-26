#!/usr/bin/env python3
"""Fase 7/5 — model-fit MULTI-PROPÓSITO: a inteligência do JARBAS por função.

O organismo precisa de modelos DIFERENTES para funções diferentes. Usa
`llmfit recommend --json` (contrato estável) e escolhe o top de cada
categoria útil, medindo: score, tps estimado, tamanho de DOWNLOAD
(disk_size_gb) e memória. Registro por propósito no nsgdb
(key=model-fit/<propósito>, supersede) — continuidade de memória,
conhecimento e contexto entre ciclos.

Propósitos do JARBAS:
  geral  → Chat/General      (chat do organismo)      ollama: qwen3:0.6b
  visao  → Multimodal        (imagens, OCR, telas)    ollama: —
  emb    → Embedding         (memória híbrida/densa)  ollama: nomic-embed-text
  reason → Reasoning         (raciocínio longo)       ollama: qwen3:0.6b
  codigo → Coding            (edição de código)       ollama: —

Uso: uv run python ../scripts/f7-model-fit.py [--apply] [--purpose geral,emb]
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

# propósito → (categorias llmfit, modelo ollama atual p/ esse propósito)
PURPOSES: Dict[str, Dict[str, Any]] = {
    "geral":  {"cats": {"Chat", "General"},
               "ollama_atual": "qwen3:0.6b"},
    "visao":  {"cats": {"Multimodal"},
               "ollama_atual": None},
    "emb":    {"cats": {"Embedding"},
               "ollama_atual": "nomic-embed-text"},
    "reason": {"cats": {"Reasoning"},
               "ollama_atual": "qwen3:0.6b"},
    "codigo": {"cats": {"Coding"},
               "ollama_atual": None},
}
ALL_CATS = set().union(*[v["cats"] for v in PURPOSES.values()])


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
        subprocess.run(["ollama", "pull", model], timeout=3600, check=True,
                       capture_output=True, text=True)
        return True
    except Exception as exc:
        print(f"    pull falhou ({model}): {str(exc)[-120:]}")
        return False


def top_por_categoria(models: List[Dict[str, Any]],
                      cats: set) -> Dict[str, Dict[str, Any]]:
    """Top 1 por categoria (score desc), apenas fit compatível."""
    best: Dict[str, Dict[str, Any]] = {}
    for m in models:
        cat = m.get("category", "")
        if cat not in cats or m.get("fit_level") == "Incompatible":
            continue
        if cat not in best or m["score"] > best[cat]["score"]:
            best[cat] = m
    return best


def resumo(m: Dict[str, Any]) -> str:
    return (f"{m['name']} | score {m['score']} | tps_est {m['estimated_tps']} | "
            f"quant {m.get('best_quant')} | mem {m['memory_required_gb']}GB | "
            f"download {m.get('disk_size_gb', '?')}GB | ctx {m.get('usable_context')}")


def main() -> int:
    apply = "--apply" in sys.argv
    only = None
    for a in sys.argv[1:]:
        if a.startswith("--purpose="):
            only = set(a.split("=", 1)[1].split(","))

    rec = llmfit_recommend()
    system = rec.get("system", {})
    served = ollama_models()
    print(f"HW: {system.get('cpu_name')} | ram {system.get('total_ram_gb')}GB | "
          f"gpu {system.get('gpu_name')} {system.get('gpu_vram_gb')}GB | "
          f"backend {system.get('backend')}")
    print(f"ollama serve: {served}")

    best_by_cat = top_por_categoria(rec.get("models", []), ALL_CATS)

    from openjarvis.mcp.client import MCPClient
    from openjarvis.mcp.transport import StdioTransport

    transport = StdioTransport([NSGDB_BIN], env={
        "NEURAL_SGDB_DB": NSGDB_DB,
        "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas",
    })
    client = MCPClient(transport)
    client.initialize()

    hw = {"cpu": system.get("cpu_name"), "ram_gb": system.get("total_ram_gb"),
          "gpu": system.get("gpu_name"), "vram_gb": system.get("gpu_vram_gb"),
          "backend": system.get("backend")}

    purposes = {k: v for k, v in PURPOSES.items() if only is None or k in only}
    for purpose, spec in purposes.items():
        # top entre as categorias do propósito
        cand = [best_by_cat[c] for c in spec["cats"] if c in best_by_cat]
        chosen = max(cand, key=lambda m: m["score"]) if cand else None
        if chosen is None:
            print(f"[{purpose}] nenhum modelo compatível neste HW")
            continue
        name = chosen["name"]
        served_for_purpose = spec["ollama_atual"] in served
        action = "ja-presente" if served_for_purpose else (
            "pull-aplicado" if apply and ollama_pull(name) else
            "pull-falhou" if apply else "pull-pendente")
        record = {
            "propósito": purpose,
            "categorias": sorted(spec["cats"]),
            "llmfit_recomendado": {
                "name": name, "score": chosen["score"],
                "tps_est": chosen["estimated_tps"],
                "quant": chosen.get("best_quant"),
                "mem_gb": chosen["memory_required_gb"],
                "download_gb": chosen.get("disk_size_gb"),
                "ctx_usable": chosen.get("usable_context"),
                "fit": chosen["fit_level"], "is_moe": chosen.get("is_moe"),
            },
            "ollama_atual": spec["ollama_atual"],
            "ollama_served": served,
            "hw": hw,
            "action": action,
        }
        client.call_tool("remember", {
            "text": json.dumps(record, ensure_ascii=False),
            "type": "json",
            "author": "system",
            "layer": "L3",
            "key": f"model-fit/{purpose}",
            "scope": "jarbas",
            "entities": ["model-fit", f"proposito/{purpose}"],
            "if_exists": "supersede",  # continuidade: histórico fica no nsgdb
        })
        print(f"[{purpose}] {resumo(chosen)} | ação={action}")

    # índice do registry (continuidade de contexto para recall)
    client.call_tool("remember", {
        "text": (f"Model registry JARBAS: propósitos {sorted(purposes)} — "
                 f"keys model-fit/<propósito> (supersede por ciclo), "
                 f"entities proposito/<p>; HW {hw['cpu']} ram {hw['ram_gb']}GB "
                 f"backend {hw['backend']}"),
        "type": "text",
        "author": "system",
        "layer": "L3",
        "key": "model-fit/indice",
        "scope": "jarbas",
        "entities": ["model-fit"],
        "if_exists": "supersede",
    })
    transport.close()
    print("nsgdb: registry model-fit/* atualizado (supersede por propósito)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
