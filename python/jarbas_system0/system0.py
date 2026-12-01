"""System-0 — propriocepção do host publicada pelo ``aether-governor``.

O AETHER não entrega isso por HTTP: o governador grava dois frames binários de
tamanho fixo com ``rename`` atômico (nunca há escrita parcial para o leitor),
e qualquer processo local pode lê-los sem tocar no laço de 81,3 µs.

* ``aether_s0.bin`` — contrato congelado ``S0Snapshot v1`` (80 B, magic
  ``AES0``, CRC-32 IEEE em ``[0..76]``): tick monotônico, parâmetro de ordem de
  Kuramoto, energia livre, erro do ``SelfField``, contradições abertas, regime
  de fluxo, papel ecológico, flags e o ``cert_digest`` do certificado.
* ``aether_state.bin`` — frame operacional de 32 B (CRC-32 em ``[0..28]``):
  coerência, confiança de identidade, energia livre, regime, papel, peers de
  LAN e os tempos de trabalho/cadência.

O layout/versão/CRC vivem em :mod:`jarbas_system0.contracts` — o leitor e a
ponte externa usam a **mesma** validação (versão desconhecida é rejeitada).

Três regras que este leitor herda do motor e não negocia:

1. **Sem LWW.** Tick retrocedido é rejeitado (não sobrescreve); mesmo tick com
   digest diferente é contradição tipada — o chamador escala para humano.
2. **Fail-closed.** Frame ausente/corrompido não vira zero silencioso: a view
   sai com ``admission="quarantine"`` e ``allows_effects=False``.
3. **Sem congelamento silencioso.** ``older_tick`` (restart/rollback do
   governor) é divergência de primeira classe: a view fica em ``quarantine``
   até N leituras consecutivas com certificado novo re-ancorarem o epoch.

A postura vem do S0 (é o AETHER que a assina); o frame de 32 B só acrescenta
``identity_confidence`` e os tempos, que o S0 não carrega.
"""

from __future__ import annotations

import hashlib
import math
import os
import tempfile
import time
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from .contracts import (
    S0_AUTH_TIERS,
    S0_BYTES,
    S0_CERT_DIGEST_OFFSET,
    S0_CRC_SPAN,
    S0_FLAGS_OFFSET,
    S0_MAGIC,
    S0_NICHE_ROLE_OFFSET,
    S0_SUPPORTED_VERSIONS,
    S0_VERSION,
    STATE_BYTES,
    STATE_CRC_SPAN,
    FrameError,
    crc32,
    pack_s0,
    pack_state,
    unpack_s0,
    unpack_state,
    unpack_frame_v2,
)

# ---------------------------------------------------------------- contrato

SNAPSHOT_BYTES = S0_BYTES
SNAPSHOT_MAGIC = S0_MAGIC
SNAPSHOT_VERSION = S0_VERSION
SNAPSHOT_SUPPORTED_VERSIONS = S0_SUPPORTED_VERSIONS
SNAPSHOT_CRC_SPAN = S0_CRC_SPAN
_CERT_DIGEST_OFFSET = S0_CERT_DIGEST_OFFSET
_NICHE_ROLE_OFFSET = S0_NICHE_ROLE_OFFSET
_FLAGS_OFFSET = S0_FLAGS_OFFSET

STATE_BYTES = STATE_BYTES
STATE_CRC_SPAN = STATE_CRC_SPAN

#: Bit 0 de ``flags``: o ``DegradationLatch`` está travado.
FLAG_DEGRADED_LOCKED = 0b0000_0001
#: Escada de autoridade publicada no frame (sem 255: sanção humana não viaja).
AUTH_TIERS = tuple(S0_AUTH_TIERS)

# Limiares da postura (idênticos a ``core/system_posture.rs``).
IDENTITY_ALERT_THRESHOLD = 0.60
THERMAL_FREE_ENERGY_THRESHOLD = 0.25
DEGRADED_CONTRADICTIONS = 3
REGIME_DEEP_FOCUS = 1
REGIME_CRITICAL = 3

