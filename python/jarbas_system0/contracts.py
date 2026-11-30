"""Contrato binário do System-0 — fonte única de layout, versão e CRC.

O ``aether-governor`` publica dois frames de tamanho fixo (``rename`` atômico,
nunca há escrita parcial para o leitor). Este módulo é a **única** definição do
layout; o pacote (:mod:`jarbas_system0.system0`) e a ponte externa
(``scripts/jarbas_socket_bridge.py``) decodificam pelos mesmos descritores e
validam a mesma versão — antes havia dois codecs com rigor diferente.

* ``aether_s0.bin`` — ``S0Snapshot v1`` (80 B): magic ``AES0``, versão, tamanho
  declarado, tick, parâmetros do motor, escada de autoridade, ``cert_digest`` e
  CRC-32 IEEE de ``[0..76]``.
* ``aether_state.bin`` — frame operacional (32 B): coerência, identidade,
  energia livre, regime, papel, peers e tempos; CRC-32 de ``[0..28]``.

Regras:
- versão desconhecida é **rejeitada** (nada de aceitar frame futuro por
  coincidência de layout);
- a escada ``auth_tiers`` é conferida (frame with outra escada é outro contrato);
- CRC é o ``zlib.crc32`` nativo (o CRC em Python puro era ~994× mais lento).
"""

from __future__ import annotations

import math
import struct
import zlib

# ---------------------------------------------------------------- S0 (80 B)

S0_BYTES = 80
S0_MAGIC = b"AES0"
S0_VERSION = 1
#: Versões que este leitor aceita. Frame de versão futura é rejeitado.
S0_SUPPORTED_VERSIONS = (S0_VERSION,)
S0_CRC_SPAN = 76
S0_CERT_DIGEST_OFFSET = 40
S0_NICHE_ROLE_OFFSET = 37
S0_FLAGS_OFFSET = 38
#: Escada de autoridade publicada no frame (255 não viaja: sanção humana).
S0_AUTH_TIERS = bytes((96, 120, 128, 200))
S0_STRUCT = struct.Struct("<4sHHQfffIB4sBH32s4sI")

# ---------------------------------------------------------------- estado (32 B)

STATE_BYTES = 32
STATE_CRC_SPAN = 28
STATE_STRUCT = struct.Struct("<fffBBHII4xI")


