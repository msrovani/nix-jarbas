"""Gates de runtime — o ``System0View`` governando efeitos, inferência e proatividade.

O leitor em :mod:`jarbas_system0.system0` só *observa* os frames do
``aether-governor``. Este módulo é a camada que **decide** com eles, em três
pontos de controle do OpenJarvis:

* **Ferramentas/skills** (:class:`ToolTier` + :func:`evaluate_tool`) —
  leitura liberada sob ``DeepFocus``/``HighThermalLoad``; efeito reversível
  exige postura saudável, admissão ``allow``/``throttle`` e, em ``enforce``,
  veredito AETHER confiável (``Act`` + ``effect_allowed is True``). Efeito
  irreversível nunca roda sozinho (fica em HITL). Postura ``IdentityAlert``
  ou ``DegradedLocked`` bloqueia até leitura.
* **Inferência** (:func:`evaluate_inference`) — ``allow`` nominal,
  ``throttle`` com teto de tokens, ``quarantine``/``require_hitl`` sem
  geração autônoma pesada.
* **Proatividade** (:func:`should_suppress_notifications`) — ``DeepFocus``
  ou alerta crítico retém notificações não urgentes numa fila diferida.

Regras:

1. **Fail-closed.** Sem S0 assinado não há permissão de efeito; frame
   ausente/corrompido vira ``quarantine``, nunca "saudável por omissão".
2. **Política local antes da rede.** Uma negação local (postura, identidade,
   admissão, tier) nunca paga HTTP: só tool elegível e liberada localmente
   consulta o AETHER. ``MODE_OFF`` não lê frames nem chama a borda.
3. **Veredito não é decorativo.** Em ``enforce``, tier reversível sem cliente
   de veredito é negado; veredito sem ``effect_allowed is True`` é recusado.
"""

from __future__ import annotations

import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from typing import Any

from .nix_ring_gate import fetch_aether_verdict, receipt_secret_from_env
from .system0 import System0Reader, System0View

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- tiers

TIER_READ_ONLY = "read_only"
TIER_REVERSIBLE = "reversible"
TIER_IRREVERSIBLE = "irreversible"
TOOL_TIERS = (TIER_READ_ONLY, TIER_REVERSIBLE, TIER_IRREVERSIBLE)

#: Ferramentas conhecidas do OpenJarvis por tier de risco.
#:
#: Desconhecida ⇒ ``irreversible`` (deny-default): uma tool nova entra em HITL
#: até alguém declarar o tier, em vez de ganhar efeito por omissão.
DEFAULT_TOOL_TIERS: dict[str, str] = {
    # leitura / consulta / cálculo — sem efeito colateral no host
    "calculator": TIER_READ_ONLY,
    "think": TIER_READ_ONLY,
    "retrieval": TIER_READ_ONLY,
    "web_search": TIER_READ_ONLY,
    "weather": TIER_READ_ONLY,
    "fx_macro": TIER_READ_ONLY,
    "file_read": TIER_READ_ONLY,
    "knowledge_search": TIER_READ_ONLY,
    "knowledge_sql": TIER_READ_ONLY,
    "knowledge_tools": TIER_READ_ONLY,
    "scan_chunks": TIER_READ_ONLY,
    "digest_collect": TIER_READ_ONLY,
    "pdf_tool": TIER_READ_ONLY,
    "image_tool": TIER_READ_ONLY,
    "audio_tool": TIER_READ_ONLY,
    "browser_axtree": TIER_READ_ONLY,
    "llm_tool": TIER_READ_ONLY,
    "parse_approval_response": TIER_READ_ONLY,
    # efeito reversível no workspace / estado local
    "file_write": TIER_REVERSIBLE,
    "apply_patch": TIER_REVERSIBLE,
    "git_tool": TIER_REVERSIBLE,
    "code_interpreter": TIER_REVERSIBLE,
    "repl": TIER_REVERSIBLE,
    "storage_tools": TIER_REVERSIBLE,
    "db_query": TIER_REVERSIBLE,
    "memory_manage": TIER_REVERSIBLE,
    "user_profile_manage": TIER_REVERSIBLE,
    "skill_manage": TIER_REVERSIBLE,
    "browser": TIER_REVERSIBLE,
    "proactive_tools": TIER_REVERSIBLE,
    # efeito externo / destrutivo — nunca automático
    "shell_exec": TIER_IRREVERSIBLE,
    "docker_shell_exec": TIER_IRREVERSIBLE,
    "code_interpreter_docker": TIER_IRREVERSIBLE,
    "http_request": TIER_IRREVERSIBLE,
    "channel_send": TIER_IRREVERSIBLE,
    "apple_calendar": TIER_IRREVERSIBLE,
    "execute_pending_actions": TIER_IRREVERSIBLE,
}