# Limiares de admissão (idênticos a ``aether_decision::s0_consumer``).
THROTTLE_ERR = 0.25
QUARANTINE_ERR = 0.50

POSTURES = ("Normal", "DeepFocus", "HighThermalLoad", "IdentityAlert", "DegradedLocked")

#: Leituras consecutivas de ``older_tick`` com certificado novo antes de
#: re-ancorar o epoch (restart do governor). Antes disso: quarentena.
REANCHOR_AFTER = 3


def crc32_ieee(data: bytes) -> int:
    """CRC-32 IEEE do contrato (nativo em ``zlib``, ~994× mais rápido)."""
    return crc32(data)


# ---------------------------------------------------------------- frames S0


@dataclass(frozen=True)
class S0Snapshot:
    """Contrato ``S0Snapshot v1`` decodificado (80 B, little-endian)."""

    tick: int
    r_order: float
    free_energy: float
    self_field_err: float
    contradictions: int
    flow_regime: int
    niche_role: int = 0
    flags: int = 0
    cert_digest: bytes = b"\x00" * 32

    @classmethod
    def decode(cls, raw: bytes) -> S0Snapshot:
        fields = unpack_s0(raw)
        return cls(
            tick=int(fields["tick"]),  # type: ignore[arg-type]
            r_order=float(fields["r_order"]),  # type: ignore[arg-type]
            free_energy=float(fields["free_energy"]),  # type: ignore[arg-type]
            self_field_err=float(fields["self_field_err"]),  # type: ignore[arg-type]
            contradictions=int(fields["contradictions"]),  # type: ignore[arg-type]
            flow_regime=int(fields["flow_regime"]),  # type: ignore[arg-type]
            niche_role=int(fields["niche_role"]),  # type: ignore[arg-type]
            flags=int(fields["flags"]),  # type: ignore[arg-type]
            cert_digest=fields["cert_digest"],  # type: ignore[arg-type]
        )

    @classmethod
    def decode_frame_v2(cls, raw: bytes) -> S0Snapshot:
        """Metade S0 do frame ``AEAF`` v2 (112 B)."""
        fields, _ = unpack_frame_v2(raw)
        return cls(
            tick=int(fields["tick"]),  # type: ignore[arg-type]
            r_order=float(fields["r_order"]),  # type: ignore[arg-type]
            free_energy=float(fields["free_energy"]),  # type: ignore[arg-type]
            self_field_err=float(fields["self_field_err"]),  # type: ignore[arg-type]
            contradictions=int(fields["contradictions"]),  # type: ignore[arg-type]
            flow_regime=int(fields["flow_regime"]),  # type: ignore[arg-type]
            niche_role=int(fields["niche_role"]),  # type: ignore[arg-type]
            flags=int(fields["flags"]),  # type: ignore[arg-type]
            cert_digest=fields["cert_digest"],  # type: ignore[arg-type]
        )

    @cached_property
    def _encoded(self) -> bytes:
        return pack_s0(
            tick=self.tick,
            r_order=self.r_order,
            free_energy=self.free_energy,
            self_field_err=self.self_field_err,
            contradictions=self.contradictions,
            flow_regime=self.flow_regime,
            niche_role=self.niche_role,
            flags=self.flags,
            cert_digest=self.cert_digest,
        )

    def encode(self) -> bytes:
        """Serializa no layout do contrato (fixtures e testes)."""
        return self._encoded

    @cached_property
    def content_digest(self) -> bytes:
        """SHA-256 do corpo canônico (76 B): identidade do conteúdo."""
        return hashlib.sha256(self._encoded[:SNAPSHOT_CRC_SPAN]).digest()

    @property
    def cert_digest_hex(self) -> str:
        return self.cert_digest.hex()

    def reconcile(self, prev: S0Snapshot) -> str | None:
        """Divergência contra o anterior. ``None`` = aceitar; sem LWW."""
        if self.tick < prev.tick:
            return "older_tick"
        if self.tick == prev.tick and self.content_digest != prev.content_digest:
            return "same_tick_different_digest"
        return None

    def admit(self, divergence: str | None = None) -> str:
        """Admissão fail-closed: allow, throttle, quarantine ou require_hitl."""
        if divergence == "same_tick_different_digest":
            return "require_hitl"
        if divergence == "older_tick":
            # Tick retrocedeu (restart/rollback do governor): o frame aceito
            # pode estar obsoleto. Fail-closed até a re-ancoragem do epoch.
            return "quarantine"
        values = (self.r_order, self.free_energy, self.self_field_err)
        if not all(_finite(v) for v in values):
            return "quarantine"
        err = max(self.self_field_err, 0.0)
        if (
            self.flow_regime >= REGIME_CRITICAL
            or self.contradictions >= 2
            or err >= QUARANTINE_ERR
        ):
            return "quarantine"
        if self.contradictions >= 1 or err >= THROTTLE_ERR:
            return "throttle"
        return "allow"


