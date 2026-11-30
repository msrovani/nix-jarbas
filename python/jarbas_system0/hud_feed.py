"""Feed somente-leitura do HUD/daemon — contrato único de leitura da ponte viva.

O HUD (Slint, no ``openjarvis`` upstream read-only) e o daemon operacional não
montam postura nem cards HITL por conta própria: este módulo projeta a
:class:`~jarbas_system0.runtime_bridge.JarbasRuntimeBridge` num dicionário
estável (``jarbas.hud/1``) que a interface consulta em loop.

Três regras:

1. **Leitura pura.** Nada aqui escreve em disco — nem expira card, nem regrava
   ``pending-hitl.json``. O HUD consulta em loop e um GET que muta estado
   quebra cache/idempotência (A2.3c); expiração/GC continuam no caminho de
   escrita da ponte.
2. **Mutação só com ``allows_effects``.** ``mutations.allowed`` é a única
   permissão que a interface usa para habilitar gatilhos de mudança de sistema
   (propor/confirmar NX.1 e tools de efeito). S0 ausente, ``IdentityAlert``,
   ``DegradedLocked`` ou admissão ``quarantine``/``require_hitl`` ⇒ ``False``,
   com o motivo exposto para a UI explicar o bloqueio.
3. **O humano audita o que foi assinado.** ``render_card`` mostra o
   ``diff_preview`` (Nix **renderizado** do staging, não o JSON da proposta)
   junto dos digests: é o mesmo conteúdo cujo SHA-256 vira ``artifact_digest``
   no veredito e ``verdict_digest`` no ``nix-confirm.request``.

Uso no laço do HUD/daemon::

    from jarbas_system0.hud_feed import build_hud_snapshot, render_card

    snapshot = build_hud_snapshot(bridge)         # só leitura
    if snapshot["mutations"]["allowed"]:
        ...  # habilita o botão de propor/confirmar
    for card in snapshot["cards"]["items"]:
        painel.texto = render_card(card)
"""

from __future__ import annotations

import time
from typing import Any, Mapping

#: Versão do contrato de leitura (mudança de campo quebra consumidor).
HUD_SCHEMA = "jarbas.hud/1"

#: Prefixo de digest exibido na UI (hex completo segue no campo original).
DIGEST_PREVIEW = 12

#: Campos de ``poll_posture()`` que a interface consome.
POSTURE_FIELDS = (
    "posture",
    "posture_code",
    "previous",
    "changed",
    "signed",
    "admission",
    "allows_effects",
    "identity_confidence",
    "free_energy",
    "flow_regime",
    "tick",
    "cert_digest",
    "divergence",
    "error",
    "state_error",
    "mode",
    "deferred",
)

#: Admissões que já bloqueiam efeito (a UI mostra o motivo, não um "erro").
BLOCKING_ADMISSIONS = ("quarantine", "require_hitl")


def _short(digest: Any) -> str:
    return str(digest or "")[:DIGEST_PREVIEW]


def posture_summary(posture: Mapping[str, Any]) -> dict[str, Any]:
    """Projeção estável da postura (sem inventar campo ausente)."""
    return {name: posture.get(name) for name in POSTURE_FIELDS}


def mutation_state(posture: Mapping[str, Any]) -> dict[str, Any]:
    """Pode a interface habilitar gatilhos de mutação de sistema?

    Deny-default: qualquer estado que não seja ``allows_effects`` explícito
    bloqueia. ``reason`` é curto e estável para a UI/log; ``detail`` guarda o
    diagnóstico cru (erro do leitor, admissão ou postura).
    """
    allowed = bool(posture.get("allows_effects"))
    admission = posture.get("admission")
    if allowed:
        reason, detail = "ok", None
    elif not posture.get("signed"):
        # ``reason`` é estável para a UI; o erro cru do leitor vai em ``detail``.
        reason, detail = "s0_unavailable", posture.get("error")
    elif admission in BLOCKING_ADMISSIONS:
        reason, detail = f"admission_{admission}", admission
    else:
        reason = f"posture_{str(posture.get('posture') or 'unknown').lower()}"
        detail = posture.get("posture")
    return {
        "allowed": allowed,
        "reason": reason,
        "detail": detail,
        "posture": posture.get("posture"),
        "admission": admission,
        "mode": posture.get("mode"),
    }


def card_summary(card: Mapping[str, Any]) -> dict[str, Any]:
    """Card HITL no formato do painel (digests completos + prévia curta)."""
    staging = str(card.get("staging_digest") or "")
    cert = str(card.get("cert_digest") or "")
    return {
        "card_id": card.get("card_id"),
        "reason": card.get("reason"),
        "status": card.get("status"),
        "ttl_remaining_s": card.get("ttl_remaining_s"),
        "expires_at": card.get("expires_at"),
        "staged_path": card.get("staged_path"),
        "staging_digest": staging,
        "staging_digest_short": _short(staging),
        "cert_digest": cert,
        "cert_digest_short": _short(cert),
        "receipt_mac": card.get("receipt_mac"),
        "verdict_tick": card.get("verdict_tick"),
        "attempts": len(card.get("attempts") or []),
        "diff_preview": card.get("diff_preview") or "",
    }


def build_hud_snapshot(
    bridge: Any,
    *,
    now: float | None = None,
    tail: int = 5,
) -> dict[str, Any]:
    """Snapshot completo do painel; apenas leitura (nenhum arquivo é tocado)."""
    moment = time.time() if now is None else float(now)
    posture = bridge.poll_posture()
    cards = [card_summary(card) for card in bridge.pending_hitl_cards()]
    deferred = list(bridge.deferred_notifications())
    return {
        "schema": HUD_SCHEMA,
        "generated_at": moment,
        "posture": posture_summary(posture),
        "mutations": mutation_state(posture),
        "cards": {"pending": len(cards), "items": cards},
        "deferred": {
            "count": len(deferred),
            "tail": deferred[-int(tail):] if tail > 0 else [],
        },
        "paths": {
            "data_dir": str(getattr(getattr(bridge, "gate", None), "data_dir", "")),
            "managed": str(getattr(getattr(bridge, "gate", None), "managed_path", "")),
            "cards": str(getattr(bridge, "cards_path", "")),
        },
    }


def render_card(card: Mapping[str, Any]) -> str:
    """Texto do painel de confirmação: motivo, digests e o diff do staging."""
    cert = str(card.get("cert_digest") or "")
    lines = [
        "card {} · {} · TTL {}s".format(
            card.get("card_id") or "?",
            card.get("status") or "?",
            card.get("ttl_remaining_s", 0),
        ),
        f"motivo: {card.get('reason') or '—'}",
        f"staging: {card.get('staged_path') or '—'}",
        f"sha256(staging): {card.get('staging_digest') or '—'}",
        "cert S0: " + (cert if cert else "— (sem certificado: Fase 2 bloqueada)"),
    ]
    preview = str(card.get("diff_preview") or "")
    if preview:
        lines.append("--- diff (Nix renderizado do staging) ---")
        lines.append(preview)
    else:
        lines.append("--- diff: vazio (sem mudança contra o ai-managed.nix atual) ---")
    return "\n".join(lines)


__all__ = [
    "BLOCKING_ADMISSIONS",
    "DIGEST_PREVIEW",
    "HUD_SCHEMA",
    "POSTURE_FIELDS",
    "build_hud_snapshot",
    "card_summary",
    "mutation_state",
    "posture_summary",
    "render_card",
]
