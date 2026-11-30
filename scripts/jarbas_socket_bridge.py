#!/usr/bin/env python3
"""Ponte externa JARBAS ⇄ AETHER — stdout/stdlib pura.

O orquestrador (JARBAS) não fala com o núcleo: ele lê os **dois** contratos
binários publicados e/ou conversa com a borda HTTP. Este módulo é a ponta
externa dessa tomada, sem dependências (só `struct`, `zlib`, `hashlib`,
`json`, `urllib`, `os`).

Contratos lidos (nada é inventado; layout congelado no núcleo):

* `S0Snapshot` v1 — **80 bytes**, `src/core/s0_snapshot.rs`:
  `magic b"AES0"` (0..4), `version u16` (4..6), `bytes u16 = 80` (6..8),
  `tick u64` (8..16), `r_order f32` (16..20), `free_energy f32` (20..24),
  `self_field_err f32` (24..28), `contradictions u32` (28..32),
  `flow_regime u8` (32), `auth_tiers [u8;4] = [96,120,128,200]` (33..37),
  `niche_role u8` (37), `flags u16` (38..40; bit 0 = `DEGRADED_LOCKED`),
  `cert_digest [u8;32]` (40..72), reservado (72..76), `crc32` de `0..76`
  (76..80).
* frame operacional — **32 bytes**, `src/platform/state_bridge.rs`:
  `coherence_r f32` (0..4), `identity_confidence f32` (4..8),
  `free_energy f32` (8..12), `flow_regime u8` (12), `niche_role u8` (13),
  `lan_peers u16` (14..16), `cycle_us u32` (16..20), `period_us u32`
  (20..24), reservado (24..28), `crc32` de `0..28` (28..32).

O `identity_confidence` (o ponto cego do `IdentityAlert`) existe **só** no
frame de 32 B; `cert_digest` e `auth_tiers` só no de 80 B. Por isso o leitor
combina os dois numa postura operacional (`SystemPosture`) com a **mesma**
precedência do núcleo (`src/core/system_posture.rs`).

Uso::

    python scripts/jarbas_socket_bridge.py --self-test
    python scripts/jarbas_socket_bridge.py --posture
    python scripts/jarbas_socket_bridge.py --url http://127.0.0.1:8100 --remote-posture
    python scripts/jarbas_socket_bridge.py --url http://127.0.0.1:8100 \
        --decide '{"q1": {"subject":"Brasil","relation":"capital","intent":"query"}}'

Token e HITL do servidor, quando houver, vêm de `AETHER_API_TOKEN` /
`AETHER_HITL_TOKEN` (ou `--token` / `--hitl`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

# O pacote vive em ``python/``; este script em ``scripts/``. Sem instalação,
# o bootstrap abaixo é o que torna a ponte executável de qualquer cwd.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT / "python") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "python"))

# ---------------------------------------------------------------- constantes
# O contrato binário vive no pacote (`jarbas_system0.contracts`): a ponte usa o
# **mesmo** layout/versão/CRC em vez de reimplementar o codec com outro rigor.
from jarbas_system0.contracts import (  # noqa: E402
    S0_AUTH_TIERS,
    S0_BYTES,
    S0_CRC_SPAN,
    S0_MAGIC,
    S0_STRUCT,
    S0_VERSION,
    STATE_BYTES,
    STATE_CRC_SPAN,
    STATE_STRUCT,
    FrameError as ContractFrameError,
    unpack_s0,
    unpack_state,
)

S0_FLAG_DEGRADED_LOCKED = 0x0001

POSTURE_NORMAL = 0
POSTURE_DEEP_FOCUS = 1
POSTURE_HIGH_THERMAL_LOAD = 2
POSTURE_IDENTITY_ALERT = 3
POSTURE_DEGRADED_LOCKED = 4
POSTURE_NAMES = {
    POSTURE_NORMAL: "Normal",
    POSTURE_DEEP_FOCUS: "DeepFocus",
    POSTURE_HIGH_THERMAL_LOAD: "HighThermalLoad",
    POSTURE_IDENTITY_ALERT: "IdentityAlert",
    POSTURE_DEGRADED_LOCKED: "DegradedLocked",
}

# Limiares do núcleo (`src/core/system_posture.rs`).
IDENTITY_ALERT_THRESHOLD = 0.60
THERMAL_FREE_ENERGY_THRESHOLD = 0.25
DEGRADED_CONTRADICTIONS = 3
REGIME_CRITICAL = 3
REGIME_DEEP_FOCUS = 1

# Receita do digest de decisão (`src/api/decision_port.rs`).
DECISION_RECIPE = "aether.decision/2"
NO_POSTURE_CODE = 255
FLOAT_SCALE = 1_000_000


class FrameError(ContractFrameError):
    """Frame binário fora do contrato (tamanho, magic, versão, CRC ou layout)."""


# ------------------------------------------------------------------- helpers


def crc32_ieee(data: bytes) -> int:
    """CRC-32 IEEE (polinômio refletido 0xEDB88320), como o núcleo."""
    return zlib.crc32(data) & 0xFFFFFFFF


def shared_dir() -> str:
    """`AETHER_S0_DIR` → `/dev/shm` → temp: mesma ordem do `state_bridge`."""
    override = os.environ.get("AETHER_S0_DIR")
    if override:
        return override
    if os.path.isdir("/dev/shm"):
        return "/dev/shm"
    return tempfile.gettempdir()


def default_s0_path() -> str:
    return os.path.join(shared_dir(), "aether_s0.bin")


def default_state_path() -> str:
    return os.path.join(shared_dir(), "aether_state.bin")


def _finite(value: float) -> bool:
    return not (math.isnan(value) or math.isinf(value))


# ---------------------------------------------------------------- S0Snapshot


@dataclass(frozen=True)
class S0Frame:
    """Contrato `S0Snapshot` v1 já validado (CRC e magic conferidos)."""

    tick: int
    r_order: float
    free_energy: float
    self_field_err: float
    contradictions: int
    flow_regime: int
    niche_role: int
    flags: int
    cert_digest: bytes
    auth_tiers: bytes
    version: int
    raw: bytes

    @property
    def degraded_locked(self) -> bool:
        return bool(self.flags & S0_FLAG_DEGRADED_LOCKED)

    @property
    def cert_digest_hex(self) -> str:
        return self.cert_digest.hex()

    @property
    def content_digest(self) -> str:
        """SHA-256 dos 76 bytes de corpo (identidade por conteúdo)."""
        return hashlib.sha256(self.raw[:S0_CRC_SPAN]).hexdigest()

    def as_dict(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "r_order": self.r_order,
            "free_energy": self.free_energy,
            "self_field_err": self.self_field_err,
            "contradictions": self.contradictions,
            "flow_regime": self.flow_regime,
            "niche_role": self.niche_role,
            "flags": self.flags,
            "degraded_locked": self.degraded_locked,
            "cert_digest": self.cert_digest_hex,
            "content_digest": self.content_digest,
        }


def decode_s0(raw: bytes) -> S0Frame:
    """Decodifica os 80 bytes pelo contrato único; qualquer desvio é `FrameError`."""
    try:
        fields = unpack_s0(raw)
    except ContractFrameError as exc:
        raise FrameError(str(exc)) from exc
    return S0Frame(
        tick=int(fields["tick"]),  # type: ignore[arg-type]
        r_order=float(fields["r_order"]),  # type: ignore[arg-type]
        free_energy=float(fields["free_energy"]),  # type: ignore[arg-type]
        self_field_err=float(fields["self_field_err"]),  # type: ignore[arg-type]
        contradictions=int(fields["contradictions"]),  # type: ignore[arg-type]
        flow_regime=int(fields["flow_regime"]),  # type: ignore[arg-type]
        niche_role=int(fields["niche_role"]),  # type: ignore[arg-type]
        flags=int(fields["flags"]),  # type: ignore[arg-type]
        cert_digest=fields["cert_digest"],  # type: ignore[arg-type]
        auth_tiers=fields["auth_tiers"],  # type: ignore[arg-type]
        version=int(fields["version"]),  # type: ignore[arg-type]
        raw=raw,
    )


def encode_s0(
    tick: int = 0,
    *,
    r_order: float = 0.0,
    free_energy: float = 0.0,
    self_field_err: float = 0.0,
    contradictions: int = 0,
    flow_regime: int = 0,
    niche_role: int = 0,
    flags: int = 0,
    cert_digest: bytes = b"\x00" * 32,
    version: int = S0_VERSION,
) -> bytes:
    """Monta um frame válido (publicação de teste/simulação)."""
    if len(cert_digest) != 32:
        raise FrameError("S0: cert_digest deve ter 32 bytes")
    body = S0_STRUCT.pack(
        S0_MAGIC,
        version,
        S0_BYTES,
        tick,
        r_order,
        free_energy,
        self_field_err,
        contradictions,
        flow_regime,
        S0_AUTH_TIERS,
        niche_role,
        flags,
        cert_digest,
        b"\x00" * 4,
        0,
    )[:S0_CRC_SPAN]
    return body + struct.pack("<I", crc32_ieee(body))


def reconcile(prev: Optional[S0Frame], cur: S0Frame) -> Optional[str]:
    """Divergência tipada, sem LWW (`Divergence` do núcleo).

    Devolve `"older_tick"`, `"same_tick_different_digest"` ou `None`
    (avanço monotônico ou primeiro quadro).
    """
    if prev is None:
        return None
    if cur.tick < prev.tick:
        return "older_tick"
    if cur.tick == prev.tick and cur.content_digest != prev.content_digest:
        return "same_tick_different_digest"
    return None


# ------------------------------------------------------------ frame de 32 B


@dataclass(frozen=True)
class GovernorState:
    """Frame operacional de 32 B (identidade/regime/papel)."""

    coherence_r: float = 1.0
    identity_confidence: float = 1.0
    free_energy: float = 0.0
    flow_regime: int = 0
    niche_role: int = 0
    lan_peers: int = 0
    cycle_us: int = 0
    period_us: int = 0
    raw: bytes = field(default=b"", compare=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "coherence_r": self.coherence_r,
            "identity_confidence": self.identity_confidence,
            "free_energy": self.free_energy,
            "flow_regime": self.flow_regime,
            "niche_role": self.niche_role,
            "lan_peers": self.lan_peers,
            "cycle_us": self.cycle_us,
            "period_us": self.period_us,
        }


def decode_state(raw: bytes) -> GovernorState:
    """Decodifica os 32 bytes pelo contrato único; CRC-32 sobre 0..28 é o juiz."""
    try:
        fields = unpack_state(raw)
    except ContractFrameError as exc:
        raise FrameError(str(exc)) from exc
    return GovernorState(
        coherence_r=float(fields["coherence_r"]),  # type: ignore[arg-type]
        identity_confidence=float(fields["identity_confidence"]),  # type: ignore[arg-type]
        free_energy=float(fields["free_energy"]),  # type: ignore[arg-type]
        flow_regime=int(fields["flow_regime"]),  # type: ignore[arg-type]
        niche_role=int(fields["niche_role"]),  # type: ignore[arg-type]
        lan_peers=int(fields["lan_peers"]),  # type: ignore[arg-type]
        cycle_us=int(fields["cycle_us"]),  # type: ignore[arg-type]
        period_us=int(fields["period_us"]),  # type: ignore[arg-type]
        raw=raw,
    )


def encode_state(
    *,
    coherence_r: float = 1.0,
    identity_confidence: float = 1.0,
    free_energy: float = 0.0,
    flow_regime: int = 0,
    niche_role: int = 0,
    lan_peers: int = 0,
    cycle_us: int = 0,
    period_us: int = 0,
) -> bytes:
    body = STATE_STRUCT.pack(
        coherence_r,
        identity_confidence,
        free_energy,
        flow_regime,
        niche_role,
        lan_peers,
        cycle_us,
        period_us,
        0,
    )[:STATE_CRC_SPAN]
    return body + struct.pack("<I", crc32_ieee(body))


# ------------------------------------------------------------------ postura


def derive_posture(s0: Optional[S0Frame], state: Optional[GovernorState]) -> int:
    """Postura operacional com a precedência do núcleo (fail-closed sem S0).

    Sem `S0Snapshot` não há postura assinada: devolve `DegradedLocked`
    (o consumidor deve tratar como "não medido", nunca como `Normal`).
    """
    if s0 is None:
        return POSTURE_DEGRADED_LOCKED
    if s0.degraded_locked or s0.contradictions >= DEGRADED_CONTRADICTIONS:
        return POSTURE_DEGRADED_LOCKED
    if state is not None and _finite(state.identity_confidence):
        if state.identity_confidence < IDENTITY_ALERT_THRESHOLD:
            return POSTURE_IDENTITY_ALERT
    if s0.flow_regime == REGIME_CRITICAL or (
        _finite(s0.free_energy) and s0.free_energy > THERMAL_FREE_ENERGY_THRESHOLD
    ):
        return POSTURE_HIGH_THERMAL_LOAD
    if s0.flow_regime == REGIME_DEEP_FOCUS:
        return POSTURE_DEEP_FOCUS
    return POSTURE_NORMAL


def posture_name(code: int) -> str:
    return POSTURE_NAMES.get(code, "Unknown")


@dataclass(frozen=True)
class System0:
    """Os dois frames lidos juntos: S0 80 B + estado 32 B."""

    s0: Optional[S0Frame]
    state: Optional[GovernorState]
    s0_valid: bool
    state_valid: bool
    errors: tuple[str, ...] = ()
    s0_path: str = ""
    state_path: str = ""

    @property
    def posture(self) -> int:
        return derive_posture(self.s0, self.state)

    @property
    def signed(self) -> bool:
        """Há contrato S0 válido (a postura é assinada)."""
        return self.s0 is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "posture": posture_name(self.posture),
            "posture_code": self.posture,
            "signed": self.signed,
            "s0": self.s0.as_dict() if self.s0 else None,
            "state": self.state.as_dict() if self.state else None,
            "errors": list(self.errors),
            "paths": {"s0": self.s0_path, "state": self.state_path},
        }


def read_frames(s0_path: Optional[str] = None, state_path: Optional[str] = None) -> System0:
    """Lê e valida os dois contratos; ausência/inválido não explode (reporta)."""
    s0_file = s0_path or os.environ.get("AETHER_S0_PATH") or default_s0_path()
    state_file = state_path or os.environ.get("AETHER_STATE_PATH") or default_state_path()
    errors: list[str] = []

    s0: Optional[S0Frame] = None
    try:
        with open(s0_file, "rb") as handle:
            s0 = decode_s0(handle.read())
    except FileNotFoundError:
        errors.append(f"s0 ausente: {s0_file}")
    except FrameError as exc:
        errors.append(str(exc))
    except OSError as exc:
        errors.append(f"s0 ilegível: {exc}")

    state: Optional[GovernorState] = None
    try:
        with open(state_file, "rb") as handle:
            state = decode_state(handle.read())
    except FileNotFoundError:
        errors.append(f"state ausente: {state_file}")
    except FrameError as exc:
        errors.append(str(exc))
    except OSError as exc:
        errors.append(f"state ilegível: {exc}")

    return System0(
        s0=s0,
        state=state,
        s0_valid=s0 is not None,
        state_valid=state is not None,
        errors=tuple(errors),
        s0_path=s0_file,
        state_path=state_file,
    )


# --------------------------------------------------- digest de decisão (v2)


class CanonicalHasher:
    """Espelho de `src/core/canonical.rs` (prefixo de comprimento, LE)."""

    def __init__(self) -> None:
        self._h = hashlib.sha256()

    def feed_str(self, value: str) -> "CanonicalHasher":
        data = value.encode("utf-8")
        self._h.update(struct.pack("<Q", len(data)))
        self._h.update(data)
        return self

    def feed_u8(self, value: int) -> "CanonicalHasher":
        self._h.update(struct.pack("<B", value & 0xFF))
        return self

    def feed_u32(self, value: int) -> "CanonicalHasher":
        self._h.update(struct.pack("<I", value & 0xFFFFFFFF))
        return self

    def feed_u64(self, value: int) -> "CanonicalHasher":
        self._h.update(struct.pack("<Q", value & 0xFFFFFFFFFFFFFFFF))
        return self

    def feed_i64(self, value: int) -> "CanonicalHasher":
        self._h.update(struct.pack("<q", value))
        return self

    def feed_f32(self, value: float) -> "CanonicalHasher":
        if not _finite(value):
            return self.feed_i64(-(2**63))
        scaled = float(value) * FLOAT_SCALE
        quantized = int(math.floor(scaled + 0.5)) if scaled >= 0 else int(math.ceil(scaled - 0.5))
        return self.feed_i64(0 if quantized == 0 else quantized)

    def hexdigest(self) -> str:
        return self._h.hexdigest()


def decision_digest(
    *,
    subject: str,
    relation: str,
    intent: str,
    effect: str,
    effective_authority: int,
    violations: int,
    self_field_err: float,
    posture_code: int,
    tick: int,
    verdict: str,
    reason: str,
) -> str:
    """Digest canônico da decisão AETHER — mesma receita do port Rust.

    Ordem (tudo prefixado; `f32` quantizado em 1e-6): `aether.decision/2`,
    `subject`, `relation`, `intent`, `effect`, `effective_authority` (u8),
    `violations` (u32), `self_field_err` (f32), `posture_code` (u8; 255 =
    sem S0), `tick` (u64), `verdict`, `reason`.
    """
    hasher = CanonicalHasher()
    hasher.feed_str(DECISION_RECIPE)
    hasher.feed_str(subject)
    hasher.feed_str(relation)
    hasher.feed_str(intent)
    hasher.feed_str(effect)
    hasher.feed_u8(effective_authority)
    hasher.feed_u32(violations)
    hasher.feed_f32(self_field_err)
    hasher.feed_u8(posture_code)
    hasher.feed_u64(tick)
    hasher.feed_str(verdict)
    hasher.feed_str(reason)
    return hasher.hexdigest()


@dataclass(frozen=True)
class DecisionQuery:
    """Spec de uma pergunta + o veredito devolvido pela borda."""

    subject: str
    relation: str
    intent: str
    effect: str
    violations: int
    self_field_err: float
    block: dict[str, Any]

    @classmethod
    def from_exchange(cls, spec: dict[str, Any], block: dict[str, Any]) -> "DecisionQuery":
        return cls(
            subject=str(spec.get("subject", "")),
            relation=str(spec.get("relation", "")),
            intent=str(block.get("intent", spec.get("intent", "query"))),
            effect=str(block.get("effect", spec.get("effect", "reversible"))),
            violations=int(spec.get("violations", 0) or 0),
            self_field_err=float(spec.get("self_field_err", 0.0) or 0.0),
            block=block,
        )

    def expected_digest(self, *, posture_code: int, tick: int) -> str:
        return decision_digest(
            subject=self.subject,
            relation=self.relation,
            intent=self.intent,
            effect=self.effect,
            effective_authority=int(self.block["effective_authority"]),
            violations=self.violations,
            self_field_err=self.self_field_err,
            posture_code=posture_code,
            tick=tick,
            verdict=str(self.block["verdict"]),
            reason=str(self.block["reason"]),
        )

    def auditable(self, *, posture_code: int, tick: int) -> bool:
        return self.block.get("cert_digest") == self.expected_digest(
            posture_code=posture_code, tick=tick
        )


# ------------------------------------------------------------- cliente HTTP


class AetherError(RuntimeError):
    """Falha de transporte/HTTP na borda (nunca silenciada)."""


class AetherClient:
    """Cliente mínimo de `GET /v1/aether/posture` e `POST /v1/aether/decision`."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8100",
        *,
        token: Optional[str] = None,
        hitl: Optional[str] = None,
        timeout: float = 10.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token or os.environ.get("AETHER_API_TOKEN") or None
        self.hitl = hitl or os.environ.get("AETHER_HITL_TOKEN") or None
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers = {"accept": "application/json", "content-type": "application/json"}
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        if self.hitl:
            headers["x-aether-hitl"] = self.hitl
        return headers

    def _call(self, method: str, path: str, payload: Optional[dict[str, Any]] = None) -> Any:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=data, headers=self._headers(), method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:  # 4xx/5xx com corpo JSON
            detail = exc.read().decode("utf-8", "replace")
            raise AetherError(f"{method} {path}: HTTP {exc.code} {detail}") from exc
        except urllib.error.URLError as exc:
            raise AetherError(f"{method} {path}: {exc.reason}") from exc
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise AetherError(f"{method} {path}: resposta não-JSON ({body[:80]!r})") from exc

    def posture(self) -> dict[str, Any]:
        """`GET /v1/aether/posture` (postura server-authored)."""
        return self._call("GET", "/v1/aether/posture")

    def decision(
        self,
        questions: dict[str, Any],
        *,
        state: str = "",
        reset_degradation: bool = False,
    ) -> dict[str, Any]:
        """`POST /v1/aether/decision` — eixo `Act|Cite|Propose|Abstain`."""
        payload: dict[str, Any] = {"state": state, "questions": questions}
        if reset_degradation:
            payload["reset_degradation"] = True
        return self._call("POST", "/v1/aether/decision", payload)

    def decide_one(self, spec: dict[str, Any], *, question: str = "q1") -> dict[str, Any]:
        """Decide uma pergunta e devolve o bloco `aether` (ou o answer cru)."""
        response = self.decision({question: spec})
        answers = response.get("answers") or []
        if not answers:
            raise AetherError("decision: resposta sem answers")
        return answers[0]


