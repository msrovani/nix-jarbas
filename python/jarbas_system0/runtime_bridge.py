"""Runtime bridge — o organismo vivo do JARBAS (postura + proatividade + NX.1).

Este módulo é a camada que liga o :mod:`jarbas_system0` ao ciclo do JARBAS sem
tocar na árvore do ``openjarvis`` (que é upstream **read-only**). Ele compõe
três coisas que já existem:

* :class:`~jarbas_system0.system0.System0Reader` — lê os dois frames do
  ``aether-governor`` (S0 80 B + estado 32 B) e resolve a postura com a
  precedência do núcleo;
* :class:`~jarbas_system0.system0_gates.System0Gate` — decide efeito,
  inferência e proatividade a partir dessa postura (modo ``off``/``shadow``/
  ``enforce``);
* :class:`~jarbas_system0.nix_ring_gate.NixRingGate` — Fase 1
  (``propose_and_stage``) e Fase 2 (``confirm_switch`` com veredito AETHER).

Três garantias:

1. **Postura fail-closed.** Sem S0 assinado a postura é ``DegradedLocked`` e
   ``allows_effects`` é ``False`` — a ponte nunca inventa saúde por omissão.
2. **Retenção em DeepFocus.** Notificação ``normal`` em ``DeepFocus``,
   ``IdentityAlert`` ou ``DegradedLocked`` vai para uma fila diferida (bounded)
   e é liberada quando a postura volta para ``Normal``. ``urgent``/``critical``/
   ``hitl`` nunca são retidas.
3. **HITL é o único caminho para a Fase 2.** Um *card* pendente guarda o
   ``cert_digest`` do staging, o TTL (600 s por default) e o preview do diff;
   só ``approve_hitl_card`` chama ``confirm_switch``, e só um veredito
   ``HTTP 200 + verdict == "Act" + effect_allowed == true`` grava
   ``nix-confirm.request``. Sem token, sem card, ou com TTL vencido, nada é
   escrito.

O estado dos cards fica em ``<data_dir>/pending-hitl.json`` (escrita atômica,
``\\n`` fixo), então um restart do CLI/daemon não perde a proposta pendente.

Uso típico (daemon/CLI em ``scripts/jarbas_socket_bridge.py``)::

    bridge = JarbasRuntimeBridge(gate=NixRingGate(data_dir=...))
    bridge.status()                     # postura + cards + fila
    card = bridge.propose_nix_patch(nix_text, "trocar modelo base")
    bridge.approve_hitl_card(card["card_id"], os.environ["AETHER_HITL_TOKEN"])
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .nix_ring_gate import CONFIRM_TTL_S, NixRingGate, atomic_write_text, sha256_hex
from .system0 import System0Reader, System0View
from .system0_gates import (
    MAX_DEFERRED,
    MODE_ENFORCE,
    MODE_OFF,
    System0Gate,
    mode_from_env,
    should_suppress_notifications,
)

#: Prioridades que nunca são retidas (HITL e alerta crítico furam a fila).
URGENT_PRIORITIES = frozenset({"urgent", "critical", "hitl"})

CARD_PENDING = "pending"
CARD_CONFIRMED = "confirmed"
CARD_DENIED = "denied"
CARD_EXPIRED = "expired"
CARD_REJECTED = "rejected"

CARD_STATUSES = (CARD_PENDING, CARD_CONFIRMED, CARD_DENIED, CARD_EXPIRED, CARD_REJECTED)

#: Tamanho máximo do preview de diff guardado no card (linhas).
DIFF_PREVIEW_LINES = 40


class BridgeError(RuntimeError):
    """Operação inválida na ponte (card inexistente, estado inconsistente)."""


@dataclass
class HitlCard:
    """Proposta NX.1 aguardando sanção humana (Fase 1 já executada)."""

    card_id: str
    reason: str
    staged_path: str
    staging_digest: str
    created_at: float
    expires_at: float
    cert_digest: str = ""
    diff_preview: str = ""
    status: str = CARD_PENDING
    apply_request_path: str | None = None
    #: ``(size, mtime_ns, dev, ino)`` do staging no momento da proposta;
    #: divergência no approve é troca de conteúdo/inode (TOCTOU).
    staged_stat: dict[str, Any] = field(default_factory=dict)
    #: Recibo HMAC do `Act` e o quadro do S0 que ele cobre (auditoria).
    receipt_mac: str = ""
    verdict_tick: int | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)
    resolved_at: float | None = None

    def is_expired(self, now: float) -> bool:
        return self.status == CARD_PENDING and now > self.expires_at

    def ttl_remaining(self, now: float) -> int:
        return max(0, int(self.expires_at - now))

    def as_dict(self, now: float | None = None) -> dict[str, Any]:
        moment = time.time() if now is None else now
        return {
            "card_id": self.card_id,
            "reason": self.reason,
            "staged_path": self.staged_path,
            "staging_digest": self.staging_digest,
            "cert_digest": self.cert_digest or None,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "ttl_remaining_s": self.ttl_remaining(moment),
            "status": self.status,
            "apply_request_path": self.apply_request_path,
            "staged_stat": dict(self.staged_stat),
            "receipt_mac": self.receipt_mac or None,
            "verdict_tick": self.verdict_tick,
            "diff_preview": self.diff_preview,
            "attempts": list(self.attempts),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "HitlCard":
        staging = str(raw.get("staging_digest") or raw.get("cert_digest", ""))
        # Cards antigos gravavam o digest do staging em ``cert_digest``; a
        # migração não inventa certificado: fica vazio e a Fase 2 exige o S0.
        cert = str(raw.get("cert_digest", "")) if raw.get("staging_digest") else ""
        return cls(
            card_id=str(raw["card_id"]),
            reason=str(raw.get("reason", "")),
            staged_path=str(raw["staged_path"]),
            staging_digest=staging,
            created_at=float(raw.get("created_at", 0.0)),
            expires_at=float(raw.get("expires_at", 0.0)),
            cert_digest=cert,
            diff_preview=str(raw.get("diff_preview", "")),
            status=str(raw.get("status", CARD_PENDING)),
            apply_request_path=raw.get("apply_request_path"),
            staged_stat=dict(raw.get("staged_stat") or {}),
            receipt_mac=str(raw.get("receipt_mac") or ""),
            verdict_tick=(
                int(raw["verdict_tick"])
                if raw.get("verdict_tick") is not None
                else None
            ),
            attempts=list(raw.get("attempts") or []),
            resolved_at=raw.get("resolved_at"),
        )


def _atomic_write(path: Path, text: str) -> None:
    """Escrita atômica com ``\\n`` (CRLF quebraria o ``sha256`` do digest).

    Delega ao helper único (:func:`jarbas_system0.nix_ring_gate.atomic_write_text`):
    tmp com nome único + ``fsync`` + ``os.replace`` + ``GateError`` tipado.
    """
    atomic_write_text(path, text)


def _stat_staged(path: str | Path) -> dict[str, Any]:
    """Identidade física do staging: detecta troca de inode/conteúdo."""
    try:
        st = Path(path).stat()
    except OSError:
        return {}
    return {
        "size": int(st.st_size),
        "mtime_ns": int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))),
        "dev": int(getattr(st, "st_dev", 0)),
        "ino": int(getattr(st, "st_ino", 0)),
    }


def _signed_cert_digest(view: Any) -> str | None:
    """``cert_digest`` do S0 publicado pelo AETHER; digest zerado é ausência."""
    digest = getattr(view, "cert_digest", None)
    if not digest or set(str(digest)) == {"0"}:
        return None
    return str(digest)


def _diff_preview(previous: str, candidate: str) -> str:
    lines = list(
        difflib.unified_diff(
            previous.splitlines(),
            candidate.splitlines(),
            fromfile="ai-managed.nix (atual)",
            tofile="staging-ai-managed.nix (proposto)",
            lineterm="",
            n=2,
        )
    )
    if len(lines) > DIFF_PREVIEW_LINES:
        lines = lines[:DIFF_PREVIEW_LINES] + ["… (diff truncado)"]
    return "\n".join(lines)


class JarbasRuntimeBridge:
    """Orquestrador stdlib: postura viva, fila diferida e cards HITL do NX.1."""

    def __init__(
        self,
        *,
        gate: NixRingGate | None = None,
        reader: System0Reader | None = None,
        mode: str | None = None,
        clock: Callable[[], float] | None = None,
        cards_path: str | Path | None = None,
        confirm_ttl_s: int = CONFIRM_TTL_S,
    ) -> None:
        self.gate = gate if gate is not None else NixRingGate()
        self.reader = reader if reader is not None else System0Reader()
        self.s0_gate = System0Gate(
            reader=self.reader,
            mode=mode or mode_from_env(),
            verdict_client=None,
        )
        self.clock = clock or time.time
        self.confirm_ttl_s = int(confirm_ttl_s)
        self.cards_path = (
            Path(cards_path)
            if cards_path is not None
            else Path(self.gate.data_dir) / "pending-hitl.json"
        )
        self._deferred: list[dict[str, Any]] = []
        self._last_posture: str | None = None
        self._cards: dict[str, HitlCard] = {}
        self._load_cards()

    # ── postura ────────────────────────────────────────────────────────────

    @property
    def mode(self) -> str:
        return self.s0_gate.mode

    def view(self, *, fresh: bool = True) -> System0View:
        return self.s0_gate.view(fresh=fresh)

    def poll_posture(self) -> dict[str, Any]:
        """Lê os frames e devolve a transição de postura deste ciclo."""
        view = self.view(fresh=True)
        posture = view.posture or "DegradedLocked"
        previous = self._last_posture
        self._last_posture = posture
        return {
            "posture": posture,
            "posture_code": view.posture_code,
            "previous": previous,
            "changed": previous is not None and previous != posture,
            "signed": view.s0 is not None,
            "admission": view.admission,
            "allows_effects": view.allows_effects,
            "identity_confidence": view.identity_confidence,
            "free_energy": view.free_energy,
            "flow_regime": view.flow_regime,
            "tick": view.tick,
            "cert_digest": view.cert_digest,
            "divergence": view.divergence,
            "error": view.error,
            "state_error": view.state_error,
            "mode": self.mode,
            "deferred": len(self._deferred),
        }

    # ── proatividade ───────────────────────────────────────────────────────

    def notify(self, content: str, *, priority: str = "normal") -> dict[str, Any]:
        """Entrega ou retém a notificação conforme a postura (urgente passa).

        Notificação urgente **não** libera a fila: a fila só sai quando a
        postura deixa de suprimir ``normal`` (``maybe_flush``). Antes disto,
        um ``urgent`` em ``DeepFocus`` em modo ``enforce`` esvaziava a fila e
        descartava as notificações retidas.
        """
        view = self.view()
        if not should_suppress_notifications(view, priority):
            released: list[dict[str, Any]] = []
            if self.mode == MODE_ENFORCE and not should_suppress_notifications(
                view, "normal"
            ):
                released = self.flush_notifications()
            return {
                "delivered": True,
                "deferred": False,
                "posture": view.posture,
                "content": content,
                "priority": priority,
                "released": released,
            }
        entry = {
            "priority": priority,
            "content": content,
            "posture": view.posture,
            "deferred_at": self.clock(),
        }
        self._deferred.append(entry)
        dropped = None
        if len(self._deferred) > MAX_DEFERRED:
            dropped = self._deferred.pop(0)
        return {
            "delivered": False,
            "deferred": True,
            "posture": view.posture,
            "content": content,
            "priority": priority,
            "dropped": dropped,
            "queue_size": len(self._deferred),
        }

    def deferred_notifications(self) -> list[dict[str, Any]]:
        return list(self._deferred)

    def flush_notifications(self) -> list[dict[str, Any]]:
        """Libera a fila diferida (chamado quando a postura volta a ``Normal``)."""
        released = self._deferred
        self._deferred = []
        return released

    def maybe_flush(self) -> list[dict[str, Any]]:
        """Só libera se a postura atual permite entregar agora."""
        view = self.view()
        if view.posture == "Normal" or (
            not should_suppress_notifications(view, "normal") and not view.identity_alert
        ):
            return self.flush_notifications()
        return []

    # ── Fase 1: proposta NX.1 ──────────────────────────────────────────────

    def propose_nix_patch(
        self,
        nix_text: str,
        reason: str = "",
        *,
        arm_ring: bool | None = None,
    ) -> dict[str, Any]:
        """Valida + staging e cria o card HITL pendente (nada é confirmado)."""
        view = self.view()
        result = self.gate.propose_and_stage(nix_text, arm_ring=arm_ring)
        if not result.ok:
            return {
                "ok": False,
                "error": "validation_failed",
                "errors": list(result.validation.errors),
                "staging_digest": result.staging_digest,
            }

        previous = ""
        managed = Path(self.gate.managed_path)
        try:
            previous = managed.read_text(encoding="utf-8")
        except FileNotFoundError:
            previous = ""

        # O humano aprova o que está no staging, não o texto colado: com
        # proposta JSON (D1=A) o card mostraria o JSON cru em vez do Nix
        # renderizado pelo template fixo.
        staged_text = nix_text
        try:
            staged_text = Path(result.staging_path).read_text(encoding="utf-8")
        except OSError:
            pass

        now = self.clock()
        card = HitlCard(
            card_id=uuid.uuid4().hex[:12],
            reason=reason or "sem motivo declarado",
            staged_path=str(result.staging_path),
            staging_digest=result.staging_digest,
            created_at=now,
            cert_digest=_signed_cert_digest(view) or "",
            expires_at=now + self.confirm_ttl_s,
            diff_preview=_diff_preview(previous, staged_text),
            apply_request_path=result.apply_request_path,
            staged_stat=_stat_staged(result.staging_path),
        )
        self._cards[card.card_id] = card
        self._save_cards()
        return {
            "ok": True,
            "card": card.as_dict(now),
            "staging_path": card.staged_path,
            "apply_request_path": result.apply_request_path,
            "note": result.note,
        }

    def pending_hitl_cards(self, *, include_resolved: bool = False) -> list[dict[str, Any]]:
        now = self.clock()
        self._expire_stale(now)
        cards = [
            card
            for card in self._cards.values()
            if include_resolved or card.status == CARD_PENDING
        ]
        cards.sort(key=lambda c: c.created_at)
        return [c.as_dict(now) for c in cards]

    def get_card(self, card_id: str) -> dict[str, Any]:
        now = self.clock()
        self._expire_stale(now)
        return self._require(card_id).as_dict(now)

    # ── Fase 2: sanção humana ──────────────────────────────────────────────

    def approve_hitl_card(
        self,
        card_id: str,
        hitl_token: str,
        *,
        receipt_secret: str | None = None,
        emit_rollback_on_deny: bool = False,
    ) -> dict[str, Any]:
        """Só grava ``nix-confirm.request`` com veredito ``200/Act``.

        A evidência enviada à Fase 2 é o ``cert_digest`` do S0 que o AETHER
        publicou (não o digest do staging). Sem S0 assinado não há veredito
        possível: recusa antes de qualquer chamada de rede.

        O recibo do ``Act`` é conferido pelo gate (``receipt_secret`` explícito
        ou ``AETHER_HITL_TOKEN``/``AETHER_RECEIPT_SECRET`` do ambiente): recibo
        ausente ou divergente não escreve confirm e o card permanece ``pending``.
        Quando confirma, ``receipt_mac``/``verdict_tick`` ficam no card.
        """
        now = self.clock()
        self._expire_stale(now)
        card = self._require(card_id)
        if card.status != CARD_PENDING:
            return {
                "ok": False,
                "error": f"card_{card.status}",
                "card": card.as_dict(now),
            }

        # P1.4 (V-04): o humano aprovou o digest exibido no card. Se o staging
        # mudou entre a proposta e o clique, o confirm não sai — senão o AETHER
        # assinaria um conteúdo que ninguém aprovou.
        mismatch = self._staging_mismatch(card)
        if mismatch is not None:
            card.status = CARD_DENIED
            card.resolved_at = now
            card.attempts.append(
                {
                    "at": now,
                    "http_status": None,
                    "verdict": None,
                    "effect_allowed": None,
                    "reason": "digest_mismatch",
                    "note": "nix-confirm.request not written",
                }
            )
            self._save_cards()
            return {
                "ok": False,
                "error": "digest_mismatch",
                "card": card.as_dict(now),
                "reason": "conteúdo do staging mudou entre a proposta e a aprovação",
                "detail": mismatch,
                "note": "fail-closed: o confirm não é escrito",
            }

        cert = _signed_cert_digest(self.view())
        if cert is None:
            reason = "s0 certificate unavailable (fail-closed)"
            card.attempts.append(
                {
                    "at": now,
                    "http_status": None,
                    "verdict": None,
                    "effect_allowed": None,
                    "reason": reason,
                    "note": "nix-confirm.request not written",
                }
            )
            self._save_cards()
            return {
                "ok": False,
                "error": "no_s0_certificate",
                "card": card.as_dict(now),
                "reason": reason,
                "note": "fail-closed: sem cert_digest do S0 não há evidência para o AETHER",
            }

        confirm = self.gate.confirm_switch(
            card.staged_path,
            hitl_token,
            cert_digest=cert,
            receipt_secret=receipt_secret,
            emit_rollback_on_deny=emit_rollback_on_deny,
        )
        attempt = {
            "at": now,
            "http_status": confirm.verdict.http_status,
            "verdict": confirm.verdict.verdict,
            "effect_allowed": confirm.verdict.effect_allowed,
            "reason": confirm.verdict.reason,
            "note": confirm.note,
        }
        card.attempts.append(attempt)

        if confirm.ok:
            card.status = CARD_CONFIRMED
            card.receipt_mac = confirm.receipt_mac or ""
            card.verdict_tick = confirm.verdict_tick
            card.resolved_at = now
        else:
            # 403/Propose/timeout não são terminais: o humano pode tentar de
            # novo enquanto o TTL do card não vencer.
            card.status = CARD_PENDING
        self._save_cards()
        return {
            "ok": confirm.ok,
            "card": card.as_dict(now),
            "confirm_request_path": confirm.confirm_request_path,
            "rollback_request_path": confirm.rollback_request_path,
            "staging_digest": confirm.staging_digest,
            "cert_digest": confirm.cert_digest,
            "receipt_mac": confirm.receipt_mac,
            "verdict_tick": confirm.verdict_tick,
            "http_status": confirm.verdict.http_status,
            "verdict": confirm.verdict.verdict,
            "effect_allowed": confirm.verdict.effect_allowed,
            "reason": confirm.verdict.reason,
            "note": confirm.note,
        }

    def reject_hitl_card(self, card_id: str, *, rollback: bool = True) -> dict[str, Any]:
        """Descarta a proposta e (por default) pede rollback explícito."""
        now = self.clock()
        card = self._require(card_id)
        if card.status in (CARD_CONFIRMED, CARD_EXPIRED):
            return {"ok": False, "error": f"card_{card.status}", "card": card.as_dict(now)}
        card.status = CARD_REJECTED
        card.resolved_at = now
        rollback_request_path = None
        if rollback:
            rollback_request_path = self.gate.request_rollback(
                f"hitl_rejected:{card.card_id}",
                cert_digest=card.cert_digest,
                staging_digest=card.staging_digest,
            )
        self._save_cards()
        return {
            "ok": True,
            "card": card.as_dict(now),
            "rollback_request_path": rollback_request_path,
        }

    # ── status agregado ────────────────────────────────────────────────────

    def status(self) -> dict[str, Any]:
        posture = self.poll_posture()
        return {
            "posture": posture,
            "mode": self.mode,
            "deferred_notifications": self.deferred_notifications(),
            "pending_cards": self.pending_hitl_cards(),
            "cards_path": str(self.cards_path),
            "data_dir": str(self.gate.data_dir),
            "managed": str(self.gate.managed_path),
            "gate_available": self.mode != MODE_OFF,
        }

    # ── composição externa com o OpenJarvis ────────────────────────────────

    def bind_openjarvis_runtime(
        self,
        executor: Any = None,
        engine: Any = None,
        proactive_agent: Any = None,
        *,
        attach_as: str = "system0",
    ) -> dict[str, Any]:
        """Injeta os gates por composição — zero mudanças no upstream.

        Nada aqui importa ``openjarvis``: os objetos são duck-typed. O executor
        (se tiver ``execute``/``run``) ganha um wrapper que consulta o gate
        **antes** da chamada; ``engine`` e ``proactive_agent`` recebem o gate
        como atributo (``system0``) e, quando aplicável, um ``notify`` que
        respeita a fila diferida.
        """
        bound: dict[str, Any] = {"mode": self.mode, "attached": []}

        def gate_tool(tool_name: str, **kwargs: Any):
            return self.s0_gate.check_tool(tool_name, **kwargs)

        def notify(content: str, priority: str = "normal"):
            return self.notify(content, priority=priority)

        bound["check_tool"] = gate_tool
        bound["check_inference"] = self.s0_gate.check_inference
        bound["notify"] = notify
        bound["poll_posture"] = self.poll_posture

        if executor is not None:
            original = None
            for name in ("execute", "run"):
                candidate = getattr(executor, name, None)
                if callable(candidate):
                    original = candidate
                    method_name = name
                    break
            if original is not None:
                def guarded(tool_name: str, *args: Any, **kwargs: Any):
                    decision = gate_tool(tool_name)
                    if not decision.allowed:
                        return {
                            "ok": False,
                            "blocked_by": "system0",
                            "reason": decision.reason,
                            "tier": decision.tier,
                            "requires_hitl": decision.requires_hitl,
                        }
                    return original(tool_name, *args, **kwargs)

                try:
                    setattr(executor, method_name, guarded)
                    bound["attached"].append(f"executor.{method_name}")
                except (AttributeError, TypeError) as exc:  # pragma: no cover
                    bound["executor_error"] = str(exc)
            try:
                setattr(executor, attach_as, self.s0_gate)
                bound["attached"].append(f"executor.{attach_as}")
            except (AttributeError, TypeError):  # pragma: no cover
                pass

        for label, obj in (("engine", engine), ("proactive_agent", proactive_agent)):
            if obj is None:
                continue
            try:
                setattr(obj, attach_as, self.s0_gate)
                bound["attached"].append(f"{label}.{attach_as}")
            except (AttributeError, TypeError):  # pragma: no cover
                bound.setdefault("errors", []).append(f"{label}: não aceita atributo")
            if label == "proactive_agent" and callable(getattr(obj, "notify", None)):
                bound["proactive_notify"] = True

        return bound

    # ── persistência dos cards ─────────────────────────────────────────────

    def _load_cards(self) -> None:
        try:
            raw = json.loads(self.cards_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self._cards = {}
            return
        cards: dict[str, HitlCard] = {}
        for item in raw.get("cards", []) if isinstance(raw, dict) else []:
            try:
                card = HitlCard.from_dict(item)
            except (KeyError, TypeError, ValueError):
                continue
            cards[card.card_id] = card
        self._cards = cards

    def _save_cards(self) -> None:
        now = self.clock()
        self._expire_stale(now)
        self._gc_cards(now)
        payload = {
            "schema": "jarbas.hitl-cards/1",
            "cards": [card.as_dict(self.clock()) | {"resolved_at": card.resolved_at}
                      for card in self._cards.values()],
        }
        _atomic_write(self.cards_path, json.dumps(payload, indent=2, sort_keys=True) + "\n")

    def _staging_mismatch(self, card: HitlCard) -> str | None:
        """Divergência do staging aprovado; ``None`` = pode seguir."""
        try:
            data = Path(card.staged_path).read_bytes()
        except OSError as exc:
            return f"staging ilegível: {exc}"
        digest = sha256_hex(data)
        if digest != card.staging_digest:
            return f"digest esperado={card.staging_digest} atual={digest}"
        recorded = card.staged_stat or {}
        if recorded:
            current = _stat_staged(card.staged_path)
            for key in ("dev", "ino", "size"):
                if key in recorded and current.get(key) != recorded[key]:
                    return f"{key} mudou ({recorded[key]} -> {current.get(key)})"
        return None

    def _expire_stale(self, now: float) -> bool:
        """Marca expirados **em memória**; persistir é do caminho de escrita.

        Leitura (``status``/``get_card``/``pending_hitl_cards``) não pode
        escrever em disco (A2.3c): GET que muta estado quebra cache/idempotência.
        """
        changed = False
        for card in self._cards.values():
            if card.is_expired(now):
                card.status = CARD_EXPIRED
                card.resolved_at = now
                changed = True
        return changed

    def _gc_cards(self, now: float) -> None:
        """GC amortizado dos cards terminais (roda só no caminho de escrita)."""
        horizon = 7 * 24 * 3600
        stale = [
            card_id
            for card_id, card in self._cards.items()
            if card.status != CARD_PENDING
            and card.resolved_at is not None
            and now - card.resolved_at > horizon
        ]
        for card_id in stale:
            self._cards.pop(card_id, None)

    def _require(self, card_id: str) -> HitlCard:
        try:
            return self._cards[card_id]
        except KeyError as exc:
            raise BridgeError(f"card {card_id!r} inexistente") from exc


def bind_openjarvis_runtime(
    bridge: JarbasRuntimeBridge,
    executor: Any = None,
    engine: Any = None,
    proactive_agent: Any = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Atalho funcional para :meth:`JarbasRuntimeBridge.bind_openjarvis_runtime`."""
    return bridge.bind_openjarvis_runtime(
        executor=executor, engine=engine, proactive_agent=proactive_agent, **kwargs
    )


def sha256_text(text: str) -> str:
    """SHA-256 hex de texto UTF-8 (mesma receita do gate)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def iter_cards(bridge: JarbasRuntimeBridge) -> Iterable[str]:
    """Ids dos cards conhecidos (ordem de criação)."""
    return [card.card_id for card in sorted(bridge._cards.values(), key=lambda c: c.created_at)]


__all__ = [
    "BridgeError",
    "CARD_CONFIRMED",
    "CARD_DENIED",
    "CARD_EXPIRED",
    "CARD_PENDING",
    "CARD_REJECTED",
    "CARD_STATUSES",
    "HitlCard",
    "JarbasRuntimeBridge",
    "URGENT_PRIORITIES",
    "bind_openjarvis_runtime",
    "iter_cards",
    "sha256_text",
]
