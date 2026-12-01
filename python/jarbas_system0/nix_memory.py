"""Memória Nix do JARBAS — a verdade do host no nsgdb (Engrenagem 1 do OPAR).

O JARBAS não confia na memória estática dos pesos de uma LLM para nomes de
opções NixOS: o catálogo exato da geração pinada (``options.json``), os
módulos canônicos do repo, as receitas de hardware e os anti-patterns
observados vivem no ``nsgdb`` — o mesmo hipocampo do organismo (Fase 2) —
consultáveis **antes** de qualquer síntese (``propose_and_stage``).

Níveis de autoridade (separação epistêmica, ``ATMS-lite``):

* ``AUTHORITY_DOCS`` (96)   — documentação lida, schema do nixpkgs, receita
  semeada, patch proposto, anti-pattern observado. Nunca é tratado como
  verdade comprovada.
* ``AUTHORITY_VERIFIED`` (200) — somente configuração que passou por
  ``build-vm`` + ``switch`` com postura saudável (promoção explícita via
  :meth:`NixMemoryBackend.set_authority`).

Este módulo é stdlib pura e **não importa o OpenJarvis**: a implementação
nsgdb delega ao adapter MCP (:mod:`openjarvis.mcp.nsgdb_adapter`) apenas
quando instanciada no organismo; em dev/teste o fallback JSONL implementa o
mesmo contrato (remember/recall/supersede/authority) sem o binário nsgdb.

Convenções de entidades (recall filtrado por porta):

* ``nix-option``      + ``domain/<seg0>``       — schema do options.json
* ``nix-module``      + ``module/<arquivo>``   — módulos do repo
* ``nix-recipe``      + ``device/<assinatura>``— catálogo DeviceRecipe
* ``nix-patch``       + ``need/<slug>``        — patch staged pelo gate
* ``nix-antipattern`` + ``error/<classe>``     — memória negativa
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

#: Documentação lida / schema / hipótese — autoridade baixa por contrato.
AUTHORITY_DOCS = 96
#: Configuração verificada por build-vm + switch com NOSD_SCORE saudável.
AUTHORITY_VERIFIED = 200


class NixMemoryBackend:
    """Contrato único de memória usado pelo indexador e pelo repair loop.

    ``remember`` com a mesma ``key`` cria uma **nova versão** (a anterior
    fica marcada como superseded — o estado nunca é silenciosamente
    duplicado, espelhando ``if_exists="supersede"`` do adapter nsgdb).
    """

    def remember(
        self,
        key: str,
        text: str,
        entities: Sequence[str],
        *,
        type: str = "text",
        authority: int = AUTHORITY_DOCS,
    ) -> bool:
        raise NotImplementedError

    def recall(
        self,
        query: str,
        entities: Iterable[str] | None = None,
        k: int = 10,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def set_authority(self, key: str, authority: int) -> bool:
        raise NotImplementedError


# ── Fallback JSONL (dev/teste — mesmo contrato, zero dependência) ───────────


def _tokens(text: str) -> set[str]:
    """Tokens de recall: palavras simples E nomes compostos de opção.

    ``services.nosd.enable`` gera ``services.nosd.enable`` **e** os
    sub-tokens ``services``/``nosd``/``enable`` — assim tanto uma consulta
    pelo nome completo quanto por um segmento solto ("qual opção enable do
    nosd?") casam com o registro.
    """
    raw: list[str] = []
    buf: list[str] = []
    for ch in text.lower():
        if ch.isalnum() or ch in "._-":
            buf.append(ch)
        elif buf:
            raw.append("".join(buf))
            buf = []
    if buf:
        raw.append("".join(buf))
    out: set[str] = set()
    for token in raw:
        token = token.strip("._-")
        if not token:
            continue
        out.add(token)
        for part in token.replace("_", ".").split("."):
            part = part.strip("-")
            if len(part) > 1:
                out.add(part)
    return out


class JsonlNixMemory(NixMemoryBackend):
    """Journal JSONL append-only com índice em RAM (latest-by-key).

    Cada ``remember``/``set_authority`` é uma linha nova; a leitura reconstrói
    o índice mantendo a última versão de cada key (as antigas ficam no journal
    como histórico superseded). Serve de dev/teste e de fallback quando o
    binário nsgdb não está disponível — o formato é o mesmo contrato, não uma
    imitação do core nsgdb.
    """

    def __init__(self, data_path: Path | str) -> None:
        self._path = Path(data_path)
        self._records: dict[str, dict[str, Any]] = {}
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raw = ""
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            key = rec.get("key")
            if not isinstance(key, str) or not key:
                continue
            rec["entities"] = list(rec.get("entities") or [])
            rec["authority"] = int(rec.get("authority", AUTHORITY_DOCS))
            rec["superseded"] = bool(rec.get("superseded"))
            self._records[key] = rec
        self._loaded = True

    def _append(self, record: dict[str, Any]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, sort_keys=True, default=str)
        with open(self._path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def remember(
        self,
        key: str,
        text: str,
        entities: Sequence[str],
        *,
        type: str = "text",
        authority: int = AUTHORITY_DOCS,
    ) -> bool:
        if not key or not text:
            return False
        self._load()
        previous = self._records.get(key)
        record = {
            "key": key,
            "text": text,
            "entities": list(dict.fromkeys(entities)),
            "type": type,
            "authority": int(authority),
            "ts": time.time(),
            "version": (int(previous.get("version", 1)) + 1) if previous else 1,
        }
        # Append-only: o journal guarda as duas versões; o índice (e o
        # recall) valem sempre a última — a anterior fica superseded.
        self._append(record)
        self._records[key] = record
        return True

    def recall(
        self,
        query: str,
        entities: Iterable[str] | None = None,
        k: int = 10,
    ) -> list[dict[str, Any]]:
        self._load()
        wanted = set(entities or ())
        q_tokens = _tokens(query)
        hits: list[tuple[float, dict[str, Any]]] = []
        for rec in self._records.values():
            if rec.get("superseded"):
                continue
            if wanted and not wanted.intersection(rec["entities"]):
                continue
            if q_tokens:
                overlap = len(q_tokens & _tokens(rec["text"]))
                overlap += len(q_tokens & set(rec["entities"]))
                if overlap == 0:
                    continue
                score = float(overlap)
            else:
                score = 0.0
            hits.append((score, rec))
        # Sem query: autoridade/versão manda; com query: overlap primeiro.
        hits.sort(
            key=lambda pair: (
                -pair[0],
                -pair[1]["authority"],
                -pair[1].get("ts", 0.0),
            )
        )
        return [rec for _, rec in hits[: max(0, int(k))]]

    def set_authority(self, key: str, authority: int) -> bool:
        self._load()
        rec = self._records.get(key)
        if rec is None:
            return False
        updated = dict(rec, authority=int(authority))
        self._append(updated)
        self._records[key] = updated
        return True


# ── nsgdb real (organismo — via adapter MCP do OpenJarvis) ──────────────────


class NsgdbNixMemory(NixMemoryBackend):
    """Memória Nix no nsgdb canônico (``<OPENJARVIS_HOME>/nsgdb/memory.db``).

    Delega à sessão MCP singleton do adapter (``session_factory`` injetável
    para testes). Escritas vão como memória L3 ``author=system`` com key
    determinística (mesma key = nova versão, supersede nativo do core) e a
    autoridade é fixada por ``curate set_authority`` logo em seguida.
    """

    def __init__(
        self,
        session_factory: Callable[[], Any] | None = None,
        scope: str | None = None,
    ) -> None:
        if session_factory is None:
            from openjarvis.mcp.nsgdb_adapter import get_session

            session_factory = get_session
        self._factory = session_factory
        self._session: Any = None
        self._scope = scope

    def _sess(self) -> Any:
        if self._session is None:
            self._session = self._factory()
        return self._session

    def _scope_of(self) -> str:
        if self._scope is None:
            try:
                self._scope = self._sess().scope
            except AttributeError:
                self._scope = "jarbas"
        return self._scope

    def remember(
        self,
        key: str,
        text: str,
        entities: Sequence[str],
        *,
        type: str = "text",
        authority: int = AUTHORITY_DOCS,
    ) -> bool:
        if not key or not text:
            return False
        sess = self._sess()
        data = sess.call(
            "remember",
            {
                "text": text,
                "type": type,
                "author": "system",
                "layer": "L3",
                "key": key,
                "scope": self._scope_of(),
                "entities": list(dict.fromkeys(entities)),
            },
        )
        storage_key = ""
        results = data.get("results") or []
        if results:
            first = results[0]
            storage_key = (
                first.get("storage_key") or first.get("existing_key") or ""
            )
        if not storage_key:
            storage_key = f"md/L3/{key}"
        sess.curate("set_authority", key=storage_key, authority=int(authority))
        return True

    @staticmethod
    def _hit_entities(hit: dict[str, Any]) -> list[str]:
        prov = hit.get("provenance") or {}
        ents = prov.get("entities") or hit.get("entities") or []
        return list(dict.fromkeys(e for e in ents if isinstance(e, str)))

    def recall(
        self,
        query: str,
        entities: Iterable[str] | None = None,
        k: int = 10,
    ) -> list[dict[str, Any]]:
        wanted = set(entities or ())
        data = self._sess().call(
            "recall",
            {
                "query": query,
                "scope": self._scope_of(),
                "k": max(5, int(k) * 2),
                "format": "json",
            },
        )
        out: list[dict[str, Any]] = []
        for hit in data.get("hits") or []:
            if wanted and not wanted.intersection(self._hit_entities(hit)):
                continue
            ents = list(dict.fromkeys(self._hit_entities(hit)))
            out.append(
                {
                    "key": hit.get("key", ""),
                    "text": hit.get("text", ""),
                    "entities": ents,
                    "authority": int(hit.get("authority", 0) or 0),
                }
            )
            if len(out) >= max(0, int(k)):
                break
        return out

    def set_authority(self, key: str, authority: int) -> bool:
        try:
            self._sess().curate(
                "set_authority", key=key, authority=int(authority)
            )
            return True
        except Exception:  # noqa: BLE001 — falha de memória nunca derruba o fluxo
            return False


def default_backend() -> NixMemoryBackend:
    """Backend default: JSONL em ``$JARBAS_NIX_MEMORY_DB`` (dev) — o
    organismo usa ``NsgdbNixMemory`` explicitamente."""
    raw = os.environ.get("JARBAS_NIX_MEMORY_DB", "").strip()
    if raw:
        return JsonlNixMemory(Path(raw))
    return JsonlNixMemory(Path.home() / ".jarbas" / "nix-memory.jsonl")


def format_hits(hits: Iterable[dict[str, Any]], *, max_text: int = 240) -> str:
    """Serializa hits de recall em bloco de contexto para o System-2."""
    lines: list[str] = []
    for hit in hits:
        text = str(hit.get("text", "")).replace("\n", " ")[:max_text]
        authority = hit.get("authority", AUTHORITY_DOCS)
        tag = "VERIFIED" if authority >= AUTHORITY_VERIFIED else "docs"
        lines.append(f"[{tag}] {text}")
    return "\n".join(lines)


__all__ = [
    "AUTHORITY_DOCS",
    "AUTHORITY_VERIFIED",
    "JsonlNixMemory",
    "NsgdbNixMemory",
    "NixMemoryBackend",
    "default_backend",
    "format_hits",
]