# ---------------------------------------------------------------- modos

MODE_OFF = "off"
MODE_SHADOW = "shadow"
MODE_ENFORCE = "enforce"
MODES = (MODE_OFF, MODE_SHADOW, MODE_ENFORCE)

#: Teto de tokens quando a admissão é ``throttle``.
THROTTLE_MAX_TOKENS = 256
#: Cache do frame entre chamadas (o governador publica a cada 81,3 µs, mas o
#: gate não precisa reler o arquivo a cada tool call).
VIEW_TTL_S = 0.5
#: Fila diferida de notificações (bounded: proatividade não cresce sem limite).
MAX_DEFERRED = 32


def _normalize_mode(raw: str | None) -> str:
    mode = (raw or "").strip().lower()
    if mode in MODES:
        return mode
    if mode:
        # B-12: valor inválido não pode degradar para shadow (log-e-allow).
        logger.warning("system0: modo inválido %r, usando %s", raw, MODE_ENFORCE)
    return MODE_ENFORCE


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "no", "off"}


def mode_from_env() -> str:
    return _normalize_mode(os.environ.get("OPENJARVIS_SYSTEM0_MODE"))


# ---------------------------------------------------------------- decisões


def classify_tier(tool_name: str, declared: str | None = None) -> str:
    """Tier de risco da ferramenta; desconhecida ⇒ ``irreversible``."""
    if declared in TOOL_TIERS:
        return declared
    return DEFAULT_TOOL_TIERS.get(str(tool_name).strip().lower(), TIER_IRREVERSIBLE)


@dataclass(frozen=True)
class ToolDecision:
    """Resultado do gate de uma tool. ``allowed=False`` nunca chega à tool."""

    allowed: bool
    tier: str
    reason: str
    requires_hitl: bool = False
    verdict: str | None = None
    enforced: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "tier": self.tier,
            "reason": self.reason,
            "requires_hitl": self.requires_hitl,
            "verdict": self.verdict,
            "enforced": self.enforced,
        }


@dataclass(frozen=True)
class InferenceAdmission:
    """Orçamento de inferência derivado da admissão do S0."""

    allowed: bool
    mode: str
    max_tokens_cap: int | None = None
    reason: str = "allow"
    posture: str | None = None
    requires_hitl: bool = False
    enforced: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "mode": self.mode,
            "max_tokens_cap": self.max_tokens_cap,
            "reason": self.reason,
            "posture": self.posture,
            "requires_hitl": self.requires_hitl,
            "enforced": self.enforced,
        }


def _deny(tier: str, reason: str, **kwargs: Any) -> ToolDecision:
    return ToolDecision(allowed=False, tier=tier, reason=reason, **kwargs)


def verdict_ok(verdict: dict[str, Any] | None) -> bool:
    """Contrato de confiança: ``Act`` **e** ``effect_allowed is True``.

    ``bool("false")`` é ``True``: aceitar coerção transformava string em
    autorização. O tipo é conferido, não convertido.
    """
    return (
        isinstance(verdict, dict)
        and verdict.get("verdict") == "Act"
        and verdict.get("effect_allowed") is True
    )