# ------------------------------------------------------------------ self-test

# `S0Snapshot::at(1)` — bytes dourados de `AETHER/tests/s0_snapshot_gate.rs`.
GOLDEN_S0_HEX = (
    "414553300100500001000000000000000000000000000000000000000000000000"
    "607880c8000000000000000000000000000000000000000000000000000000000000000000000000000000b6f11d0a"
)

# Digest congelado pelo port Rust (`src/api/decision_port.rs`, receita
# `aether.decision/2`): subject Brasil/capital, intent action, efeito
# reversível, autoridade efetiva 200, violations 0, self_field_err 0,
# postura Normal (0), tick 42, Act/certified.
GOLDEN_DECISION_DIGEST = (
    "c95ed4c0bb375178be7f25917a2bda04170e55d21bb4ee4bf6118471e01d2085"
)


def _self_test(url: str = "") -> list[tuple[str, bool, str]]:
    """Bateria offline (nenhuma dependência, nenhum servidor)."""
    results: list[tuple[str, bool, str]] = []

    def check(name: str, fn) -> None:
        try:
            detail = fn() or ""
            results.append((name, True, detail))
        except Exception as exc:  # noqa: BLE001 — o relatório precisa do motivo
            results.append((name, False, f"{type(exc).__name__}: {exc}"))

    def crc_vector() -> str:
        got = crc32_ieee(b"123456789")
        assert got == 0xCBF43926, f"crc {got:#010x}"
        return "0xCBF43926"

    def golden_s0() -> str:
        raw = bytes.fromhex(GOLDEN_S0_HEX)
        frame = decode_s0(raw)
        assert frame.tick == 1, frame.tick
        assert frame.auth_tiers == S0_AUTH_TIERS
        assert frame.cert_digest == b"\x00" * 32
        assert encode_s0(frame.tick) == raw, "re-encode divergente"
        assert frame.content_digest == hashlib.sha256(raw[:S0_CRC_SPAN]).hexdigest()
        return f"tick={frame.tick} digest={frame.content_digest[:16]}…"

    def rejects_corruption() -> str:
        raw = bytearray(bytes.fromhex(GOLDEN_S0_HEX))
        raw[8] ^= 0xFF  # mexe no tick sem refazer o CRC
        try:
            decode_s0(bytes(raw))
        except FrameError:
            pass
        else:
            raise AssertionError("CRC corrompido passou")
        bad_tiers = bytearray(bytes.fromhex(GOLDEN_S0_HEX))
        bad_tiers[33] = 0x61
        body = bytes(bad_tiers[:S0_CRC_SPAN])
        bad_tiers[S0_CRC_SPAN:] = struct.pack("<I", crc32_ieee(body))
        try:
            decode_s0(bytes(bad_tiers))
        except FrameError:
            pass
        else:
            raise AssertionError("escada de autoridade adulterada passou")
        return "crc + auth_tiers"

    def state_roundtrip() -> str:
        raw = encode_state(identity_confidence=0.1, period_us=81)
        frame = decode_state(raw)
        assert len(raw) == STATE_BYTES
        assert abs(frame.identity_confidence - 0.1) < 1e-6
        assert frame.period_us == 81
        corrupted = bytearray(raw)
        corrupted[4] ^= 0xFF  # identity adulterada, CRC intacto
        try:
            decode_state(bytes(corrupted))
        except FrameError:
            pass
        else:
            raise AssertionError("CRC do frame de 32 B não pegou a corrupção")
        return "32 B ok (roundtrip + CRC)"

    def posture_precedence() -> str:
        s0 = decode_s0(bytes.fromhex(GOLDEN_S0_HEX))
        assert derive_posture(None, None) == POSTURE_DEGRADED_LOCKED
        assert derive_posture(s0, None) == POSTURE_NORMAL
        assert derive_posture(s0, GovernorState(identity_confidence=0.1)) == POSTURE_IDENTITY_ALERT
        hot = decode_s0(encode_s0(1, free_energy=0.9))
        assert derive_posture(hot, None) == POSTURE_HIGH_THERMAL_LOAD
        deep = decode_s0(encode_s0(1, flow_regime=REGIME_DEEP_FOCUS))
        assert derive_posture(deep, None) == POSTURE_DEEP_FOCUS
        locked = decode_s0(encode_s0(1, flags=S0_FLAG_DEGRADED_LOCKED))
        assert derive_posture(locked, None) == POSTURE_DEGRADED_LOCKED
        contradicted = decode_s0(encode_s0(1, contradictions=3))
        assert derive_posture(contradicted, None) == POSTURE_DEGRADED_LOCKED
        return "5 posturas + fail-closed"

    def divergence_without_lww() -> str:
        a = decode_s0(encode_s0(10))
        assert reconcile(None, a) is None
        assert reconcile(a, decode_s0(encode_s0(11))) is None
        assert reconcile(a, decode_s0(encode_s0(9))) == "older_tick"
        b = decode_s0(encode_s0(10, free_energy=0.5))
        assert reconcile(a, b) == "same_tick_different_digest"
        assert reconcile(a, decode_s0(encode_s0(10))) is None
        return "older_tick + same_tick_different_digest"

    def decision_digest_golden() -> str:
        got = decision_digest(
            subject="Brasil",
            relation="capital",
            intent="action",
            effect="reversible",
            effective_authority=200,
            violations=0,
            self_field_err=0.0,
            posture_code=POSTURE_NORMAL,
            tick=42,
            verdict="Act",
            reason="certified",
        )
        assert got == GOLDEN_DECISION_DIGEST, got
        enc = CanonicalHasher().feed_str("")
        assert enc.hexdigest() == hashlib.sha256(struct.pack("<Q", 0)).hexdigest()
        return got[:16] + "…"

    def decision_audit() -> str:
        block = {
            "verdict": "Act",
            "reason": "certified",
            "intent": "action",
            "effect": "reversible",
            "effective_authority": 200,
            "cert_digest": GOLDEN_DECISION_DIGEST,
        }
        spec = {"subject": "Brasil", "relation": "capital"}
        query = DecisionQuery.from_exchange(spec, block)
        assert query.auditable(posture_code=POSTURE_NORMAL, tick=42)
        forged = dict(block, effective_authority=255)
        assert not DecisionQuery.from_exchange(spec, forged).auditable(
            posture_code=POSTURE_NORMAL, tick=42
        )
        return "digest confere e detecta forja"

    def read_absent_is_fail_closed() -> str:
        with tempfile.TemporaryDirectory() as tmp:
            view = read_frames(
                os.path.join(tmp, "nada.bin"), os.path.join(tmp, "nada_state.bin")
            )
            assert not view.signed
            assert view.posture == POSTURE_DEGRADED_LOCKED
            assert len(view.errors) == 2
        return "sem S0 -> DegradedLocked"

    def remote_parity() -> str:
        """Compara a postura local com a do servidor (só com `--url`)."""
        if not url:
            return "pulado (sem --url)"
        client = AetherClient(url)
        posture = client.posture()
        local = read_frames()
        assert posture.get("posture") == posture_name(local.posture), (
            f"local {posture_name(local.posture)} != HTTP {posture.get('posture')}"
        )
        return f"HTTP {posture.get('posture')}"

    check("crc-32 vetor IEEE", crc_vector)
    check("S0 dourado 80 B (decode+re-encode)", golden_s0)
    check("S0 rejeita corrupcao", rejects_corruption)
    check("frame de 32 B", state_roundtrip)
    check("postura combinada", posture_precedence)
    check("divergencia sem LWW", divergence_without_lww)
    check("digest de decisao (Rust <-> Python)", decision_digest_golden)
    check("auditoria da decisao", decision_audit)
    check("sem contrato = fail-closed", read_absent_is_fail_closed)
    check("paridade local <-> HTTP", remote_parity)
    return results


