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

Duas regras que este leitor herda do motor e não negocia:

1. **Sem LWW.** Tick retrocedido é rejeitado (não sobrescreve); mesmo tick com
   digest diferente é contradição tipada — o chamador escala para humano.
2. **Fail-closed.** Frame ausente/corrompido não vira zero silencioso: a view
   sai com ``admission="quarantine"`` e ``allows_effects=False``.

A postura vem do S0 (é o AETHER que a assina); o frame de 32 B só acrescenta
``identity_confidence`` e os tempos, que o S0 não carrega.
"""

from __future__ import annotations

import hashlib
import math
import os
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------- contrato

SNAPSHOT_BYTES = 80
SNAPSHOT_MAGIC = b"AES0"
SNAPSHOT_VERSION = 1
SNAPSHOT_CRC_SPAN = 76
_CERT_DIGEST_OFFSET = 40
_NICHE_ROLE_OFFSET = 37
_FLAGS_OFFSET = 38

STATE_BYTES = 32
STATE_CRC_SPAN = 28

#: Bit 0 de ``flags``: o ``DegradationLatch`` está travado.
FLAG_DEGRADED_LOCKED = 0b0000_0001
#: Escada de autoridade publicada no frame (sem 255: sanção humana não viaja).
AUTH_TIERS = (96, 120, 128, 200)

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


def crc32_ieee(data: bytes) -> int:
    """CRC-32 IEEE (polinômio refletido ``0xEDB88320``), igual ao do motor."""
    crc = 0xFFFF_FFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            mask = -(crc & 1)
            crc = (crc >> 1) ^ (0xEDB8_8320 & mask)
    return (~crc) & 0xFFFF_FFFF


class FrameError(ValueError):
    """Frame inválido. ``reason`` é estável para log/telemetria."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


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
        if len(raw) != SNAPSHOT_BYTES:
            raise FrameError("bad_size", f"{len(raw)} bytes, esperado 80")
        version, size = struct.unpack_from("<HH", raw, 4)
        if raw[:4] != SNAPSHOT_MAGIC or version != SNAPSHOT_VERSION or size != 80:
            raise FrameError(
                "bad_header", f"magic/versão/tamanho {raw[:4]!r}/{version}/{size}"
            )
        (want_crc,) = struct.unpack_from("<I", raw, SNAPSHOT_CRC_SPAN)
        if crc32_ieee(raw[:SNAPSHOT_CRC_SPAN]) != want_crc:
            raise FrameError("bad_crc", "CRC-32 do S0 não confere")
        (tick,) = struct.unpack_from("<Q", raw, 8)
        r_order, free_energy, self_field_err = struct.unpack_from("<fff", raw, 16)
        (contradictions,) = struct.unpack_from("<I", raw, 28)
        (flags,) = struct.unpack_from("<H", raw, _FLAGS_OFFSET)
        return cls(
            tick=tick,
            r_order=r_order,
            free_energy=free_energy,
            self_field_err=self_field_err,
            contradictions=contradictions,
            flow_regime=raw[32],
            niche_role=raw[_NICHE_ROLE_OFFSET],
            flags=flags,
            cert_digest=raw[_CERT_DIGEST_OFFSET : _CERT_DIGEST_OFFSET + 32],
        )

    def encode(self) -> bytes:
        """Serializa no layout do contrato (útil para fixtures e testes)."""
        body = bytearray(SNAPSHOT_CRC_SPAN)
        body[0:4] = SNAPSHOT_MAGIC
        struct.pack_into("<HH", body, 4, SNAPSHOT_VERSION, SNAPSHOT_BYTES)
        struct.pack_into("<Q", body, 8, self.tick)
        struct.pack_into(
            "<fff", body, 16, self.r_order, self.free_energy, self.self_field_err
        )
        struct.pack_into("<I", body, 28, self.contradictions)
        body[32] = self.flow_regime
        body[33:37] = bytes(AUTH_TIERS)
        body[_NICHE_ROLE_OFFSET] = self.niche_role
        struct.pack_into("<H", body, _FLAGS_OFFSET, self.flags)
        body[_CERT_DIGEST_OFFSET : _CERT_DIGEST_OFFSET + 32] = self.cert_digest
        return bytes(body) + struct.pack("<I", crc32_ieee(bytes(body)))

    @property
    def content_digest(self) -> bytes:
        """SHA-256 do corpo canônico (76 B): identidade do conteúdo."""
        return hashlib.sha256(self.encode()[:SNAPSHOT_CRC_SPAN]).digest()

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
        if len(raw) != STATE_BYTES:
            raise FrameError("bad_size", f"{len(raw)} bytes, esperado 32")
        (want_crc,) = struct.unpack_from("<I", raw, STATE_CRC_SPAN)
        if crc32_ieee(raw[:STATE_CRC_SPAN]) != want_crc:
            raise FrameError("bad_crc", "CRC-32 do state não confere")
        coherence_r, identity, free_energy = struct.unpack_from("<fff", raw, 0)
        (lan_peers,) = struct.unpack_from("<H", raw, 14)
        cycle_us, period_us = struct.unpack_from("<II", raw, 16)
        return cls(
            coherence_r=coherence_r,
            identity_confidence=identity,
            free_energy=free_energy,
            flow_regime=raw[12],
            niche_role=raw[13],
            lan_peers=lan_peers,
            cycle_us=cycle_us,
            period_us=period_us,
        )

    def encode(self) -> bytes:
        body = bytearray(STATE_CRC_SPAN)
        struct.pack_into(
            "<fff",
            body,
            0,
            self.coherence_r,
            self.identity_confidence,
            self.free_energy,
        )
        body[12] = self.flow_regime
        body[13] = self.niche_role
        struct.pack_into("<H", body, 14, self.lan_peers)
        struct.pack_into("<II", body, 16, self.cycle_us, self.period_us)
        return bytes(body) + struct.pack("<I", crc32_ieee(bytes(body)))