class FrameError(ValueError):
    """Frame inválido. ``reason`` é estável para log/telemetria."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


def crc32(data: bytes) -> int:
    """CRC-32 IEEE (polinômio refletido ``0xEDB88320``), igual ao do motor."""
    return zlib.crc32(data) & 0xFFFFFFFF


def _finite(value: float) -> bool:
    return math.isfinite(value)


def unpack_s0(raw: bytes) -> dict[str, object]:
    """Valida e decodifica os 80 bytes do ``S0Snapshot v1``."""
    if len(raw) != S0_BYTES:
        raise FrameError("bad_size", f"{len(raw)} bytes, esperado {S0_BYTES}")
    (
        magic,
        version,
        declared,
        tick,
        r_order,
        free_energy,
        self_field_err,
        contradictions,
        flow_regime,
        auth_tiers,
        niche_role,
        flags,
        cert_digest,
        _reserved,
        crc,
    ) = S0_STRUCT.unpack(raw)
    if magic != S0_MAGIC:
        raise FrameError("bad_header", f"magic {magic!r}")
    if version not in S0_SUPPORTED_VERSIONS:
        raise FrameError("bad_version", f"versão {version} não suportada")
    if declared != S0_BYTES:
        raise FrameError("bad_header", f"tamanho declarado {declared}")
    if auth_tiers != S0_AUTH_TIERS:
        raise FrameError("bad_auth_tiers", f"escada {auth_tiers.hex()}")
    if crc32(raw[:S0_CRC_SPAN]) != crc:
        raise FrameError("bad_crc", "CRC-32 do S0 não confere")
    return {
        "tick": tick,
        "r_order": r_order,
        "free_energy": free_energy,
        "self_field_err": self_field_err,
        "contradictions": contradictions,
        "flow_regime": flow_regime,
        "niche_role": niche_role,
        "flags": flags,
        "cert_digest": cert_digest,
        "auth_tiers": auth_tiers,
        "version": version,
    }


def pack_s0(
    *,
    tick: int,
    r_order: float,
    free_energy: float,
    self_field_err: float,
    contradictions: int,
    flow_regime: int,
    niche_role: int = 0,
    flags: int = 0,
    cert_digest: bytes = b"\x00" * 32,
) -> bytes:
    """Serializa no layout do contrato (fixtures e testes)."""
    if len(cert_digest) != 32:
        raise FrameError("bad_size", "cert_digest deve ter 32 bytes")
    body = bytearray(S0_CRC_SPAN)
    body[0:4] = S0_MAGIC
    struct.pack_into("<HH", body, 4, S0_VERSION, S0_BYTES)
    struct.pack_into("<Q", body, 8, int(tick))
    struct.pack_into("<fff", body, 16, r_order, free_energy, self_field_err)
    struct.pack_into("<I", body, 28, int(contradictions) & 0xFFFF_FFFF)
    body[32] = int(flow_regime) & 0xFF
    body[33:37] = S0_AUTH_TIERS
    body[S0_NICHE_ROLE_OFFSET] = int(niche_role) & 0xFF
    struct.pack_into("<H", body, S0_FLAGS_OFFSET, int(flags) & 0xFFFF)
    body[S0_CERT_DIGEST_OFFSET : S0_CERT_DIGEST_OFFSET + 32] = cert_digest
    return bytes(body) + struct.pack("<I", crc32(bytes(body)))


def unpack_state(raw: bytes) -> dict[str, object]:
    """Valida e decodifica os 32 bytes do frame operacional."""
    if len(raw) != STATE_BYTES:
        raise FrameError("bad_size", f"{len(raw)} bytes, esperado {STATE_BYTES}")
    (
        coherence_r,
        identity_confidence,
        free_energy,
        flow_regime,
        niche_role,
        lan_peers,
        cycle_us,
        period_us,
        crc,
    ) = STATE_STRUCT.unpack(raw)
    if crc32(raw[:STATE_CRC_SPAN]) != crc:
        raise FrameError("bad_crc", "CRC-32 do state não confere")
    if not (
        _finite(coherence_r)
        and _finite(identity_confidence)
        and _finite(free_energy)
    ):
        raise FrameError("bad_value", "campo float não finito")
    return {
        "coherence_r": coherence_r,
        "identity_confidence": identity_confidence,
        "free_energy": free_energy,
        "flow_regime": flow_regime,
        "niche_role": niche_role,
        "lan_peers": lan_peers,
        "cycle_us": cycle_us,
        "period_us": period_us,
    }


def pack_state(
    *,
    coherence_r: float,
    identity_confidence: float,
    free_energy: float,
    flow_regime: int,
    niche_role: int,
    lan_peers: int,
    cycle_us: int,
    period_us: int,
) -> bytes:
    body = bytearray(STATE_CRC_SPAN)
    struct.pack_into(
        "<fff", body, 0, coherence_r, identity_confidence, free_energy
    )
    body[12] = int(flow_regime) & 0xFF
    body[13] = int(niche_role) & 0xFF
    struct.pack_into("<H", body, 14, int(lan_peers) & 0xFFFF)
    struct.pack_into("<II", body, 16, int(cycle_us) & 0xFFFFFFFF, int(period_us) & 0xFFFFFFFF)
    return bytes(body) + struct.pack("<I", crc32(bytes(body)))


__all__ = [
    "FrameError",
    "S0_AUTH_TIERS",
    "S0_BYTES",
    "S0_CERT_DIGEST_OFFSET",
    "S0_CRC_SPAN",
    "S0_FLAGS_OFFSET",
    "S0_MAGIC",
    "S0_NICHE_ROLE_OFFSET",
    "S0_STRUCT",
    "S0_SUPPORTED_VERSIONS",
    "S0_VERSION",
    "STATE_BYTES",
    "STATE_CRC_SPAN",
    "STATE_STRUCT",
    "crc32",
    "pack_s0",
    "pack_state",
    "unpack_s0",
    "unpack_state",
]