def evaluate_tool(
    tool_name: str,
    view: System0View,
    *,
    declared_tier: str | None = None,
    verdict: dict[str, Any] | None = None,
    verdict_required: bool = False,
) -> ToolDecision:
    """Política pura (sem modo): o que o AETHER assinado permite para a tool.

    ``verdict`` é a resposta de ``POST /v1/aether/verdict`` já coletada; só
    conta quando a tool é ``reversible`` e o contrato de confiança vale
    (:func:`verdict_ok`).
    """
    tier = classify_tier(tool_name, declared_tier)
    if view.posture is None:
        # Sem S0 assinado: leitura local ainda serve para diagnosticar; efeito
        # nenhum. `allows_effects` já é False, mas o motivo importa no log.
        if tier == TIER_READ_ONLY:
            return ToolDecision(True, tier, "read_only_without_posture")
        return _deny(tier, "posture_missing")
    if view.identity_alert:
        return _deny(tier, "identity_alert")
    if view.degraded_locked:
        return _deny(tier, "degraded_locked")
    if tier == TIER_IRREVERSIBLE:
        return _deny(tier, "irreversible_requires_hitl", requires_hitl=True)
    if tier == TIER_READ_ONLY:
        return ToolDecision(True, tier, "read_only")

    if not view.allows_effects:
        return _deny(tier, "effects_not_allowed")
    admission = view.admission
    if admission in ("quarantine", "require_hitl"):
        return _deny(
            tier,
            f"admission_{admission}",
            requires_hitl=admission == "require_hitl",
        )
    if verdict is None:
        if verdict_required:
            return _deny(tier, "verdict_missing")
    elif not verdict_ok(verdict):
        name = verdict.get("verdict") if isinstance(verdict, dict) else None
        reason = "verdict_not_act" if name not in (None, "Act") else "verdict_untrusted"
        return _deny(tier, reason, verdict=str(name) if name is not None else None)
    return ToolDecision(True, tier, "ok", verdict="Act" if verdict else None)


def evaluate_inference(view: System0View) -> InferenceAdmission:
    """Orçamento de inferência: nominal, teto de tokens ou abstenção."""
    posture = view.posture
    if posture is None:
        return InferenceAdmission(False, "quarantine", 0, "posture_missing", posture)
    if view.identity_alert:
        return InferenceAdmission(False, "quarantine", 0, "identity_alert", posture)
    if view.degraded_locked:
        return InferenceAdmission(
            False, "quarantine", 0, "degraded_locked", posture, requires_hitl=True
        )
    admission = view.admission
    if admission == "require_hitl":
        return InferenceAdmission(
            False, admission, 0, "admission_require_hitl", posture, requires_hitl=True
        )
    if admission == "quarantine":
        return InferenceAdmission(False, admission, 0, "admission_quarantine", posture)
    if admission == "throttle":
        return InferenceAdmission(
            True, admission, THROTTLE_MAX_TOKENS, "admission_throttle", posture
        )
    return InferenceAdmission(True, "allow", None, "allow", posture)


def should_suppress_notifications(view: System0View, priority: str = "normal") -> bool:
    """``True`` = reter a notificação (o urgente nunca é retido)."""
    if str(priority).strip().lower() in {"urgent", "critical", "hitl"}:
        return False
    return bool(
        view.suppress_notifications or view.identity_alert or view.degraded_locked
    )


# ---------------------------------------------------------------- veredito