# ----------------------------------------------------------------------- CLI


def _print_json(value: Any) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))


def _bridge_from_args(args: argparse.Namespace):
    """Constrói a ponte viva (gate NX.1 + leitor S0) a partir do CLI."""
    from jarbas_system0.nix_ring_gate import NixRingGate
    from jarbas_system0.runtime_bridge import JarbasRuntimeBridge
    from jarbas_system0.system0 import System0Reader

    # `--managed` é opcional: sem ele o gate estourava TypeError cru. Ordem:
    # opção → NOSD_AI_MANAGED_PATH (a mesma env do helper) → caminho do host.
    managed = (
        args.managed
        or os.environ.get("NOSD_AI_MANAGED_PATH")
        or "/etc/nixos/ai-managed.nix"
    )
    gate = NixRingGate(
        data_dir=args.data_dir,
        managed_path=managed,
        aether_url=args.url,
    )
    reader = System0Reader(s0_path=args.s0, state_path=args.state)
    return JarbasRuntimeBridge(
        gate=gate,
        reader=reader,
        mode=args.mode,
        cards_path=args.cards,
    )


def _run_bridge_command(args: argparse.Namespace) -> int:
    """Subcomandos vivos: watch/status, nix-propose, nix-approve, nix-reject."""
    from jarbas_system0.runtime_bridge import BridgeError

    try:
        bridge = _bridge_from_args(args)
    except (OSError, ValueError, TypeError) as exc:
        # Configuração/ambiente inválido é operação, não traceback (A2.6c).
        print(f"erro: ponte não configurada: {exc}", file=sys.stderr)
        return 2
    command = args.cmd

    if command in ("status", "watch"):
        rounds = 1 if command == "status" else int(args.count)
        interval = 0.0 if command == "status" else max(0.0, float(args.interval))
        remaining = rounds
        try:
            while True:
                try:
                    _print_json(bridge.status())
                except (BridgeError, OSError) as exc:
                    print(f"erro: status indisponível: {exc}", file=sys.stderr)
                    return 2
                remaining -= 1
                if remaining == 0:
                    return 0
                time.sleep(interval)
        except KeyboardInterrupt:
            return 0

    if command == "hud":
        # Snapshot de leitura pura para o painel: nenhum arquivo é escrito.
        from jarbas_system0.hud_feed import build_hud_snapshot

        try:
            _print_json(build_hud_snapshot(bridge))
        except (BridgeError, OSError) as exc:
            print(f"erro: snapshot do HUD indisponível: {exc}", file=sys.stderr)
            return 2
        return 0

    if command == "nix-propose":
        try:
            nix_text = Path(args.file).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"erro: não li {args.file}: {exc}", file=sys.stderr)
            return 2
        try:
            result = bridge.propose_nix_patch(
                nix_text, args.reason or "", arm_ring=args.arm_ring
            )
        except (BridgeError, OSError) as exc:
            print(f"erro: proposta falhou: {exc}", file=sys.stderr)
            return 2
        _print_json(result)
        return 0 if result.get("ok") else 2

    if command == "nix-approve":
        token = args.hitl_token or os.environ.get("AETHER_HITL_TOKEN") or ""
        try:
            result = bridge.approve_hitl_card(args.card, token)
        except BridgeError as exc:
            print(f"erro: {exc}", file=sys.stderr)
            return 2
        _print_json(result)
        return 0 if result.get("ok") else 2

    if command == "nix-reject":
        try:
            result = bridge.reject_hitl_card(args.card, rollback=not args.no_rollback)
        except BridgeError as exc:
            print(f"erro: {exc}", file=sys.stderr)
            return 2
        _print_json(result)
        return 0 if result.get("ok") else 2

    print(f"erro: subcomando desconhecido {command!r}", file=sys.stderr)
    return 2


