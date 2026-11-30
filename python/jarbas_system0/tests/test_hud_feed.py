"""Feed do HUD: leitura pura, bloqueio de mutação e card auditável.

Sem rede e sem ``nix``: o gate roda com ``parse_cmd=None`` e o S0 é publicado
em arquivo, como nos testes da ponte.

    python -m unittest discover -s python/jarbas_system0/tests -v
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarbas_system0.hud_feed import (
    HUD_SCHEMA,
    build_hud_snapshot,
    mutation_state,
    render_card,
)
from jarbas_system0.nix_ring_gate import CONFIRM_TTL_S, NixRingGate
from jarbas_system0.runtime_bridge import JarbasRuntimeBridge
from jarbas_system0.system0 import GovernorState, S0Snapshot, System0Reader

S0_CERT = bytes(range(1, 33))
S0_CERT_HEX = S0_CERT.hex()
#: Relógio fixo: o TTL do card tem de ser exatamente o do gate, sem skew.
NOW = 1_700_000_000.0


class HudFeedTests(unittest.TestCase):
    def setUp(self) -> None:
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("AETHER_HITL_TOKEN", None)
        self._tmp = tempfile.TemporaryDirectory(prefix="jarbas_hud_")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / "nosd"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.managed = self.tmp / "etc" / "ai-managed.nix"
        self.managed.parent.mkdir(parents=True, exist_ok=True)
        self.s0_path = self.tmp / "aether_s0.bin"
        self.state_path = self.tmp / "aether_state.bin"
        self.cards_path = self.data_dir / "pending-hitl.json"

    def bridge(self) -> JarbasRuntimeBridge:
        gate = NixRingGate(
            data_dir=self.data_dir,
            managed_path=self.managed,
            aether_url="http://127.0.0.1:18182",
            parse_cmd=None,
        )
        return JarbasRuntimeBridge(
            gate=gate,
            reader=System0Reader(s0_path=self.s0_path, state_path=self.state_path),
            mode="shadow",
            clock=lambda: NOW,
            cards_path=self.cards_path,
        )

    def publish(self, *, flow_regime: int = 0, identity: float = 1.0, contradictions: int = 0) -> None:
        self.s0_path.write_bytes(
            S0Snapshot(
                tick=7,
                r_order=0.9,
                free_energy=0.01,
                self_field_err=0.0,
                contradictions=contradictions,
                flow_regime=flow_regime,
                cert_digest=S0_CERT,
            ).encode()
        )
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

    # ── bloqueio de mutação ────────────────────────────────────────────────

    def test_sem_s0_bloqueia_mutacao_e_explica_o_motivo(self) -> None:
        snapshot = build_hud_snapshot(self.bridge())
        self.assertEqual(snapshot["schema"], HUD_SCHEMA)
        self.assertEqual(snapshot["posture"]["posture"], "DegradedLocked")
        self.assertFalse(snapshot["mutations"]["allowed"])
        self.assertEqual(snapshot["mutations"]["reason"], "s0_unavailable")
        self.assertTrue(snapshot["mutations"]["detail"], "diagnóstico cru ausente")
        self.assertEqual(snapshot["cards"], {"pending": 0, "items": []})

    def test_s0_saudavel_libera_mutacao(self) -> None:
        bridge = self.bridge()
        self.publish()
        snapshot = build_hud_snapshot(bridge)
        self.assertEqual(snapshot["posture"]["posture"], "Normal")
        self.assertEqual(snapshot["posture"]["cert_digest"], S0_CERT_HEX)
        self.assertTrue(snapshot["mutations"]["allowed"])
        self.assertEqual(snapshot["mutations"]["reason"], "ok")

    def test_identity_alert_bloqueia_mesmo_com_admissao_allow(self) -> None:
        bridge = self.bridge()
        self.publish(identity=0.1)
        snapshot = build_hud_snapshot(bridge)
        self.assertEqual(snapshot["posture"]["admission"], "allow")
        self.assertFalse(snapshot["mutations"]["allowed"])
        self.assertEqual(snapshot["mutations"]["reason"], "posture_identityalert")

    def test_quarentena_bloqueia_mesmo_com_postura_normal(self) -> None:
        bridge = self.bridge()
        self.publish(contradictions=2)
        snapshot = build_hud_snapshot(bridge)
        self.assertEqual(snapshot["posture"]["posture"], "Normal")
        self.assertEqual(snapshot["posture"]["admission"], "quarantine")
        self.assertFalse(snapshot["mutations"]["allowed"])
        self.assertEqual(snapshot["mutations"]["reason"], "admission_quarantine")

    def test_mutation_state_deepfocus_continua_permitindo(self) -> None:
        # DeepFocus retém notificação proativa, mas não é quarentena de efeito.
        self.assertTrue(
            mutation_state(
                {"allows_effects": True, "signed": True, "admission": "allow", "posture": "DeepFocus"}
            )["allowed"]
        )

    # ── cards no painel ────────────────────────────────────────────────────

    def test_card_traz_diff_do_staging_e_digests(self) -> None:
        bridge = self.bridge()
        self.publish()
        out = bridge.propose_nix_patch(self.nix(), "trocar modelo base", arm_ring=True)
        self.assertTrue(out["ok"], out)
        snapshot = build_hud_snapshot(bridge)
        self.assertEqual(snapshot["cards"]["pending"], 1)
        card = snapshot["cards"]["items"][0]
        self.assertEqual(card["status"], "pending")
        self.assertEqual(card["staging_digest"], out["card"]["staging_digest"])
        self.assertEqual(card["staging_digest_short"], out["card"]["staging_digest"][:12])
        self.assertEqual(card["cert_digest"], S0_CERT_HEX)
        self.assertEqual(card["ttl_remaining_s"], CONFIRM_TTL_S)
        self.assertIn("+  environment.systemPackages", card["diff_preview"])

        text = render_card(card)
        self.assertIn(out["card"]["card_id"], text)
        self.assertIn("sha256(staging)", text)
        self.assertIn("+  environment.systemPackages", text)

    def test_card_sem_certificado_avisa_no_painel(self) -> None:
        bridge = self.bridge()  # sem S0 publicado: card sem certificado
        out = bridge.propose_nix_patch(self.nix(), "sem s0", arm_ring=True)
        self.assertTrue(out["ok"], out)
        card = build_hud_snapshot(bridge)["cards"]["items"][0]
        self.assertEqual(card["cert_digest"], "")
        self.assertIn("Fase 2 bloqueada", render_card(card))

    # ── leitura pura ───────────────────────────────────────────────────────

    def test_snapshot_nao_escreve_em_disco(self) -> None:
        bridge = self.bridge()
        self.publish()
        bridge.propose_nix_patch(self.nix(), "read-only", arm_ring=True)
        before_files = sorted(p.name for p in self.data_dir.iterdir())
        before_mtime = self.cards_path.stat().st_mtime_ns
        for _ in range(20):
            build_hud_snapshot(bridge)
        self.assertEqual(sorted(p.name for p in self.data_dir.iterdir()), before_files)
        self.assertEqual(self.cards_path.stat().st_mtime_ns, before_mtime)


if __name__ == "__main__":
    unittest.main()