class AetherVerdictClient:
    """Cliente de ``POST /v1/aether/verdict`` — delega ao gate (regra única).

    Antes este cliente tinha a própria regra de confiança (sem HITL, sem eco,
    sem MAC), diferente de :func:`jarbas_system0.nix_ring_gate.fetch_aether_verdict`.
    Agora ele só monta os argumentos e devolve o JSON cru **somente quando o
    gate declarou ``ok=True``**; quem decide é :func:`evaluate_tool`.

    Auditoria 2026-11-30 (B-09): devolver ``raw`` mesmo com ``ok=False``
    transformava recibo inválido / certificado não-ecoado / posture nula num
    veredito ``Act`` aceito por ``evaluate_tool``. Fail-closed agora.
    """

    _DEFAULT_URL = "http://127.0.0.1:8100"

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = 1.5,
        hitl_token: str | None = None,
    ) -> None:
        url = base_url or os.environ.get("OPENJARVIS_AETHER_URL", "").strip()
        self.base_url = (url or self._DEFAULT_URL).rstrip("/")
        self.timeout = timeout
        self.hitl_token = hitl_token

    def verdict(
        self,
        *,
        kind: str = "action",
        effect: str = "reversible",
        authority: int = 0,
        cert_digest: str | None = None,
        artifact_digest: str | None = None,
        violations: int = 0,
        degraded: bool = False,
    ) -> dict[str, Any] | None:
        """Veredito do AETHER ou ``None`` (indisponível/erro) — nunca levanta."""
        token = (self.hitl_token or os.environ.get("AETHER_HITL_TOKEN", "")).strip()
        secret = receipt_secret_from_env(hitl_token=token, required=bool(token))
        result = fetch_aether_verdict(
            base_url=self.base_url,
            hitl_token=token,
            cert_digest=cert_digest,
            artifact_digest=artifact_digest,
            authority=authority,
            effect=effect,
            kind=kind,
            violations=violations,
            require_echo=bool(cert_digest),
            receipt_secret=secret,
            timeout_s=self.timeout,
        )
        # B-09: `ok=False` (receipt MAC inválido, cert não-ecoado, posture
        # nula, HTTP != 200, erro de parse) NUNCA vira evidência de efeito.
        if not result.ok:
            return None
        return result.raw if isinstance(result.raw, dict) else None


# ---------------------------------------------------------------- gate


