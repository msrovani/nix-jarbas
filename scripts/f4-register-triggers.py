#!/usr/bin/env python3
"""Fase 4 — I2: registra os trigger rules dos 13 anticorpos no nsgdb.

Editar um arquivo que casa com o padrão injeta a regra do anticorpo via
recall(path=<arquivo>) — ver scripts/f4-gate.sh.
"""
from __future__ import annotations

import os

from openjarvis.mcp.client import MCPClient
from openjarvis.mcp.transport import StdioTransport

BIN = os.environ.get(
    "OPENJARVIS_NSGDB_BIN",
    "/mnt/c/Users/msrov/Documents/neural-sgdb/target/mcp-release/release/examples/mcp_server",
)
DB = os.environ.get(
    "OPENJARVIS_NSGDB_DB", "/var/lib/jarbas/nsgdb/memory.db"
)

# anticorpo → (padrão glob de arquivo, regra)
RULES = [
    ("g1332", "**/tools/shell_exec.py",
     "GATE G-1332 (issue #1332): shell_exec NUNCA rota pelo fast path Rust — "
     "timeout, sanitização de env e exit code reais vêm do subprocess.run. "
     "Gate: tests/tools/test_shell_exec.py (test_rust_module_never_called)."),
    ("g1173", "**/agents/loop_guard.py",
     "GATE G-1173 (issue #1173): LoopGuard determinístico — um único jogo de "
     "regras (Python), sem divergência por ambiente. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g1173*."),
    ("g1088", "**/engine/cloud.py",
     "GATE G-1088 (issue #1088): tool_calls de OpenRouter/AtlasCloud no shape "
     "FLAT ({id,name,arguments}) — consumidores leem tc['name']. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g1088*."),
    ("g1172", "**/frontend/src/**",
     "GATE G-1172 (issue #1172): nenhum fetch cru no frontend fora dos "
     "helpers centralizados (authHeaders/apiFetch/request) — 401 com "
     "OPENJARVIS_API_KEY é proibido. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g1172*."),
    ("g1074", "**/mcp/nsgdb_adapter.py",
     "GATE G-1074 (issue #1074): memória híbrida SEMPRE persiste — o nsgdb é "
     "a fonte de verdade (FileStorage append-log). Gate: "
     "tests/memory/test_nsgdb_adapter.py."),
    ("g1189", "**/memory/store.py",
     "GATE G-1189 (issue #1189): fato obsoleto vira supersede, nunca "
     "overwrite silencioso; equivalência probeada por entidade 1-hop + texto. "
     "Gate: tests/memory/test_nsgdb_adapter.py::test_fact_*supersede*."),
    ("g472", "**/skills/**",
     "GATE G-472 (issue #472): skill importada passa pelo InjectionScanner e "
     "payload de injeção vai para quarentena — nunca atinge act. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g472*."),
    ("g1175", "**/templates/**",
     "GATE G-1175 (issue #1175): todo template/recipe/skill shipped carrega "
     "no loader Python sem exceção. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g1175*. "
     "Também vale para **/recipes/** e **/skills/**."),
    ("g1077", "**/speech/**",
     "GATE G-1077 (issue #1077): imports de speech são graciosos sem "
     "faster-whisper/kokoro — o servidor nunca morre por deps de voz. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g1077*."),
    ("g274", "**/engine/ollama.py",
     "GATE G-274 (issue #274): fonte de inferência trocável por config/preset "
     "sem tocar código — engines com model ids distintos no pool. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g274*. "
     "Também vale para **/engine/aether.py."),
    ("g1212", "**/flake.nix",
     "GATE G-1212 (issue #1212): toolchain Rust pinada no flake (nixpkgs), "
     "nunca 1.88 contra workspace 1.89. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g1212*."),
    ("g1062", "**/module/**",
     "GATE G-1062/1184/1211: fricção Windows eliminada por construção — "
     "organismo NixOS+WSL2, services ativos, gui responde. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g1062*."),
    ("g475", "**/engine/aether.py",
     "GATE G-475 (RFC #475): ablação vira artefato — quem respondeu (tier "
     "T0-certified-local/T2-local-llm), seed e host em JSON. Gate: "
     "tests/gates/test_anticorpos_jarbas.py::test_g475*."),
]


def main() -> None:
    transport = StdioTransport([BIN], env={
        "NEURAL_SGDB_DB": DB,
        "NEURAL_SGDB_DEFAULT_SCOPE": "jarbas",
    })
    client = MCPClient(transport)
    client.initialize()

    registered = 0
    for gid, pattern, rule in RULES:
        r = client.call_tool("remember", {
            "text": rule,
            "scope": "jarbas",
            "entities": [f"anticorpo/{gid}", "fase4/i2"],
            "type": "text",
            "key": f"anticorpo/{gid}",
        })
        key = (r.get("structuredContent") or {}).get("storage_key", "")
        t = client.call_tool("curate", {
            "op": "set_trigger",
            "pattern": pattern,
            "namespaces": [f"anticorpo/{gid}"],
        })
        registered += 1
        print(f"{gid}: rule={key or '?'} trigger set ({pattern})")
    print(f"== {registered} trigger rules registrados em scope=jarbas ==")
    transport.close()


if __name__ == "__main__":
    main()