def _finite(value: float) -> bool:
    return math.isfinite(value)


# ------------------------------------------------------------ frame 32 B


@dataclass(frozen=True)
class GovernorState:
    """Frame operacional de 32 B (telemetria local, CRC em ``[0..28]``)."""

    coherence_r: float
    identity_confidence: float
    free_energy: float
    flow_regime: int
    niche_role: int
    lan_peers: int
    cycle_us: int
    period_us: int

    @classmethod
    def decode(cls, raw: bytes) -> GovernorState:
        fields = unpack_state(raw)
        return cls(
            coherence_r=float(fields["coherence_r"]),  # type: ignore[arg-type]
            identity_confidence=float(fields["identity_confidence"]),  # type: ignore[arg-type]
            free_energy=float(fields["free_energy"]),  # type: ignore[arg-type]
            flow_regime=int(fields["flow_regime"]),  # type: ignore[arg-type]
            niche_role=int(fields["niche_role"]),  # type: ignore[arg-type]
            lan_peers=int(fields["lan_peers"]),  # type: ignore[arg-type]
            cycle_us=int(fields["cycle_us"]),  # type: ignore[arg-type]
            period_us=int(fields["period_us"]),  # type: ignore[arg-type]
        )

    @classmethod
    def decode_frame_v2(cls, raw: bytes) -> GovernorState:
        """Metade de estado do frame ``AEAF`` v2 (112 B)."""
        _, fields = unpack_frame_v2(raw)
        return cls(
            coherence_r=float(fields["coherence_r"]),  # type: ignore[arg-type]
            identity_confidence=float(fields["identity_confidence"]),  # type: ignore[arg-type]
            free_energy=float(fields["free_energy"]),  # type: ignore[arg-type]
            flow_regime=int(fields["flow_regime"]),  # type: ignore[arg-type]
            niche_role=int(fields["niche_role"]),  # type: ignore[arg-type]
            lan_peers=int(fields["lan_peers"]),  # type: ignore[arg-type]
            cycle_us=int(fields["cycle_us"]),  # type: ignore[arg-type]
            period_us=int(fields["period_us"]),  # type: ignore[arg-type]
        )

    def encode(self) -> bytes:
        return pack_state(
            coherence_r=self.coherence_r,
            identity_confidence=self.identity_confidence,
            free_energy=self.free_energy,
            flow_regime=self.flow_regime,
            niche_role=self.niche_role,
            lan_peers=self.lan_peers,
            cycle_us=self.cycle_us,
            period_us=self.period_us,
        )


# ---------------------------------------------------------------- view