@dataclass
class System0Gate:
    """Aplica a política do S0 no modo configurado (off/shadow/enforce)."""

    reader: System0Reader = field(default_factory=System0Reader)
    # B-12 (auditoria 2026-11-30): default fail-closed. `shadow` continua
    # disponível para laboratório, mas precisa ser pedido explicitamente.
    mode: str = MODE_ENFORCE
    verdict_client: Any = None
    #: ``None`` = derivado do modo (``enforce`` exige veredito).
    require_verdict: bool | None = None
    view_ttl_s: float = VIEW_TTL_S
    _cached: System0View | None = field(default=None, init=False, repr=False)
    _cached_at: float = field(default=0.0, init=False, repr=False)
    deferred: list[dict[str, Any]] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        self.mode = _normalize_mode(self.mode)
        if self.require_verdict is None:
            # Default alinhado ao risco: enforce exige veredito; shadow só
            # registra. Quem chamar com ``require_verdict=False`` em enforce
            # assume explicitamente a ausência de evidência.
            self.require_verdict = self.mode == MODE_ENFORCE

    # ── view ────────────────────────────────────────────────────────────────

    def view(self, *, fresh: bool = False) -> System0View:
        now = time.monotonic()
        if (
            fresh
            or self._cached is None
            or now - self._cached_at > self.view_ttl_s
        ):
            self._cached = self.reader.read()
            self._cached_at = now
        return self._cached

    def reset(self) -> None:
        self._cached = None
        self._cached_at = 0.0
        self.reader.reset()

    # ── ferramentas ─────────────────────────────────────────────────────────

    def check_tool(
        self,
        tool_name: str,
        *,
        declared_tier: str | None = None,
        view: System0View | None = None,
    ) -> ToolDecision:
        tier = classify_tier(tool_name, declared_tier)
        if self.mode == MODE_OFF:
            return ToolDecision(True, tier, "mode_off", enforced=False)
        view = view if view is not None else self.view()

        # 1) Política local primeiro: negação local nunca paga HTTP.
        local = evaluate_tool(tool_name, view, declared_tier=tier, verdict=None)
        if not local.allowed:
            decision = local
        elif tier == TIER_REVERSIBLE and self.verdict_client is not None:
            # Evidência = o certificado que o próprio AETHER assinou no S0;
            # autoridade do sujeito é a da borda tether (120), nunca 255.
            verdict = self.verdict_client.verdict(
                kind="action",
                effect="reversible",
                authority=120,
                cert_digest=view.cert_digest,
            )
            decision = evaluate_tool(
                tool_name,
                view,
                declared_tier=tier,
                verdict=verdict,
                verdict_required=bool(self.require_verdict),
            )
        elif tier == TIER_REVERSIBLE and self.require_verdict and self.mode == MODE_ENFORCE:
            # V-10: em enforce, efeito reversível sem evidência não passa.
            decision = _deny(tier, "verdict_client_missing")
        else:
            decision = local

        if decision.allowed:
            return replace(decision, enforced=self.mode == MODE_ENFORCE)
        if self.mode == MODE_SHADOW:
            logger.info(
                "system0[shadow]: bloquearia %s (%s) — posture=%s",
                tool_name,
                decision.reason,
                view.posture,
            )
            return replace(decision, allowed=True, enforced=False)
        logger.warning(
            "system0: bloqueou %s (%s) — posture=%s",
            tool_name,
            decision.reason,
            view.posture,
        )
        return decision

    # ── inferência ──────────────────────────────────────────────────────────

    def check_inference(self, *, view: System0View | None = None) -> InferenceAdmission:
        if self.mode == MODE_OFF:
            # Sem leitura de frames num modo que por definição não aplica
            # política (A2.3e): nada de I/O no caminho de inferência.
            return InferenceAdmission(True, "off", None, "mode_off", None, enforced=False)
        view = view if view is not None else self.view()
        admission = evaluate_inference(view)
        if admission.allowed or self.mode == MODE_ENFORCE:
            return replace(admission, enforced=self.mode == MODE_ENFORCE)
        logger.info(
            "system0[shadow]: bloquearia inferência (%s) — posture=%s",
            admission.reason,
            view.posture,
        )
        return replace(admission, allowed=True, enforced=False)

    # ── proatividade ────────────────────────────────────────────────────────

    def should_notify(self, priority: str = "normal") -> bool:
        if self.mode == MODE_OFF:
            return True
        suppressed = should_suppress_notifications(self.view(), priority)
        if suppressed and self.mode == MODE_ENFORCE:
            return False
        return True

    def defer(self, content: str, *, priority: str = "normal") -> dict[str, Any]:
        """Retém a notificação non-urgente (bounded) em vez de interromper."""
        entry = {
            "priority": priority,
            "content": content,
            "posture": self.view().posture,
            "deferred_at": time.time(),
        }
        self.deferred.append(entry)
        if len(self.deferred) > MAX_DEFERRED:
            dropped = self.deferred.pop(0)
            logger.info("system0: notificação descartada (fila cheia): %s",
                        dropped.get("content", "")[:80])
        return entry

    def flush(self) -> list[dict[str, Any]]:
        pending = list(self.deferred)
        self.deferred.clear()
        return pending


# ---------------------------------------------------------------- singleton

_default_gate: System0Gate | None = None


def default_gate() -> System0Gate | None:
    """Gate compartilhado do processo; ``None`` quando o modo é ``off``."""
    global _default_gate
    mode = mode_from_env()
    if mode == MODE_OFF:
        return None
    if _default_gate is None or _default_gate.mode != mode:
        _default_gate = System0Gate(mode=mode)
    return _default_gate


def reset_default_gate() -> None:
    """Esquece o singleton (testes e troca de organismo)."""
    global _default_gate
    _default_gate = None


__all__ = [
    "DEFAULT_TOOL_TIERS",
    "AetherVerdictClient",
    "InferenceAdmission",
    "MAX_DEFERRED",
    "MODE_ENFORCE",
    "MODE_OFF",
    "MODE_SHADOW",
    "MODES",
    "System0Gate",
    "THROTTLE_MAX_TOKENS",
    "TIER_IRREVERSIBLE",
    "TIER_READ_ONLY",
    "TIER_REVERSIBLE",
    "TOOL_TIERS",
    "ToolDecision",
    "classify_tier",
    "default_gate",
    "evaluate_inference",
    "evaluate_tool",
    "mode_from_env",
    "reset_default_gate",
    "should_suppress_notifications",
    "verdict_ok",
]
