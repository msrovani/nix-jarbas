#!/usr/bin/env python3
"""JARBAS — autopilot de inteligência (Fase 7/5, model-fit runtime).

Fluxo por tarefa:
  1. CONTEXTO: `recall` no nsgdb — qual modelo foi usado/decidido antes
     para este propósito (continuidade de memória e conhecimento).
  2. GARANTIA: modelo presente no disco (ollama blobs = cache permanente)?
     Se não: candidatos = llmfit recomendado + fallbacks ollama-nativos do
     propósito → puxa o primeiro que couber (download medido por
     disk_size_gb do llmfit quando disponível).
  3. USO: `ollama chat` com o modelo + keep_alive por política de
     residência (emb/geral quentes; visao/codigo frios).
  4. CONTINUIDADE: registra episódio (L2) + decisão (L3 supersede) no
     nsgdb — o próximo ciclo lembr o porquê.

CLI:
  jarbas-intelligence.py --ensure <purpose>          # garante modelo no disco
  jarbas-intelligence.py --run "<tarefa>" --purpose <p> [--show]
  jarbas-intelligence.py --status                    # registry atual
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

# propósito → política
PURPOSES: Dict[str, Dict[str, Any]] = {
    "geral":  {"keep_alive": -1,   # quente: cérebro default sempre residente
               "fallbacks": ["qwen3:0.6b", "llama3.2:1b"]},
    "emb":    {"keep_alive": -1,   # quente: memória híbrida consulta sempre
               "fallbacks": ["nomic-embed-text"]},
    "reason": {"keep_alive": 1800,  # morno: 30min após o uso
               "fallbacks": ["qwen3:0.6b", "deepseek-r1:1.5b"]},
    "codigo": {"keep_alive": 0,    # frio: carrega, usa, descarrega (disco é o cache)
               "fallbacks": ["qwen2.5-coder:0.5b", "qwen2.5-coder:1.5b"]},
    "visao":  {"keep_alive": 0,    # frio
               "fallbacks": ["moondream", "llava-mini"]},
}


def _post(url: str, payload: Dict[str, Any], timeout: float = 600) -> Dict[str, Any]:
    req = urllib.request.Request(
        url, json.dumps(payload).encode(), {"Content-Type": "application/json"}
    )
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def ollama_models() -> List[str]:
    try:
        return [m["name"] for m in
                _post(f"{OLLAMA}/api/tags", {}, timeout=10).get("models", [])]
    except Exception:
        return []


def llmfit_top_for(purpose: str, cats: set) -> Optional[Dict[str, Any]]:
    """Melhor modelo do catálogo llmfit para as categorias do propósito."""
    cmd = [LLMFIT] if LLMFIT.endswith("llmfit") else [LLMFIT, "llmfit"]
    try:
        out = subprocess.run(cmd + ["recommend", "--json"], capture_output=True,
                             text=True, timeout=300)
        doc = json.loads(out.stdout)
    except Exception:
        return None
    best = None
    for m in doc.get("models", []):
        if m.get("category") in cats and m.get("fit_level") != "Incompatible":
            if best is None or m["score"] > best["score"]:
                best = m
    return best


def nsgdb() -> Any:
    from openjarvis.mcp.client import MCPClient
    from openjarvis.mcp.transport import StdioTransport

    transport = StdioTransport([NSGDB_BIN], env={
        "NEURAL_SGDB_DB": NSGDB_DB,
        "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas",
    })
    client = MCPClient(transport)
    client.initialize()
    return client


def recall_context(client: Any, purpose: str) -> Optional[Dict[str, Any]]:
    """CONTEXTO: o que o organismo já decidiu para este propósito?"""
    r = client.call_tool("recall", {
        "scope": "jarbas",
        "entities": [f"proposito/{purpose}"],
        "query": purpose,
        "k": 5,
        "format": "json",
    })
    hits = (r.get("structuredContent") or {}).get("hits", [])
    for h in hits:
        if (h.get("key") or "").startswith("md/L3/model-fit/"):
            try:
                return json.loads(h.get("text") or "{}")
            except ValueError:
                continue
    return None


def ensure(client: Any, purpose: str, apply: bool = True) -> Optional[str]:
    """GARANTIA: melhor modelo do propósito presente no disco (cache ollama)."""
    policy = PURPOSES[purpose]
    served = ollama_models()

    # 1. já residente/baixado?
    for fb in policy["fallbacks"]:
        for s in served:
            if s == fb or s.split(":")[0] == fb.split(":")[0]:
                print(f"[{purpose}] já no disco: {s}")
                # o julgamento AETHER vale mesmo já-presente (idempotente)
                verdict = aether_verdict(s, purpose)
                cap_authority = {"act": 160, "cite": 120,
                                 "propose": 60, "abstain": 60}.get(verdict, 100)
                _capacidade(client, s, purpose, verdict, cap_authority)
                return s

    # 2. contexto: decisão anterior no nsgdb?
    ctx = recall_context(client, purpose)
    if ctx:
        prev = (ctx.get("llmfit_recomendado") or {}).get("name")
        print(f"[{purpose}] contexto nsgdb: decisão anterior = {prev}")

    # 3. candidatos: llmfit (melhor p/ HW) + fallbacks ollama-nativos
    cats = {"Chat": {"Chat"}, "General": {"General"}, "Reasoning": {"Reasoning"},
            "Coding": {"Coding"}, "Multimodal": {"Multimodal"},
            "Embedding": {"Embedding"}}
    llmfit_best = llmfit_top_for(purpose, cats.get(purpose, set()))
    candidates = []
    if llmfit_best:
        candidates.append((llmfit_best["name"], llmfit_best.get("disk_size_gb"),
                           f"llmfit score {llmfit_best['score']} tps_est {llmfit_best['estimated_tps']}"))
    candidates += [(fb, None, "fallback ollama-nativo") for fb in policy["fallbacks"]]

    # 4. puxa o primeiro que baixar (disco = cache permanente do ollama)
    for name, disk_gb, why in candidates:
        print(f"[{purpose}] candidato: {name} ({why}, download ~{disk_gb}GB)")
        if not apply:
            return None
        if _pull(name):
            print(f"[{purpose}] baixado p/ disco (cache ollama): {name}")
            # AETHER julga + capacidades nas duas memórias (nsgdb + AETHER)
            verdict = aether_verdict(name, purpose)
            cap_authority = {"act": 160, "cite": 120,
                             "propose": 60, "abstain": 60}.get(verdict, 100)
            print(f"[{purpose}] AETHER: {verdict} → authority {cap_authority}")
            _capacidade(client, name, purpose, verdict, cap_authority)
            _register(client, purpose, name, "pull-aplicado", llmfit_best)
            return name
    print(f"[{purpose}] NENHUM candidato baixou")
    _register(client, purpose, None, "nenhum-baixou", llmfit_best)
    return None


# ── AETHER + nsgdb nas decisões: capacidades e entregas dos modelos ────────

AETHER_API = os.environ.get("OPENJARVIS_AETHER_URL", "http://127.0.0.1:8100")
AETHER_SGDB_DB = os.environ.get(
    "AETHER_SGDB_DB", "/var/lib/jarbas/aether-sgdb/memory.db"
)


def seed_aether_capacidade(model: str, purpose: str, tok_s_est: Any) -> bool:
    """Semeia a CAPACIDADE do modelo na memória do AETHER (visão sgdb).

    O aether-api segura o arquivo (um escritor por arquivo) → para um
    instante, semeia via mcp, religa. Roda como root (systemctl).
    """
    fact = (f"O modelo {model} serve como {purpose} neste hardware "
            f"(tps estimado {tok_s_est}).")
    try:
        subprocess.run(["systemctl", "stop", "aether-api"], check=False,
                       capture_output=True)
        from openjarvis.mcp.client import MCPClient
        from openjarvis.mcp.transport import StdioTransport

        t = StdioTransport([NSGDB_BIN], env={
            "NEURAL_SGDB_DB": AETHER_SGDB_DB,
            "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas",
        })
        c = MCPClient(t)
        c.initialize()
        r = c.call_tool("remember", {
            "memories": [{"text": fact, "type": "text"}],
            "scope_app": "AETHER",          # dims que o MemoryExpert consulta
            "scope_run": "org:1/run:0",
            "scope": "jarbas",
            "entities": ["capacidade", f"modelo/{model}"],
            "if_exists": "supersede",
        })
        sc = r.get("structuredContent") or {}
        for item in sc.get("results", []):
            k = item.get("storage_key")
            if k:
                c.call_tool("curate", {"op": "set_authority",
                                       "key": k, "authority": 160})
        t.close()
        subprocess.run(["systemctl", "start", "aether-api"], check=False,
                       capture_output=True)
        # aguarda o health (start é assíncrono)
        import time as _t
        for _ in range(20):
            _t.sleep(0.5)
            try:
                urllib.request.urlopen(f"{AETHER_API}/health", timeout=2)
                break
            except Exception:
                continue
        print(f"[aether] capacidade semeada: {fact[:70]}")
        return True
    except Exception as exc:
        print(f"[aether] seed falhou (degradado): {str(exc)[-120:]}")
        return False


def aether_verdict(model: str, purpose: str) -> str:
    """AETHER julga: o MemoryExpert recalla a capacidade e decide act/cite/abstain."""
    seed_aether_capacidade(model, purpose,
                           _llmfit_tps(model, purpose))
    try:
        req = urllib.request.Request(
            f"{AETHER_API}/v1/aether/agent",
            json.dumps({"query": f"melhor modelo para {purpose}?"}).encode(),
            {"Content-Type": "application/json"},
        )
        out = json.load(urllib.request.urlopen(req, timeout=60))
        verdict = out.get("action", "abstain")
        print(f"[aether] veredito: {verdict} | answer: {str(out.get('answer'))[:60]}")
        return verdict
    except Exception as exc:
        print(f"[aether] indisponível (degradado): {str(exc)[-100:]}")
        return "cite"  # nsgdb-only, authority média


def _llmfit_tps(model: str, purpose: str) -> Any:
    try:
        best = llmfit_top_for(purpose, {"Chat", "General", "Reasoning",
                                        "Coding", "Multimodal", "Embedding"})
        if best and best.get("name"):
            return best.get("estimated_tps")
    except Exception:
        pass
    return None


def _capacidade(client: Any, model: str, purpose: str, verdict: str,
                authority: int) -> None:
    """nsgdb: capacidade do modelo (L3, authority do veredito AETHER)."""
    record = {
        "modelo": model,
        "propósito": purpose,
        "verdict_aether": verdict,
        "capacidades": [purpose],
        "keep_alive_policy": PURPOSES[purpose]["keep_alive"],
        "disk_cache": "ollama blobs (/var/lib/ollama)",
    }
    client.call_tool("remember", {
        "text": json.dumps(record, ensure_ascii=False),
        "type": "json",
        "author": "system",
        "layer": "L3",
        "key": f"capacidade/{model.replace('/', '_').replace(':', '_')}",
        "scope": "jarbas",
        "entities": ["capacidade", f"modelo/{model}", f"proposito/{purpose}"],
        "if_exists": "supersede",
    })
    client.call_tool("curate", {"op": "set_authority", "key":
                                f"md/L3/capacidade/{model.replace('/', '_').replace(':', '_')}",
                                "authority": authority})


def entrega(client: Any, model: str, purpose: str, task: str,
            outcome: str, ok: bool) -> None:
    """nsgdb: ENTREGA (L2 episódico + L3 rastro) — tok/s e qualidade por modelo."""
    client.call_tool("remember", {
        "user": f"[{purpose}:{model}] {task}",
        "response": outcome or "(vazio)",
        "scope": "jarbas",
        "entities": [f"modelo/{model}", f"proposito/{purpose}",
                     "entrega", "auto-inteligencia"],
    })


def served_has(served: List[str], base: str) -> str:
    for s in served:
        if s == base or s.split(":")[0] == base.split(":")[0]:
            return s
    return base


def _pull(name: str) -> bool:
    try:
        subprocess.run(["ollama", "pull", name], check=True, timeout=3600,
                       capture_output=True, text=True)
        return True
    except Exception as exc:
        print(f"    pull falhou: {str(exc)[-120:]}")
        return False


def run(client: Any, purpose: str, task: str, show: bool = False) -> Optional[str]:
    """USO: executa a tarefa com o modelo do propósito (+ continuidade)."""
    model = ensure(client, purpose, apply=True)
    if not model:
        return None
    policy = PURPOSES[purpose]
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": task}],
        "stream": False,
        "keep_alive": policy["keep_alive"],
    }
    if purpose == "reason":
        payload["think"] = True
    resp = _post(f"{OLLAMA}/api/chat", payload, timeout=600)
    content = (resp.get("message") or {}).get("content", "")
    if show:
        print(content)
    # CONTINUIDADE: entrega L2 (tarefa+resposta verbatim, rastro do modelo)
    entrega(client, model, purpose, task, content, True)
    print(f"[{purpose}] executado com {model} "
          f"(keep_alive={policy['keep_alive']}; entrega L2 gravada)")
    return content


def _register(client: Any, purpose: str, name: Optional[str],
              action: str, llmfit_best: Optional[Dict[str, Any]]) -> None:
    policy = PURPOSES[purpose]
    record = {
        "propósito": purpose,
        "escolhido": name,
        "action": action,
        "keep_alive_policy": policy["keep_alive"],
        "llmfit": (llmfit_best or {}).get("name"),
        "llmfit_score": (llmfit_best or {}).get("score"),
        "llmfit_tps_est": (llmfit_best or {}).get("estimated_tps"),
        "disk_cache": "ollama blobs (/var/lib/ollama) — permanece p/ uso posterior",
    }
    client.call_tool("remember", {
        "text": json.dumps(record, ensure_ascii=False),
        "type": "json",
        "author": "system",
        "layer": "L3",
        "key": f"model-fit/{purpose}",
        "scope": "jarbas",
        "entities": ["model-fit", f"proposito/{purpose}"],
        "if_exists": "supersede",
    })


def status(client: Any) -> None:
    served = ollama_models()
    print(f"ollama serve: {served}")
    for purpose, policy in PURPOSES.items():
        ctx = recall_context(client, purpose)
        if ctx:
            ch = ctx.get("escolhido") or (ctx.get("llmfit_recomendado") or {}).get("name")
            print(f"[{purpose}] registry: {ch} | keep_alive {policy['keep_alive']}")
        else:
            print(f"[{purpose}] sem decisão registrada")


def main() -> int:
    client = nsgdb()
    args = sys.argv[1:]
    if "--status" in args:
        status(client)
        return 0
    if "--ensure" in args:
        purpose = args[args.index("--ensure") + 1]
        ensure(client, purpose, apply=True)
        return 0
    if "--run" in args:
        task = args[args.index("--run") + 1]
        purpose = "geral"
        if "--purpose" in args:
            purpose = args[args.index("--purpose") + 1]
        show = "--show" in args
        run(client, purpose, task, show=show)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
