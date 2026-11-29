#!/usr/bin/env python3
"""Fase 7/5 — model-fit MULTI-PROPÓSITO: a inteligência do JARBAS por função.

O organismo precisa de modelos DIFERENTES para funções diferentes. Usa
`llmfit recommend --json` (contrato estável) e escolhe o top de cada
categoria útil, medindo: score, tps estimado, tamanho de DOWNLOAD
(disk_size_gb) e memória.

Este script é o **único escritor** do registry versionado `model-fit/*` no
nsgdb (key=model-fit/<propósito>, if_exists=supersede). O runtime
`jarbas-intelligence.py` apenas CONSOME este registry — o ping-pong de
escrita supersede entre os dois scripts foi removido (W2-13).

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
from typing import Any, Dict, List, Optional

LLMFIT = os.environ.get("LLMFIT_BIN", "/home/nixos/.local/bin/llmfit")
NSGDB_BIN = os.environ.get(
    "OPENJARVIS_NSGDB_BIN",
    "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server",
)
NSGDB_DB = os.environ.get("OPENJARVIS_NSGDB_DB", "/var/lib/jarbas/nsgdb/memory.db")
OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")

# ── registry model-fit versionado (única fonte de verdade) ──────────────────
REGISTRY_SCHEMA = 2
REGISTRY_SCOPE = "jarbas"
REGISTRY_PREFIX = "model-fit/"
REGISTRY_INDEX_KEY = "model-fit/indice"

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


def registry_key(purpose: str) -> str:
    """Key canônica do registry para um propósito."""
    return f"{REGISTRY_PREFIX}{purpose}"


def build_record(
    purpose: str,
    spec: Dict[str, Any],
    chosen: Optional[Dict[str, Any]],
    hw: Dict[str, Any],
    served: List[str],
    action: str,
) -> Dict[str, Any]:
    """Monta o registro versionado — um único esquema para ambos os scripts."""
    return {
        "schema": REGISTRY_SCHEMA,
        "purpose": purpose,
        "categorias": sorted(spec["cats"]),
        "llmfit": (
            {
                "name": chosen.get("name"),
                "score": chosen.get("score"),
                "estimated_tps": chosen.get("estimated_tps"),
                "best_quant": chosen.get("best_quant"),
                "memory_required_gb": chosen.get("memory_required_gb"),
                "disk_size_gb": chosen.get("disk_size_gb"),
                "usable_context": chosen.get("usable_context"),
                "fit_level": chosen.get("fit_level"),
                "is_moe": chosen.get("is_moe"),
            }
            if chosen
            else None
        ),
        "ollama_atual": spec.get("ollama_atual"),
        "ollama_served": list(served),
        "hardware": dict(hw),
        "action": action,
    }


def normalise_record(record: Any) -> Optional[Dict[str, Any]]:
    """Aceita registros v1 (chaves em português) e o schema atual."""
    if not isinstance(record, dict):
        return None
    purpose = record.get("purpose") or record.get("propósito")
    if not purpose:
        return None
    llmfit_raw = (
        record.get("llmfit")
        or record.get("llmfit_recomendado")
        or record.get("llmfit_recommended")
        or {}
    )
    if not isinstance(llmfit_raw, dict):
        llmfit_raw = {}
    return {
        "schema": record.get("schema", 1),
        "purpose": purpose,
        "chosen": record.get("escolhido") or llmfit_raw.get("name"),
        "llmfit": {
            "name": llmfit_raw.get("name"),
            "score": llmfit_raw.get("score"),
            "estimated_tps": (
                llmfit_raw.get("estimated_tps")
                or llmfit_raw.get("tps_est")
            ),
            "disk_size_gb": (
                llmfit_raw.get("disk_size_gb")
                or llmfit_raw.get("download_gb")
            ),
        },
        "action": record.get("action"),
        "keep_alive": record.get("keep_alive_policy"),
        "hardware": record.get("hardware") or record.get("hw") or {},
        "raw": record,
    }


def read_registry(client: Any, purpose: str) -> Optional[Dict[str, Any]]:
    """CONSUMO do registry: lê `model-fit/<purpose>` via recall no nsgdb."""
    result = client.call_tool(
        "recall",
        {
            "scope": REGISTRY_SCOPE,
            "entities": ["model-fit", f"proposito/{purpose}"],
            "query": f"model-fit {purpose}",
            "k": 5,
            "format": "json",
        },
    )
    hits = ((result or {}).get("structuredContent") or {}).get("hits", [])
    for hit in hits:
        key = str(hit.get("key") or "")
        if not (
            key.startswith(f"md/L3/{REGISTRY_PREFIX}")
            or key.startswith(REGISTRY_PREFIX)
        ):
            continue
        try:
            record = json.loads(hit.get("text") or "{}")
        except (TypeError, ValueError):
            continue
        normalised = normalise_record(record)
        if normalised is not None and normalised["purpose"] == purpose:
            return normalised
    return None


def write_registry(client: Any, purpose: str, record: Dict[str, Any]) -> None:
    """ÚNICO ponto de escrita supersede do registry model-fit."""
    client.call_tool(
        "remember",
        {
            "text": json.dumps(record, ensure_ascii=False),
            "type": "json",
            "author": "system",
            "layer": "L3",
            "key": registry_key(purpose),
            "scope": REGISTRY_SCOPE,
            "entities": ["model-fit", f"proposito/{purpose}"],
            "if_exists": "supersede",  # continuidade: histórico fica no nsgdb
        },
    )


def write_index(client: Any, purposes: List[str], hw: Dict[str, Any]) -> None:
    """Índice leve para recall (escrito apenas pelo produtor do registry)."""
    client.call_tool(
        "remember",
        {
            "text": (
                f"Model registry JARBAS schema v{REGISTRY_SCHEMA}: propósitos "
                f"{sorted(purposes)} — keys model-fit/<propósito> "
                f"(supersede por ciclo), entities proposito/<p>; "
                f"HW {hw.get('cpu')} ram {hw.get('ram_gb')}GB "
                f"backend {hw.get('backend')}"
            ),
            "type": "text",
            "author": "system",
            "layer": "L3",
            "key": REGISTRY_INDEX_KEY,
            "scope": REGISTRY_SCOPE,
            "entities": ["model-fit"],
            "if_exists": "supersede",
        },
    )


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
        "NEURAL_SGDB_DEFAULT_SCOPE": REGISTRY_SCOPE,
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
        write_registry(
            client,
            purpose,
            build_record(purpose, spec, chosen, hw, served, action),
        )
        print(f"[{purpose}] {resumo(chosen)} | ação={action}")

    # índice do registry (continuidade de contexto para recall)
    write_index(client, list(purposes), hw)
    transport.close()
    print(f"nsgdb: registry model-fit/* v{REGISTRY_SCHEMA} atualizado (supersede por propósito)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