def _bridge_parent_parser() -> argparse.ArgumentParser:
    """Opções compartilhadas pelos subcomandos vivos (aceitas depois do verbo)."""
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--data-dir", default=None, help="diretório do nosd (request files)")
    parent.add_argument("--managed", default=None, help="caminho do ai-managed.nix")
    parent.add_argument("--cards", default=None, help="arquivo dos cards HITL")
    parent.add_argument("--url", default=None, help="base da borda AETHER")
    parent.add_argument("--s0", default=None, help="caminho do S0 (default: shared_dir)")
    parent.add_argument("--state", default=None, help="caminho do frame de 32 B")
    parent.add_argument(
        "--mode",
        default=None,
        choices=("off", "shadow", "enforce"),
        help="modo do System0Gate (default: OPENJARVIS_SYSTEM0_MODE ou shadow)",
    )
    return parent


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ponte externa JARBAS ⇄ AETHER (contratos binários, borda HTTP e NX.1)."
    )
    parser.add_argument("--self-test", action="store_true", help="bateria offline")
    parser.add_argument("--posture", action="store_true", help="postura local (frames)")
    parser.add_argument("--remote-posture", action="store_true", help="GET /v1/aether/posture")
    parser.add_argument("--decide", metavar="JSON", help="POST /v1/aether/decision")
    parser.add_argument("--url", default="http://127.0.0.1:8100", help="base da borda")
    parser.add_argument("--token", default=None, help="token Bearer (ou AETHER_API_TOKEN)")
    parser.add_argument("--hitl", default=None, help="segredo HITL (ou AETHER_HITL_TOKEN)")
    parser.add_argument("--s0", default=None, help="caminho do S0 (default: shared_dir)")
    parser.add_argument("--state", default=None, help="caminho do frame de 32 B")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="falha se algum frame estiver ausente ou inválido",
    )

    commands = parser.add_subparsers(
        dest="cmd", metavar="{status,watch,hud,nix-propose,nix-approve,nix-reject}"
    )
    shared = _bridge_parent_parser()

    status = commands.add_parser(
        "status", help="postura viva, fila diferida e cards HITL", parents=[shared]
    )

    commands.add_parser(
        "hud",
        help="snapshot somente-leitura do painel (postura + mutação + cards)",
        parents=[shared],
    )

    watch = commands.add_parser("watch", help="como status, em loop", parents=[shared])
    watch.add_argument("--interval", type=float, default=2.0, help="segundos entre leituras")
    watch.add_argument("--count", type=int, default=-1, help="leituras (-1 = infinito)")

    propose = commands.add_parser(
        "nix-propose", help="Fase 1: staging + card HITL", parents=[shared]
    )
    propose.add_argument("--file", required=True, help="arquivo .nix proposto")
    propose.add_argument("--reason", default="", help="motivo para o humano")
    propose.add_argument(
        "--arm-ring",
        action="store_true",
        help="grava nix-apply.request (exige anel armado no host)",
    )

    approve = commands.add_parser(
        "nix-approve", help="Fase 2: veredito AETHER + confirm", parents=[shared]
    )
    approve.add_argument("--card", required=True, help="id do card pendente")
    approve.add_argument(
        "--hitl",
        "--hitl-token",
        dest="hitl_token",
        default=None,
        help="segredo HITL (ou AETHER_HITL_TOKEN)",
    )

    reject = commands.add_parser(
        "nix-reject", help="descarta o card e pede rollback", parents=[shared]
    )
    reject.add_argument("--card", required=True, help="id do card pendente")
    reject.add_argument(
        "--no-rollback", action="store_true", help="não grava nix-rollback.request"
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    # Windows: o console pode estar em cp1252 e a saída do self-test usa
    # ASCII; ainda assim, força UTF-8 para não quebrar em dados do servidor.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(argv)

    # Subcomandos vivos são aditivos: sem eles, o comportamento legado
    # (--self-test/--posture/--decide) continua idêntico.
    args.url = getattr(args, "url", None) or parser.get_default("url")
    if getattr(args, "cmd", None):
        return _run_bridge_command(args)

    remote = args.url if args.url != parser.get_default("url") else ""

    if args.self_test:
        results = _self_test(remote)
        failures = [r for r in results if not r[1]]
        for name, ok, detail in results:
            print(f"[{'ok' if ok else 'FALHA'}] {name}: {detail}")
        print(f"\nself-test: {len(results) - len(failures)}/{len(results)} ok")
        return 0 if not failures else 1

    if args.posture or args.remote_posture or args.decide:
        local = read_frames(args.s0, args.state)
        if args.strict and not local.signed:
            print(f"erro: sem contrato S0 válido ({'; '.join(local.errors)})", file=sys.stderr)
            return 2

    if args.posture:
        _print_json(local.as_dict())
        return 0

    client = AetherClient(args.url, token=args.token, hitl=args.hitl)

    if args.remote_posture:
        try:
            _print_json(client.posture())
        except AetherError as exc:
            print(f"erro: {exc}", file=sys.stderr)
            return 2
        return 0

    if args.decide:
        try:
            questions = json.loads(args.decide)
        except json.JSONDecodeError as exc:
            print(f"erro: --decide não é JSON: {exc}", file=sys.stderr)
            return 2
        if not isinstance(questions, dict) or not questions:
            print("erro: --decide deve ser um objeto {pergunta: spec}", file=sys.stderr)
            return 2
        state_digest = local.s0.content_digest if local.s0 else ""
        try:
            response = client.decision(questions, state=state_digest)
        except AetherError as exc:
            # Transporte fora do ar é operação, não "bug": mensagem curta e
            # exit code, nunca traceback cru (A2.6c).
            print(f"erro: {exc}", file=sys.stderr)
            return 2
        _print_json(response)
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