# ---------------------------------------------------------------- view


@dataclass(frozen=True)
class System0View:
    """Leitura reconciliada de um ciclo (ou vazia, se o governador não roda).

    ``posture`` é ``None`` sem S0: o AETHER não assina postura que não mediu e
    este leitor não inventa uma. ``error`` guarda o motivo tipado quando um dos
    frames existe mas não é válido.
    """

    s0: S0Snapshot | None = None
    state: GovernorState | None = None
    source: str = "none"
    divergence: str | None = None
    error: str | None = None
    state_error: str | None = None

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
        """Deny-default: sem S0 assinado não há permissão de efeito."""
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


# ---------------------------------------------------------------- leitor


class System0Reader:
    """Leitor read-only dos frames, com reconciliação sem LWW.

    ``read()`` nunca levanta por frame ausente/corrompido: devolve a view com
    ``error`` e ``admission="quarantine"`` (quem chama decide degradar). O
    tick aceito é lembrado entre leituras, então leitura antiga de arquivo
    substituído não "volta no tempo".
    """

    def __init__(
        self,
        s0_path: str | Path | None = None,
        state_path: str | Path | None = None,
    ) -> None:
        self.s0_path = Path(s0_path) if s0_path is not None else default_s0_path()
        self.state_path = (
            Path(state_path) if state_path is not None else default_state_path()
        )
        self._last_s0: S0Snapshot | None = None

    def read(self) -> System0View:
        error: str | None = None
        s0: S0Snapshot | None = None
        try:
            s0 = S0Snapshot.decode(self.s0_path.read_bytes())
        except FileNotFoundError:
            error = "missing"
        except FrameError as exc:
            error = exc.reason
        except OSError:
            error = "io"

        divergence: str | None = None
        if s0 is not None and self._last_s0 is not None:
            divergence = s0.reconcile(self._last_s0)
            if divergence is None:
                self._last_s0 = s0
            else:
                # Contradição ou retrocesso: não sobrescreve o aceito.
                s0 = self._last_s0
        elif s0 is not None:
            self._last_s0 = s0

        state: GovernorState | None = None
        state_error: str | None = None
        try:
            state = GovernorState.decode(self.state_path.read_bytes())
        except FileNotFoundError:
            state_error = "missing"
        except FrameError as exc:
            state_error = exc.reason
        except OSError:
            state_error = "io"

        return System0View(
            s0=s0,
            state=state,
            source="none" if s0 is None else str(self.s0_path),
            divergence=divergence,
            error=error,
            state_error=state_error,
        )

    def last_accepted(self) -> S0Snapshot | None:
        """Último frame S0 aceito (para diagnóstico/serialização)."""
        return self._last_s0

    def reset(self) -> None:
        """Esquece o tick aceito (ex.: troca de organismo numa federação)."""
        self._last_s0 = None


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
    "REGIME_CRITICAL",
    "REGIME_DEEP_FOCUS",
    "S0Snapshot",
    "SNAPSHOT_BYTES",
    "SNAPSHOT_MAGIC",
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
