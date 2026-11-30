"""Testes da ponte viva: postura, fila diferida e cards HITL do NX.1.

Nada aqui depende de rede: o veredito AETHER entra por ``opener`` injetado,
igual aos testes do gate. O ciclo real (aether-governor + aether-api) é
exercitado à parte, no smoke test.

    python -m unittest discover -s python/jarbas_system0/tests -v
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from jarbas_system0.nix_ring_gate import CONFIRM_TTL_S, NixRingGate, sha256_hex
from jarbas_system0.runtime_bridge import (
    CARD_CONFIRMED,
    CARD_EXPIRED,
    CARD_PENDING,
    CARD_REJECTED,
    JarbasRuntimeBridge,
)
from jarbas_system0.system0 import GovernorState, S0Snapshot, System0Reader
from jarbas_system0.system0_gates import MODE_ENFORCE


class _Resp:
    def __init__(self, status: int, body: dict | None):
        self.status = status
        self._body = json.dumps(body or {}).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


S0_CERT = bytes(range(1, 33))
S0_CERT_HEX = S0_CERT.hex()


def _opener(status: int, body: dict | None):
    def _open(req, timeout=0):
        _open.last_headers = {k.lower(): v for k, v in req.header_items()}
        _open.last_body = json.loads(req.data.decode("utf-8"))
        # Como o AETHER real: ecoa o cert_digest recebido e, havendo S0, a
        # postura medida.
        presented = dict(body or {})
        if _open.last_body.get("cert_digest"):
            presented.setdefault("cert_digest", _open.last_body["cert_digest"])
            presented.setdefault("posture", "Normal")
        if 400 <= status:
            raise urllib.error.HTTPError(
                req.full_url,
                status,
                "err",
                hdrs=None,
                fp=io.BytesIO(json.dumps(body or {}).encode("utf-8")),
            )
        return _Resp(status, presented)

    _open.last_headers = {}
    _open.last_body = {}
    return _open


class _Clock:
    def __init__(self, now: float = 1_700_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RuntimeBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="jarbas_bridge_")
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / "nosd"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.managed = self.tmp / "etc" / "ai-managed.nix"
        self.managed.parent.mkdir(parents=True, exist_ok=True)
        self.s0_path = self.tmp / "aether_s0.bin"
        self.state_path = self.tmp / "aether_state.bin"
        self.cards_path = self.data_dir / "pending-hitl.json"
        self.clock = _Clock()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ── helpers ────────────────────────────────────────────────────────────

    def gate(self, opener=None) -> NixRingGate:
        return NixRingGate(
            data_dir=self.data_dir,
            managed_path=self.managed,
            aether_url="http://127.0.0.1:18182",
            parse_cmd=None,
            opener=opener,
        )

    def bridge(self, opener=None, mode: str = "shadow") -> JarbasRuntimeBridge:
        return JarbasRuntimeBridge(
            gate=self.gate(opener),
            reader=System0Reader(s0_path=self.s0_path, state_path=self.state_path),
            mode=mode,
            clock=self.clock,
            cards_path=self.cards_path,
        )

    def publish(
        self,
        flow_regime: int = 0,
        identity: float = 1.0,
        cert_digest: bytes = S0_CERT,
    ) -> None:
        snap = S0Snapshot(
            tick=7,
            r_order=0.9,
            free_energy=0.01,
            self_field_err=0.0,
            contradictions=0,
            flow_regime=flow_regime,
            cert_digest=cert_digest,
        )
        self.s0_path.write_bytes(snap.encode())
        self.state_path.write_bytes(
            GovernorState(
                coherence_r=0.9,
                identity_confidence=identity,
                free_energy=0.01,
                flow_regime=flow_regime,
                niche_role=0,
                lan_peers=0,
                cycle_us=81,
                period_us=100,
            ).encode()
        )

    def nix(self) -> str:
        return "{ lib, pkgs, ... }:\n{\n  environment.systemPackages = [ ];\n}\n"

    # ── postura / proatividade ─────────────────────────────────────────────

    def test_sem_frames_postura_e_degraded_fail_closed(self) -> None:
        b = self.bridge()
        status = b.status()
        self.assertEqual(status["posture"]["posture"], "DegradedLocked")
        self.assertFalse(status["posture"]["signed"])
        self.assertFalse(status["posture"]["allows_effects"])
        self.assertEqual(status["posture"]["mode"], "shadow")

    def test_deepfocus_retem_normal_e_libera_quando_volta_normal(self) -> None:
        b = self.bridge()
        self.publish(flow_regime=1)  # DeepFocus
        self.assertEqual(b.poll_posture()["posture"], "DeepFocus")

        held = b.notify("relatório de mercado")
        self.assertFalse(held["delivered"])
        self.assertTrue(held["deferred"])
        urgent = b.notify("queda de identidade", priority="urgent")
        self.assertTrue(urgent["delivered"])
        self.assertEqual(len(b.deferred_notifications()), 1)

        # ainda em DeepFocus: flush manual não acontece por maybe_flush
        self.publish(flow_regime=1)
        self.assertEqual(b.maybe_flush(), [])

        self.publish(flow_regime=0)  # volta a Normal
        b.s0_gate.reset()
        released = b.maybe_flush()
        self.assertEqual([e["content"] for e in released], ["relatório de mercado"])
        self.assertEqual(b.deferred_notifications(), [])

    def test_urgente_em_deepfocus_nao_descarta_fila_no_modo_enforce(self) -> None:
        b = self.bridge(mode=MODE_ENFORCE)
        self.publish(flow_regime=1)  # DeepFocus
        self.assertEqual(b.poll_posture()["posture"], "DeepFocus")

        self.assertTrue(b.notify("relatório de mercado")["deferred"])
        urgent = b.notify("queda de identidade", priority="urgent")
        self.assertTrue(urgent["delivered"])
        # urgente é entregue, mas não é atalho para liberar o que está retido
        self.assertEqual(urgent["released"], [])
        self.assertEqual(
            [e["content"] for e in b.deferred_notifications()], ["relatório de mercado"]
        )

        # já em Normal, o próximo notify libera a fila em enforce
        self.publish(flow_regime=0)
        b.s0_gate.reset()
        after = b.notify("tudo certo")
        self.assertTrue(after["delivered"])
        self.assertEqual(
            [e["content"] for e in after["released"]], ["relatório de mercado"]
        )
        self.assertEqual(b.deferred_notifications(), [])

    def test_identity_alert_retem_e_bloqueia_efeito(self) -> None:
        b = self.bridge(mode=MODE_ENFORCE)
        self.publish(identity=0.1)
        self.assertEqual(b.poll_posture()["posture"], "IdentityAlert")
        self.assertFalse(b.notify("oi")["delivered"])
        decision = b.bind_openjarvis_runtime()["check_tool"]("file_write")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, "identity_alert")

    # ── Fase 1: card ───────────────────────────────────────────────────────

    def test_propose_cria_card_pendente_com_digest_e_ttl(self) -> None:
        b = self.bridge()
        self.publish()  # S0 assinado: o card guarda o cert_digest do quadro
        nix = self.nix()
        out = b.propose_nix_patch(nix, "trocar modelo base", arm_ring=True)
        self.assertTrue(out["ok"], out)
        card = out["card"]
        self.assertEqual(card["status"], CARD_PENDING)
        self.assertEqual(card["staging_digest"], sha256_hex(nix.encode("utf-8")))
        self.assertEqual(card["cert_digest"], S0_CERT_HEX)
        self.assertEqual(card["ttl_remaining_s"], CONFIRM_TTL_S)
        self.assertEqual(card["reason"], "trocar modelo base")
        self.assertTrue(Path(card["staged_path"]).is_file())
        self.assertTrue((self.data_dir / "nix-apply.request").exists())
        self.assertIn("+  environment.systemPackages", card["diff_preview"])
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_propose_fora_da_allowlist_nao_cria_card(self) -> None:
        b = self.bridge()
        out = b.propose_nix_patch("{ ... }: { boot.loader.grub.enable = true; }", "x")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "validation_failed")
        self.assertEqual(b.pending_hitl_cards(), [])
        self.assertFalse(self.cards_path.exists())

    def test_cards_sobrevivem_a_restart(self) -> None:
        b = self.bridge()
        out = b.propose_nix_patch(self.nix(), "persistir", arm_ring=True)
        card_id = out["card"]["card_id"]
        other = self.bridge()
        reloaded = other.pending_hitl_cards()
        self.assertEqual([c["card_id"] for c in reloaded], [card_id])

    # ── Fase 2: sanção ─────────────────────────────────────────────────────

    def test_approve_sem_token_nao_escreve_confirm(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})
        b = self.bridge(opener=op)
        self.publish()
        card_id = b.propose_nix_patch(self.nix(), "sem token", arm_ring=True)["card"]["card_id"]
        out = b.approve_hitl_card(card_id, "")
        self.assertFalse(out["ok"])
        self.assertEqual(out["reason"], "missing hitl_token")
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())
        self.assertEqual(b.get_card(card_id)["status"], CARD_PENDING)
        self.assertEqual(op.last_body, {})

    def test_approve_403_sem_hitl_mantem_card_pendente(self) -> None:
        op = _opener(
            403,
            {"verdict": "Propose", "effect_allowed": False, "reason": "needs_hitl"},
        )
        b = self.bridge(opener=op)
        self.publish()
        card_id = b.propose_nix_patch(self.nix(), "token errado", arm_ring=True)["card"]["card_id"]
        out = b.approve_hitl_card(card_id, "token-errado")
        self.assertFalse(out["ok"])
        self.assertEqual(out["http_status"], 403)
        self.assertEqual(out["verdict"], "Propose")
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())
        card = b.get_card(card_id)
        self.assertEqual(card["status"], CARD_PENDING)
        self.assertEqual(card["attempts"][-1]["http_status"], 403)
        self.assertEqual(op.last_headers.get("x-aether-hitl"), "token-errado")
        self.assertEqual(op.last_body["authority"], 255)

    def test_approve_200_act_grava_confirm(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})
        b = self.bridge(opener=op)
        self.publish()
        nix = self.nix()
        card_id = b.propose_nix_patch(nix, "aprovado", arm_ring=True)["card"]["card_id"]
        out = b.approve_hitl_card(card_id, "dev-hitl-255")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["http_status"], 200)
        self.assertEqual(b.get_card(card_id)["status"], CARD_CONFIRMED)
        staging = sha256_hex(nix.encode("utf-8"))
        confirm = (self.data_dir / "nix-confirm.request").read_text(encoding="utf-8")
        self.assertIn(f"verdict_digest={staging}", confirm)
        self.assertIn(f"staging_digest={staging}", confirm)
        self.assertIn(f"cert_digest={S0_CERT_HEX}", confirm)
        self.assertIn("effect_allowed=true", confirm)
        # A evidência enviada é o certificado do S0, não o digest do staging.
        self.assertEqual(op.last_body["cert_digest"], S0_CERT_HEX)
        self.assertEqual(op.last_body["artifact_digest"], staging)
        self.assertEqual(out["cert_digest"], S0_CERT_HEX)
        self.assertEqual(out["staging_digest"], staging)

    def test_approve_sem_certificado_do_s0_recusa_antes_da_rede(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})
        b = self.bridge(opener=op)
        self.publish(cert_digest=b"\x00" * 32)  # S0 sem certificado
        card_id = b.propose_nix_patch(self.nix(), "sem S0", arm_ring=True)["card"]["card_id"]
        out = b.approve_hitl_card(card_id, "dev-hitl-255")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "no_s0_certificate")
        self.assertEqual(op.last_body, {})  # nada foi enviado ao AETHER
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())
        card = b.get_card(card_id)
        self.assertEqual(card["status"], CARD_PENDING)
        self.assertEqual(card["attempts"][-1]["reason"], "s0 certificate unavailable (fail-closed)")

    def test_ttl_vencido_bloqueia_approve(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})
        b = self.bridge(opener=op)
        card_id = b.propose_nix_patch(self.nix(), "vai vencer", arm_ring=True)["card"]["card_id"]
        self.clock.advance(CONFIRM_TTL_S + 1)
        out = b.approve_hitl_card(card_id, "dev-hitl-255")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], f"card_{CARD_EXPIRED}")
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())
        self.assertEqual(op.last_body, {})

    def test_reject_pede_rollback(self) -> None:
        b = self.bridge()
        card_id = b.propose_nix_patch(self.nix(), "rejeitar", arm_ring=True)["card"]["card_id"]
        out = b.reject_hitl_card(card_id)
        self.assertTrue(out["ok"])
        self.assertEqual(b.get_card(card_id)["status"], CARD_REJECTED)
        rollback = (self.data_dir / "nix-rollback.request").read_text(encoding="utf-8")
        self.assertIn(f"reason=hitl_rejected:{card_id}", rollback)

    # ── composição com o OpenJarvis ────────────────────────────────────────

    def test_bind_openjarvis_envolve_executor_sem_tocar_no_upstream(self) -> None:
        class _Executor:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def execute(self, tool_name: str, *args, **kwargs):
                self.calls.append(tool_name)
                return {"ok": True, "tool": tool_name}

        class _Proactive:
            def notify(self, content: str) -> None:
                return None

        b = self.bridge(mode=MODE_ENFORCE)
        executor = _Executor()
        proactive = _Proactive()
        bound = b.bind_openjarvis_runtime(executor=executor, proactive_agent=proactive)
        self.assertIn("executor.execute", bound["attached"])
        self.assertIn("proactive_agent.system0", bound["attached"])

        # sem S0 assinado, efeito é negado antes de chegar ao executor
        blocked = executor.execute("file_write")
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["blocked_by"], "system0")
        self.assertEqual(executor.calls, [])

        # leitura continua liberada mesmo sem postura
        allowed = executor.execute("calculator")
        self.assertTrue(allowed["ok"])
        self.assertEqual(executor.calls, ["calculator"])


if __name__ == "__main__":
    unittest.main()