@dataclass(frozen=True)
class System0View:
    """Leitura reconciliada de um ciclo (ou vazia, se o governador não roda).

    ``posture`` é ``None`` sem S0: o AETHER não assina postura que não mediu e
    este leitor não inventa uma. ``error`` guarda o motivo tipado quando um dos
    frames existe mas não é válido. ``epoch_reset`` marca a leitura em que um
    ``older_tick`` persistente foi re-ancorado (restart do governor).
    """

    s0: S0Snapshot | None = None
    state: GovernorState | None = None
    source: str = "none"
    divergence: str | None = None
    error: str | None = None
    state_error: str | None = None
    epoch_reset: bool = False

    @property
    def posture(self) -> str | None:
        """``SystemPosture`` com a precedência do motor (``None`` sem S0)."""
        s0 = self.s0
        if s0 is None:
            return None
        degraded = s0.flags & FLAG_DEGRADED_LOCKED or (
            s0.contradictions >= DEGRADED_CONTRADICTIONS
        )
        if degraded:
            return "DegradedLocked"
        state = self.state
        if state is not None and _finite(state.identity_confidence):
            if state.identity_confidence < IDENTITY_ALERT_THRESHOLD:
                return "IdentityAlert"
        if s0.flow_regime == REGIME_CRITICAL:
            return "HighThermalLoad"
        if _finite(s0.free_energy) and s0.free_energy > THERMAL_FREE_ENERGY_THRESHOLD:
            return "HighThermalLoad"
        if s0.flow_regime == REGIME_DEEP_FOCUS:
            return "DeepFocus"
        return "Normal"

    @property
    def posture_code(self) -> int | None:
        posture = self.posture
        return None if posture is None else POSTURES.index(posture)

    @property
    def admission(self) -> str:
        """Admissão do frame aceito; ``quarantine`` quando não há S0 válido."""
        if self.s0 is None:
            return "quarantine"
        return self.s0.admit(self.divergence)

    @property
    def identity_confidence(self) -> float | None:
        """Só o frame de 32 B carrega identidade; o S0 não tem esse campo."""
        return None if self.state is None else self.state.identity_confidence

    @property
    def free_energy(self) -> float | None:
        if self.s0 is not None:
            return self.s0.free_energy
        return None if self.state is None else self.state.free_energy

    @property
    def flow_regime(self) -> int | None:
        if self.s0 is not None:
            return self.s0.flow_regime
        return None if self.state is None else self.state.flow_regime

    @property
    def tick(self) -> int | None:
        return None if self.s0 is None else self.s0.tick

    @property
    def cert_digest(self) -> str | None:
        return None if self.s0 is None else self.s0.cert_digest_hex

    @property
    def suppress_notifications(self) -> bool:
        """``DeepFocus``: reter interrupções proativas não críticas (HUD)."""
        return self.posture == "DeepFocus"

    @property
    def identity_alert(self) -> bool:
        """Zero-trust: identidade caiu (só o frame de 32 B sabe disso)."""
        identity = self.identity_confidence
        if identity is None or not _finite(identity):
            return False
        return identity < IDENTITY_ALERT_THRESHOLD

    @property
    def degraded_locked(self) -> bool:
        return self.posture == "DegradedLocked"

    @property
    def allows_effects(self) -> bool:
        """Deny-default: só admissão ``allow``/``throttle`` permite efeito.

        Postura e admissão são fontes diferentes: a admissão já captura
        quarentena por contradições/erro/regime/NaN, ``require_hitl`` e
        ``older_tick``. Derivar de só uma das duas permitia efeito num quadro
        em quarentena com postura ``Normal``.
        """
        if self.admission not in ("allow", "throttle"):
            return False
        # O frame de 32 B carrega o sinal de identidade, que a admissão do S0
        # não vê; postura degradada por latch também não aparece no admit().
        return self.posture not in (None, "IdentityAlert", "DegradedLocked")

    def as_dict(self) -> dict[str, object]:
        """Resumo plano para log/trace (sem bytes crus)."""
        return {
            "posture": self.posture,
            "posture_code": self.posture_code,
            "admission": self.admission,
            "tick": self.tick,
            "identity_confidence": self.identity_confidence,
            "free_energy": self.free_energy,
            "flow_regime": self.flow_regime,
            "cert_digest": self.cert_digest,
            "divergence": self.divergence,
            "epoch_reset": self.epoch_reset,
            "source": self.source,
            "error": self.error,
            "state_error": self.state_error,
        }


