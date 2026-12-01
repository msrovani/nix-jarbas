"""Gate do leitor System-0 (frames binários do ``aether-governor``).

Os testes usam só ``tmp_path`` caseiro e ``assert`` puro (sem fixtures do
pytest) para poderem rodar tanto em ``pytest`` quanto direto por import.
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import os
import struct
import tempfile
import unittest
from pathlib import Path

from jarbas_system0.system0 import (
    FLAG_DEGRADED_LOCKED,
    GovernorState,
    S0Snapshot,
    System0Reader,
    System0View,
    crc32_ieee,
    default_s0_path,
    default_state_path,
    read_system0,
    shared_dir,
)


#: Bytes dourados de ``S0Snapshot::at(1)`` no AETHER (``s0_snapshot_gate.rs``).
GOLDEN_S0_HEX = (
    "41455330010050000100000000000000000000000000000000000000"
    "0000000000607880c800000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000b6f11d0a"
)


def _q(value: float) -> float:
    """Quantiza em f32: o frame não representa decimal exato em f64."""
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _s0(**over: object) -> S0Snapshot:
    base = S0Snapshot(
        tick=7,
        r_order=_q(0.9),
        free_energy=_q(0.01),
        self_field_err=_q(0.02),
        contradictions=0,
        flow_regime=0,
        niche_role=1,
        flags=0,
        cert_digest=bytes(range(32)),
    )
    return S0Snapshot(**{**base.__dict__, **over})  # type: ignore[arg-type]


def _state(**over: object) -> GovernorState:
    base = GovernorState(
        coherence_r=_q(0.9),
        identity_confidence=_q(0.99),
        free_energy=_q(0.01),
        flow_regime=0,
        niche_role=1,
        lan_peers=2,
        cycle_us=900,
        period_us=16_600,
    )
    return GovernorState(**{**base.__dict__, **over})  # type: ignore[arg-type]


def _dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="oj-system0-"))


def _f32(value: float, expected: float) -> bool:
    """O frame é f32: comparar com tolerância, nunca por igualdade exata."""
    return abs(value - expected) < 1e-6


def _write(
    dir_: Path, s0: S0Snapshot | None, state: GovernorState | None
) -> tuple[Path, Path]:
    s0_path = dir_ / "aether_s0.bin"
    state_path = dir_ / "aether_state.bin"
    if s0 is not None:
        s0_path.write_bytes(s0.encode())
    if state is not None:
        state_path.write_bytes(state.encode())
    return s0_path, state_path


def test_crc_canonico_e_layout_do_s0() -> None:
    # Vetor canônico do motor (mesmo do `state_bridge`).
    assert crc32_ieee(b"123456789") == 0xCBF4_3926

    snap = _s0()
    raw = snap.encode()
    assert len(raw) == 80
    assert raw[:4] == b"AES0"
    assert struct.unpack_from("<HH", raw, 4) == (1, 80)
    assert struct.unpack_from("<I", raw, 76)[0] == crc32_ieee(raw[:76])
    assert struct.unpack_from("<Q", raw, 8)[0] == 7
    assert raw[32] == 0
    assert raw[33:37] == bytes((96, 120, 128, 200))
    assert raw[37] == 1
    assert raw[40:72] == bytes(range(32))
    voltou = S0Snapshot.decode(raw)
    assert voltou == snap, "roundtrip S0 bit a bit"


def test_bytes_dourados_do_contrato_aether() -> None:
    """Mesmo frame congelado que o teste Rust: layout não pode divergir."""
    raw = bytes.fromhex(GOLDEN_S0_HEX)
    assert len(raw) == 80
    snap = S0Snapshot.decode(raw)
    assert snap == S0Snapshot(
        tick=1,
        r_order=0.0,
        free_energy=0.0,
        self_field_err=0.0,
        contradictions=0,
        flow_regime=0,
    )
    assert snap.encode() == raw, "re-encode byte a byte do frame dourado"


def test_layout_do_frame_de_32() -> None:
    state = _state()
    raw = state.encode()
    assert len(raw) == 32
    assert struct.unpack_from("<I", raw, 28)[0] == crc32_ieee(raw[:28])
    coerencia, identidade = struct.unpack_from("<ff", raw, 0)
    assert _f32(coerencia, 0.9) and _f32(identidade, 0.99)
    assert GovernorState.decode(raw) == state, "roundtrip do frame de 32 B"


def test_precedencia_das_cinco_posturas() -> None:
    normal = System0View(s0=_s0(), state=_state())
    assert normal.posture == "Normal"
    assert normal.posture_code == 0
    assert normal.allows_effects is True

    foco = System0View(s0=_s0(flow_regime=1), state=_state())
    assert foco.posture == "DeepFocus"
    assert foco.suppress_notifications is True

    termico = System0View(s0=_s0(free_energy=0.30), state=_state())
    assert termico.posture == "HighThermalLoad"

    critico = System0View(s0=_s0(flow_regime=3), state=_state())
    assert critico.posture == "HighThermalLoad"

    alerta = System0View(s0=_s0(), state=_state(identity_confidence=0.20))
    assert alerta.posture == "IdentityAlert"
    assert alerta.identity_alert is True
    assert alerta.allows_effects is False

    degradado = System0View(s0=_s0(contradictions=3), state=_state())
    assert degradado.posture == "DegradedLocked"
    assert degradado.degraded_locked is True
    assert degradado.allows_effects is False

    travado = System0View(
        s0=_s0(flags=FLAG_DEGRADED_LOCKED), state=_state(identity_confidence=0.1)
    )
    assert travado.posture == "DegradedLocked", "degradado vence alerta de identidade"


def test_identidade_so_vem_do_frame_de_32() -> None:
    so_s0 = System0View(s0=_s0())
    assert so_s0.identity_confidence is None
    assert so_s0.posture == "Normal"
    assert so_s0.tick == 7
    assert so_s0.cert_digest == bytes(range(32)).hex()
    assert so_s0.free_energy is not None
    assert _f32(so_s0.free_energy, 0.01)


def test_sem_governador_nao_assina_postura() -> None:
    dir_ = _dir()
    s0_path, state_path = _write(dir_, None, _state())
    view = read_system0(s0_path, state_path)
    assert view.posture is None
    assert view.posture_code is None
    assert view.admission == "quarantine", "fail-closed sem S0"
    assert view.allows_effects is False
    assert view.suppress_notifications is False
    assert view.identity_confidence is not None
    assert _f32(view.identity_confidence, 0.99)
    assert view.error == "missing"
    assert view.source == "none"


def test_crc_corrompido_fail_closed() -> None:
    dir_ = _dir()
    s0_path, state_path = _write(dir_, _s0(), _state())
    raw = bytearray(s0_path.read_bytes())
    raw[20] ^= 0xFF
    s0_path.write_bytes(bytes(raw))
    view = read_system0(s0_path, state_path)
    assert view.s0 is None
    assert view.posture is None
    assert view.admission == "quarantine"
    assert view.allows_effects is False
    assert view.error == "bad_crc"

    state_raw = bytearray(state_path.read_bytes())
    state_raw[4] ^= 0xFF
    state_path.write_bytes(bytes(state_raw))
    assert read_system0(s0_path, state_path).state_error == "bad_crc"


def test_sem_lww_tick_retrocedido_nao_sobrescreve() -> None:
    dir_ = _dir()
    s0_path, state_path = _write(dir_, _s0(tick=10), _state())
    reader = System0Reader(s0_path, state_path)
    assert reader.read().tick == 10

    s0_path.write_bytes(_s0(tick=9).encode())
    retro = reader.read()
    assert retro.tick == 10, "tick 9 não volta no tempo"
    assert retro.divergence == "older_tick"
    assert retro.admission == "quarantine", "epoch antigo não pode liberar efeito"
    assert retro.allows_effects is False

    # Mesmo tick, conteúdo diferente: contradição tipada (sem LWW).
    s0_path.write_bytes(_s0(tick=10, contradictions=1).encode())
    contra = reader.read()
    assert contra.tick == 10
    assert contra.divergence == "same_tick_different_digest"
    assert contra.admission == "require_hitl"
    assert contra.allows_effects is False, "contradição exige humano, não efeito"


def test_admissao_degrada_por_sinal() -> None:
    assert System0View(s0=_s0(self_field_err=0.30)).admission == "throttle"
    assert System0View(s0=_s0(contradictions=1)).admission == "throttle"
    assert System0View(s0=_s0(contradictions=2)).admission == "quarantine"
    assert System0View(s0=_s0(self_field_err=0.60)).admission == "quarantine"
    assert System0View(s0=_s0(flow_regime=3)).admission == "quarantine"
    nan = System0View(s0=_s0(free_energy=float("nan")))
    assert nan.admission == "quarantine", "não-finito é o pior caso"


def test_older_tick_reancora_apos_evidencia() -> None:
    """Restart do governor: quarentena e depois re-ancoragem (nunca allow cego)."""
    dir_ = _dir()
    s0_path, state_path = _write(dir_, _s0(tick=10), _state())
    reader = System0Reader(s0_path, state_path)
    assert reader.read().admission == "allow"

    # tick 78 -> restart -> tick 1, com certificado novo (roda a cada frame).
    s0_path.write_bytes(_s0(tick=1, cert_digest=bytes(range(1, 33))).encode())
    first = reader.read()
    assert first.tick == 10, "frame antigo não é descartado no primeiro sinal"
    assert first.divergence == "older_tick"
    assert first.admission == "quarantine"
    assert first.allows_effects is False

    second = reader.read()
    assert second.admission == "quarantine"

    third = reader.read()
    assert third.epoch_reset is True, "re-ancoragem após evidência persistente"
    assert third.tick == 1
    assert third.admission == "allow"


def test_versao_desconhecida_e_rejeitada() -> None:
    dir_ = _dir()
    raw = bytearray(_s0().encode())
    struct.pack_into("<H", raw, 4, 2)  # versão 2 com o mesmo layout
    struct.pack_into("<I", raw, 76, crc32_ieee(bytes(raw[:76])))
    s0_path, state_path = _write(dir_, None, _state())
    s0_path.write_bytes(bytes(raw))
    view = read_system0(s0_path, state_path)
    assert view.error == "bad_version"
    assert view.s0 is None
    assert view.allows_effects is False


def test_caminhos_respeitam_ambiente() -> None:
    dir_ = _dir()
    keys = ("AETHER_S0_DIR", "AETHER_S0_PATH", "AETHER_STATE_PATH")
    saved = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["AETHER_S0_DIR"] = str(dir_)
        os.environ.pop("AETHER_S0_PATH", None)
        os.environ.pop("AETHER_STATE_PATH", None)
        assert shared_dir() == dir_
        assert default_s0_path() == dir_ / "aether_s0.bin"
        assert default_state_path() == dir_ / "aether_state.bin"

        os.environ["AETHER_S0_PATH"] = str(dir_ / "custom.bin")
        assert default_s0_path() == dir_ / "custom.bin"
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_diretorio_do_s0_resolve_para_o_frame() -> None:
    dir_ = _dir()
    s0_path, _state_path = _write(dir_, _s0(), _state())
    # `--s0 <dir>` (a forma documentada) antes abria o diretório como arquivo
    # e o leitor devolvia error='io' — o gate então recusava por falta de
    # certificado, como se o AETHER estivesse mudo.
    view = read_system0(dir_, dir_)
    assert view.error is None
    assert view.admission == "allow"
    assert view.source == str(s0_path)


def test_read_system0_avulso_aceita_fixture() -> None:
    dir_ = _dir()
    s0_path, state_path = _write(dir_, _s0(), _state())
    view = read_system0(s0_path, state_path)
    assert view.admission == "allow"
    assert view.source == str(s0_path)
    resumo = view.as_dict()
    assert resumo["posture"] == "Normal"
    assert resumo["tick"] == 7
    assert _f32(float(resumo["identity_confidence"]), 0.99)  # type: ignore[arg-type]


class FrameV2AuditTests(unittest.TestCase):
    """Auditoria 2026-11-30 — frame ``AEAF`` de 112 B (item 2 do plano)."""

    @staticmethod
    def _raw_v2(tick: int = 7) -> bytes:
        from jarbas_system0.contracts import (
            FRAME_V2_BYTES,
            S0_BYTES,
            S0_CRC_SPAN,
            crc32,
            pack_s0,
            pack_state,
        )

        s0 = pack_s0(
            tick=tick,
            r_order=0.87,
            free_energy=0.041,
            self_field_err=0.02,
            contradictions=0,
            flow_regime=1,
            niche_role=1,
            flags=0,
            cert_digest=b"\x11" * 32,
        )
        state = pack_state(
            coherence_r=0.87,
            identity_confidence=0.99,
            free_energy=0.041,
            flow_regime=1,
            niche_role=1,
            lan_peers=3,
            cycle_us=412,
            period_us=10_004,
        )
        raw = bytearray(b"AEAF" + s0[4:] + state)
        assert len(raw) == FRAME_V2_BYTES
        raw[S0_CRC_SPAN:S0_BYTES] = struct.pack("<I", crc32(bytes(raw[:S0_CRC_SPAN])))
        raw[S0_BYTES + 24 : S0_BYTES + 28] = struct.pack("<I", tick & 0xFFFFFFFF)
        raw[S0_BYTES + 28 :] = struct.pack("<I", crc32(bytes(raw[S0_BYTES : S0_BYTES + 28])))
        return bytes(raw)

    def test_roundtrip_e_recusa_tick_divergente(self) -> None:
        from jarbas_system0.contracts import FRAME_V2_TICK_OFFSET, unpack_frame_v2

        raw = self._raw_v2()
        s0, state = unpack_frame_v2(raw)
        self.assertEqual(s0["tick"], 7)
        self.assertEqual(state["cycle_us"], 412)
        bad = bytearray(raw)
        bad[FRAME_V2_TICK_OFFSET] ^= 1
        with self.assertRaises(ValueError):
            unpack_frame_v2(bytes(bad))

    def test_leitor_prefere_frame_v2_e_detecta_stale(self) -> None:
        from jarbas_system0.contracts import FRAME_V2_TICK_OFFSET

        with tempfile.TemporaryDirectory() as tmp:
            frame = Path(tmp) / "aether_frame.bin"
            frame.write_bytes(self._raw_v2())
            reader = System0Reader(frame_path=frame, max_age_s=0)
            view = reader.read()
            self.assertEqual(view.tick, 7)
            self.assertEqual(view.admission, "allow")
            self.assertEqual(view.source, str(frame))

            bad = bytearray(self._raw_v2())
            bad[FRAME_V2_TICK_OFFSET] ^= 1
            frame.write_bytes(bytes(bad))
            reader = System0Reader(frame_path=frame, max_age_s=0)
            self.assertEqual(reader.read().admission, "quarantine")

            # produtor congelado: mtime antigo => stale, nunca "saudável"
            frame.write_bytes(self._raw_v2())
            os.utime(frame, (1, 1))
            reader = System0Reader(frame_path=frame, max_age_s=2.0)
            stale = reader.read()
            self.assertEqual(stale.error, "stale")
            self.assertEqual(stale.admission, "quarantine")
