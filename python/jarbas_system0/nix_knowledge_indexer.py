"""Indexador da base de conhecimento Nix no nsgdb (Engrenagem 1 do OPAR).

Extraí a **verdade exata da geração atual** em duas fontes:

1. ``options.json`` — catálogo oficial de opções do ``nixpkgs`` pinado no
   ``flake.lock`` (nome, tipo Nix, default e descrição). Gerado por::

       nix-build '<nixpkgs/nixos>' -A optionsJSON --no-out-link
       # → $(result)/share/nixos/options.json

   ou, no hospedeiro já reconstruído, ``/run/current-system/share/nixos/
   options.json``. O JARBAS consulta este índice **antes** de gerar
   qualquer ``.nix`` — é o antídoto contra alucinação de opções
   (``services.*``, ``hardware.*``) de versões antigas do nixpkgs.

2. ``nix/modules/*.nix`` — módulos canônicos do repo (``ai-managed.nix``,
   ``cortex-nix-ring.nix``), indexados com os caminhos de atributo que
   declaram (o mesmo extrator linear do gate NX.1).

Todo registro entra com ``authority=96`` (docs lidas): só configuração
verificada por ``build-vm`` + ``switch`` sobe a 200 — e a promoção é
explícita (``NixSelfRepairLoop.mark_verified``), nunca automática.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable

from .nix_memory import (
    AUTHORITY_DOCS,
    NixMemoryBackend,
    default_backend,
    format_hits,
)

#: Chaves de opção do JARBAS, de alta para o recall (mesma partição usada
#: pela UI do HUD e pelo roteamento System-1).
RECALL_ENTITIES = (
    "nix-option",
    "nix-module",
    "nix-recipe",
    "nix-patch",
    "nix-antipattern",
)

#: Diretórios canônicos onde o options.json costuma estar no hospedeiro.
DEFAULT_OPTIONS_PATHS = (
    Path("/run/current-system/share/nixos/options.json"),
    Path("/etc/nixos/result/share/nixos/options.json"),
)


def locate_options_json(explicit: str | os.PathLike[str] | None = None) -> Path | None:
    """Resolve o caminho do ``options.json`` (explicit → env → defaults)."""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("JARBAS_NIX_OPTIONS_JSON", "").strip()
    if env:
        candidates.append(Path(env))
    candidates.extend(DEFAULT_OPTIONS_PATHS)
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:  # pragma: no cover - fs hostil
            continue
    return None


def _coerce_scalar(value: Any) -> str:
    """Normaliza default/example do options.json em texto curto e seguro."""
    if value is None:
        return ""
    if isinstance(value, dict):
        inner = value.get("text")
        if isinstance(inner, str) and inner.strip():
            # ``{"_type": "literalExpression", "text": "[ pkgs.hello ]"}``
            return " ".join(inner.split())
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return " ".join(_coerce_scalar(v) for v in value).strip()
    text = str(value)
    return " ".join(text.split())


def _coerce_description(value: Any) -> str:
    if isinstance(value, list):
        value = " ".join(str(part) for part in value)
    text = _coerce_scalar(value)
    # Primeiras frases bastam para o recall; o schema completo é o JSON.
    return text[:240]


def option_text(name: str, meta: dict[str, Any]) -> str:
    """One-liner de opção: ``name : type (default: X) — descrição``."""
    kind = _coerce_scalar(meta.get("type")) or "?"
    default = _coerce_scalar(meta.get("default"))
    desc = _coerce_description(meta.get("description") or meta.get("descriptionMd5") or "")
    head = f"{name} : {kind}"
    if default:
        head += f" (default: {default})"
    if desc:
        head += f" — {desc}"
    return head


def option_domain(name: str) -> str:
    """Domínio do recall = primeiro segmento do caminho de atributo."""
    return (name.split(".", 1)[0] or "misc").lower()


def load_options_json(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Carrega e valida minimamente o ``options.json`` do nixpkgs."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("options.json deve ser um objeto {option: meta}")
    return raw


def index_options_json(
    backend: NixMemoryBackend,
    path: str | os.PathLike[str],
) -> tuple[int, int]:
    """Indexa cada opção no nsgdb. Devolve ``(indexadas, lidas)``.

    Cada opção vira uma memória L3 com key determinística
    ``nix-option/<nome>`` — re-indexar após um ``switch`` supersede a
    versão anterior em vez de duplicar.
    """
    options = load_options_json(path)
    indexed = 0
    for name in sorted(options):
        meta = options[name]
        if not isinstance(meta, dict):
            continue
        domain = option_domain(name)
        segments = name.split(".")
        entities = ["nix-option", f"domain/{domain}"]
        if len(segments) > 1:
            entities.append(f"opt/{segments[0]}.{segments[1]}")
        if backend.remember(
            f"nix-option/{name}",
            option_text(name, meta),
            entities,
            authority=AUTHORITY_DOCS,
        ):
            indexed += 1
    return indexed, len(options)


def _module_entities(stem: str, attr_paths: Iterable[str]) -> list[str]:
    domains = {option_domain(p) for p in attr_paths} or {"misc"}
    entities = ["nix-module", f"module/{stem}"]
    entities.extend(sorted(f"domain/{d}" for d in domains))
    return list(dict.fromkeys(entities))


def index_modules(
    backend: NixMemoryBackend,
    module_dir: str | os.PathLike[str],
    *,
    max_text: int = 4000,
) -> int:
    """Indexa módulos ``*.nix`` do repo como padrões canônicos.

    O texto indexado é o cabeçalho do módulo (docstring/comentários) mais a
    lista de caminhos de atributo que ele declara — o suficiente para o
    recall associativo achar o módulo certo dado um estímulo de hardware ou
    de serviço, sem gastar tokens do System-2 relendo o arquivo.
    """
    from .nix_ring_gate import _extract_attr_paths

    root = Path(module_dir)
    indexed = 0
    for path in sorted(root.glob("*.nix")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        attrs = _extract_attr_paths(text)
        head = "\n".join(text.splitlines()[:40])
        body = f"módulo nix-jarbas {path.name}\n{head}"
        if attrs:
            body += "\ndeclares: " + ", ".join(dict.fromkeys(attrs))
        entities = _module_entities(path.stem, attrs)
        if backend.remember(
            f"nix-module/{path.stem}", body[:max_text], entities
        ):
            indexed += 1
    return indexed


def recall_context(
    backend: NixMemoryBackend,
    query: str,
    *,
    k: int = 8,
    domains: Iterable[str] | None = None,
    include_antipatterns: bool = True,
) -> str:
    """Contexto de síntese: opções + receitas + módulos (+ anti-patterns).

    Chamado **antes** de qualquer geração (Fase 2 do OPAR: consulta
    associativa antes de acionar a LLM). Anti-patterns são anexados por
    último porque realimentam o erro que o avaliador Nix devolveu.
    """
    wanted = [f"domain/{d}" for d in (domains or ())]
    sections: list[str] = []
    for entity in ("nix-option", "nix-recipe", "nix-module"):
        ents = [entity] + (wanted if wanted else [])
        hits = backend.recall(query, ents, k=k)
        if hits:
            sections.append(format_hits(hits))
    if include_antipatterns:
        hits = backend.recall(query, ["nix-antipattern"], k=3)
        if hits:
            sections.append("anti-patterns conhecidos:\n" + format_hits(hits))
    return "\n".join(section for section in sections if section.strip())


def stats(backend: NixMemoryBackend) -> dict[str, int]:
    """Censo da base (por entidade) — usado pelo CLI e pelo HUD."""
    out: dict[str, int] = {}
    for entity in RECALL_ENTITIES:
        out[entity] = len(backend.recall("", [entity], k=10000))
    return out


def promote_verified(backend: NixMemoryBackend, key: str) -> bool:
    """Promove um registro a ``AUTHORITY_VERIFIED`` (200).

    Só o chamador decide *quando* promover: o patch precisa ter passado por
    ``build-vm`` + ``switch`` com NOSD_SCORE saudável. O indexador apenas
    expõe a operação com o contrato de autoridade correto.
    """
    from .nix_memory import AUTHORITY_VERIFIED

    return backend.set_authority(key, AUTHORITY_VERIFIED)


# ── CLI ──────────────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jarbas_system0.nix_knowledge_indexer",
        description="Indexa options.json + módulos do repo no nsgdb (Engrenagem 1).",
    )
    parser.add_argument("--memory-db", default=None, help="fallback JSONL (default $JARBAS_NIX_MEMORY_DB)")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("index-options", help="indexa options.json da geração ativa")
    sp.add_argument("path", nargs="?", default=None)
    sm = sub.add_parser("index-modules", help="indexa nix/modules/*.nix")
    sm.add_argument("path", nargs="?", default=None)
    sr = sub.add_parser("recall", help="consulta associativa (RAG local)")
    sr.add_argument("query", nargs="?", default="")
    sr.add_argument("--k", type=int, default=8)
    sub.add_parser("stats", help="censo da base de conhecimento")
    return parser


def _backend(args) -> NixMemoryBackend:
    if args.memory_db:
        from .nix_memory import JsonlNixMemory

        return JsonlNixMemory(Path(args.memory_db))
    return default_backend()


def cli(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # pragma: no cover - console sem reconfigure
        pass
    args = build_parser().parse_args(argv)
    backend = _backend(args)

    if args.cmd == "index-options":
        path = locate_options_json(args.path)
        if path is None:
            print(
                "erro: options.json não encontrado — gere com "
                "nix-build '<nixpkgs/nixos>' -A optionsJSON --no-out-link",
                file=sys.stderr,
            )
            return 2
        indexed, total = index_options_json(backend, path)
        payload = {"ok": True, "indexed": indexed, "read": total, "path": str(path)}
        code = 0
    elif args.cmd == "index-modules":
        path = Path(args.path or "nix/modules")
        indexed = index_modules(backend, path)
        payload = {"ok": True, "indexed": indexed, "path": str(path)}
        code = 0
    elif args.cmd == "recall":
        context = recall_context(backend, args.query, k=args.k)
        payload = {"ok": True, "query": args.query, "context": context}
        code = 0
    elif args.cmd == "stats":
        payload = {"ok": True, "counts": stats(backend)}
        code = 0
    else:  # pragma: no cover - argparse garante os 4 comandos
        return 2

    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        for key, value in payload.items():
            print(f"{key}: {value}")
    return code


if __name__ == "__main__":
    raise SystemExit(cli())


__all__ = [
    "DEFAULT_OPTIONS_PATHS",
    "RECALL_ENTITIES",
    "index_modules",
    "index_options_json",
    "load_options_json",
    "locate_options_json",
    "option_domain",
    "option_text",
    "promote_verified",
    "recall_context",
    "stats",
]