# ---------------------------------------------------------------- caminhos


def shared_dir() -> Path:
    """Diretório dos frames, na mesma ordem do motor."""
    raw = os.environ.get("AETHER_S0_DIR", "").strip()
    if raw:
        return Path(raw)
    shm = Path("/dev/shm")
    if shm.is_dir():
        return shm
    return Path(tempfile.gettempdir())


def default_s0_path() -> Path:
    raw = os.environ.get("AETHER_S0_PATH", "").strip()
    return Path(raw) if raw else shared_dir() / "aether_s0.bin"


def default_state_path() -> Path:
    raw = os.environ.get("AETHER_STATE_PATH", "").strip()
    return Path(raw) if raw else shared_dir() / "aether_state.bin"


def default_frame_path() -> Path:
    """Frame v2 ``AEAF`` de 112 B (S0 + estado no mesmo rename)."""
    raw = os.environ.get("AETHER_FRAME_PATH", "").strip()
    return Path(raw) if raw else shared_dir() / "aether_frame.bin"


# ---------------------------------------------------------------- leitor


class System0Reader:
    """Leitor read-only dos frames, com reconciliação sem LWW.

    ``read()`` nunca levanta por frame ausente/corrompido: devolve a view com
    ``error`` e ``admission="quarantine"`` (quem chama decide degradar). O
    tick aceito é lembrado entre leituras, então leitura antiga de arquivo
    substituído não "volta no tempo".

    Um restart do governor publica ticks menores com certificado novo; o
    leitor responde com ``quarantine`` (nunca ``allow`` cego) e re-ancora o
    epoch após :data:`REANCHOR_AFTER` leituras consecutivas, marcando
    ``epoch_reset`` na view.
    """

    def __init__(
        self,
        s0_path: str | Path | None = None,
        state_path: str | Path | None = None,
        frame_path: str | Path | None = None,
        max_age_s: float | None = None,
    ) -> None:
        # Aceita o diretório compartilhado (``--s0 <dir>``) ou o arquivo: o
        # AETHER publica ``aether_s0.bin``/``aether_state.bin`` num diretório,
        # e passar o diretório antes virava ``error='io'`` (IsADirectory).
        s0 = Path(s0_path) if s0_path is not None else default_s0_path()
        if s0.is_dir():
            s0 = s0 / "aether_s0.bin"
        self.s0_path = s0
        state = Path(state_path) if state_path is not None else default_state_path()
        if state.is_dir():
            state = state / "aether_state.bin"
        self.state_path = state
        self.frame_path = Path(frame_path) if frame_path is not None else default_frame_path()
        # stale: produtor parado não pode parecer "saudável" para sempre.
        # 0 desliga (modo legado); default 2 s cobre a cadência de 250 ms.
        raw_age = os.environ.get("JARBAS_S0_MAX_AGE_S", "2.0")
        self.max_age_s = max_age_s if max_age_s is not None else float(raw_age)
        self._last_s0: S0Snapshot | None = None
        self._older_streak = 0

    def read(self) -> System0View:
        error: str | None = None
        s0: S0Snapshot | None = None
        state_from_frame: GovernorState | None = None
        from_v2 = False
        source = str(self.s0_path)

        # v2 primeiro: um único frame atômico elimina a janela cross-file.
        # Se o frame existe mas é inválido, NÃO caímos para v1 em silêncio.
        if self.frame_path.is_file():
            try:
                raw_frame = self.frame_path.read_bytes()
                s0 = S0Snapshot.decode_frame_v2(raw_frame)
                state_from_frame = GovernorState.decode_frame_v2(raw_frame)
                from_v2 = True
                source = str(self.frame_path)
                if (
                    self.max_age_s > 0
                    and time.time() - self.frame_path.stat().st_mtime > self.max_age_s
                ):
                    error = "stale"
                    s0 = None
            except FrameError as exc:
                error = f"v2_{exc.reason}"
            except OSError:
                error = "v2_io"

        if not from_v2 and error is None:
            try:
                s0 = S0Snapshot.decode(self.s0_path.read_bytes())
            except FileNotFoundError:
                error = "missing"
            except FrameError as exc:
                error = exc.reason
            except OSError:
                error = "io"
            if (
                s0 is not None
                and self.max_age_s > 0
                and time.time() - self.s0_path.stat().st_mtime > self.max_age_s
            ):
                error = "stale"
                s0 = None

        divergence: str | None = None
        epoch_reset = False
        if s0 is not None and self._last_s0 is not None:
            divergence = s0.reconcile(self._last_s0)
            if divergence is None:
                self._last_s0 = s0
                self._older_streak = 0
            elif divergence == "older_tick" and s0.cert_digest != self._last_s0.cert_digest:
                self._older_streak += 1
                if self._older_streak >= REANCHOR_AFTER:
                    # Evidência forte: N leituras consecutivas com certificado
                    # novo. Só então o epoch é re-ancorado (sem allow cego).
                    self._last_s0 = s0
                    self._older_streak = 0
                    divergence = None
                    epoch_reset = True
                else:
                    s0 = self._last_s0
            else:
                # Contradição, ou retrocesso com o mesmo certificado: não
                # sobrescreve o aceito e não re-ancora.
                s0 = self._last_s0
        elif s0 is not None:
            self._last_s0 = s0
            self._older_streak = 0

        state: GovernorState | None = state_from_frame
        state_error: str | None = None
        if from_v2:
            if error == "stale":
                state = None
                state_error = "stale"
        else:
            try:
                state = GovernorState.decode(self.state_path.read_bytes())
            except FileNotFoundError:
                state_error = "missing"
            except FrameError as exc:
                state_error = exc.reason
            except OSError:
                state_error = "io"
            if (
                state is not None
                and self.max_age_s > 0
                and time.time() - self.state_path.stat().st_mtime > self.max_age_s
            ):
                state = None
                state_error = "stale"

        return System0View(
            s0=s0,
            state=state,
            source="none" if s0 is None else source,
            divergence=divergence,
            error=error,
            state_error=state_error,
            epoch_reset=epoch_reset,
        )

    def last_accepted(self) -> S0Snapshot | None:
        """Último frame S0 aceito (para diagnóstico/serialização)."""
        return self._last_s0

    def reset(self) -> None:
        """Esquece o tick aceito (ex.: troca de organismo numa federação)."""
        self._last_s0 = None
        self._older_streak = 0


def read_system0(
    s0_path: str | Path | None = None,
    state_path: str | Path | None = None,
) -> System0View:
    """Leitura avulsa, sem memória de tick (para uma consulta só)."""
    return System0Reader(s0_path=s0_path, state_path=state_path).read()


__all__ = [
    "AUTH_TIERS",
    "DEGRADED_CONTRADICTIONS",
    "FLAG_DEGRADED_LOCKED",
    "FrameError",
    "GovernorState",
    "IDENTITY_ALERT_THRESHOLD",
    "POSTURES",
    "QUARANTINE_ERR",
    "REANCHOR_AFTER",
    "REGIME_CRITICAL",
    "REGIME_DEEP_FOCUS",
    "S0Snapshot",
    "SNAPSHOT_BYTES",
    "SNAPSHOT_CRC_SPAN",
    "SNAPSHOT_MAGIC",
    "SNAPSHOT_SUPPORTED_VERSIONS",
    "SNAPSHOT_VERSION",
    "STATE_BYTES",
    "System0Reader",
    "System0View",
    "THERMAL_FREE_ENERGY_THRESHOLD",
    "THROTTLE_ERR",
    "crc32_ieee",
    "default_s0_path",
    "default_state_path",
    "read_system0",
    "shared_dir",
]
