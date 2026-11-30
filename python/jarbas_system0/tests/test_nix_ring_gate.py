"""Testes do gate NX.1 two-phase (nix-jarbas) com veredito AETHER fail-closed.

Roda com::

    PYTHONPATH=python python -m unittest discover -s python/jarbas_system0/tests -v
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


S0_CERT = "ab" * 32


def _opener(status: int, body: dict | None, *, echo_cert: bool = True):
    def _open(req, timeout=0):
        # expõe o request para inspeção via atributo
        _open.last_request = req
        _open.last_headers = {k.lower(): v for k, v in req.header_items()}
        _open.last_body = json.loads(req.data.decode("utf-8"))
        presented = dict(body or {})
        # AETHER real: ecoa o cert_digest e devolve a postura quando há S0.
        sent = _open.last_body.get("cert_digest")
        if echo_cert and sent:
            presented.setdefault("cert_digest", sent)
            presented.setdefault("posture", "Normal")
        if 400 <= status:
            raise urllib.error.HTTPError(req.full_url, status, "err", hdrs=None, fp=io.BytesIO(json.dumps(presented).encode("utf-8")))
        return _Resp(status, presented)

    _open.last_request = None
    _open.last_headers = {}
    _open.last_body = {}
    return _open


class NixRingGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nx_ring_gate_")
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / "nosd"
        self.managed = self.tmp / "etc" / "ai-managed.nix"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.managed.parent.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def gate(self, opener=None, **kw) -> NixRingGate:
        return NixRingGate(
            data_dir=self.data_dir,
            managed_path=self.managed,
            aether_url="http://127.0.0.1:18182",
            parse_cmd=None,  # testes não dependem de nix-instantiate
            opener=opener,
            **kw,
        )

    def valid_nix(self) -> str:
        return """{ lib, pkgs, ... }:
{
  environment.systemPackages = [ ];
  services.nosd.enable = true;
}
"""

    # 1) allowlist/denylist
    def test_rejeita_boot_loader_fora_da_allowlist(self) -> None:
        g = self.gate()
        bad = '{ ... }: { boot.loader.grub.enable = true; }'
        r = g.propose_and_stage(bad)
        self.assertFalse(r.ok)
        self.assertIsNone(r.apply_request_path)
        self.assertFalse((self.data_dir / "nix-apply.request").exists())
        self.assertTrue(any("boot.loader" in e or "denied" in e.lower() for e in r.validation.errors))

    def test_rejeita_openssh_fora_da_allowlist(self) -> None:
        g = self.gate()
        bad = '{ ... }: { services.openssh.enable = true; }'
        r = g.propose_and_stage(bad)
        self.assertFalse(r.ok)
        self.assertIsNone(r.apply_request_path)
        self.assertFalse((self.data_dir / "nix-apply.request").exists())
        self.assertTrue(any("openssh" in e or "denied" in e.lower() for e in r.validation.errors))

    # 2) fluxo completo Fase 1 -> veredito 200/Act -> Fase 2
    def test_fluxo_two_phase_200_act_escreve_confirm(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True, "hitl": "required"})
        g = self.gate(opener=op)
        nix = self.valid_nix()
        stage = g.propose_and_stage(nix, arm_ring=True)
        self.assertTrue(stage.ok, stage.note)
        self.assertTrue(stage.validation.ok)
        self.assertTrue((self.data_dir / "nix-apply.request").exists())
        req = (self.data_dir / "nix-apply.request").read_text(encoding="utf-8")
        self.assertIn(f"staging={g.staging_path}", req)

        staging_digest = sha256_hex(nix.encode("utf-8"))
        confirm = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertTrue(confirm.ok, confirm.note)
        self.assertEqual(confirm.verdict.http_status, 200)
        self.assertEqual(confirm.verdict.verdict, "Act")
        self.assertTrue(confirm.verdict.effect_allowed)
        self.assertEqual(confirm.cert_digest, S0_CERT)
        self.assertEqual(confirm.staging_digest, staging_digest)
        self.assertTrue((self.data_dir / "nix-confirm.request").exists())
        confirm_body = (self.data_dir / "nix-confirm.request").read_text(encoding="utf-8")
        self.assertIn("verdict=Act", confirm_body)
        self.assertIn("effect_allowed=true", confirm_body)
        self.assertIn(f"verdict_digest={staging_digest}", confirm_body)
        self.assertIn(f"staging_digest={staging_digest}", confirm_body)
        self.assertIn(f"cert_digest={S0_CERT}", confirm_body)

        # request enviado ao AETHER: certificado do S0 + artefato separado
        self.assertEqual(op.last_headers.get("x-aether-hitl"), "dev-hitl-255")
        self.assertEqual(op.last_body["kind"], "action")
        self.assertEqual(op.last_body["authority"], 255)
        self.assertEqual(op.last_body["effect"], "irreversible")
        self.assertEqual(op.last_body["cert_digest"], S0_CERT)
        self.assertEqual(op.last_body["artifact_digest"], staging_digest)
        self.assertEqual(op.last_body["violations"], 0)

    # 3) bloqueios Fase 2
    def test_bloqueia_403_sem_hitl_nao_escreve_confirm(self) -> None:
        op = _opener(403, {"verdict": "Propose", "effect_allowed": False, "hitl": "required", "posture": "Normal"})
        g = self.gate(opener=op)
        nix = self.valid_nix()
        g.propose_and_stage(nix, arm_ring=True)
        r = g.confirm_switch(g.staging_path, "token-ausente-ou-errado", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict.http_status, 403)
        self.assertEqual(r.verdict.verdict, "Propose")
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_bloqueia_abstain_s0_ausente(self) -> None:
        op = _opener(200, {"verdict": "Abstain", "effect_allowed": False, "admission": "quarantine"})
        g = self.gate(opener=op)
        nix = self.valid_nix()
        g.propose_and_stage(nix, arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict.verdict, "Abstain")
        self.assertFalse(r.verdict.effect_allowed)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_bloqueia_propose_needs_hitl(self) -> None:
        op = _opener(200, {"verdict": "Propose", "effect_allowed": False, "reason": "needs_hitl", "hitl": "required"})
        g = self.gate(opener=op)
        nix = self.valid_nix()
        g.propose_and_stage(nix, arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict.verdict, "Propose")
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_bloqueia_servidor_offline(self) -> None:
        def offline(req, timeout=0):
            raise urllib.error.URLError("connection refused")

        g = self.gate(opener=offline)
        nix = self.valid_nix()
        g.propose_and_stage(nix, arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertIsNone(r.verdict.http_status)
        self.assertIn("failed", r.verdict.reason)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    # 4) TTL e rollback
    def test_confirm_request_expira_apos_ttl(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})
        g = self.gate(opener=op)
        nix = self.valid_nix()
        g.propose_and_stage(nix, arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertTrue(r.ok)
        confirm_path = self.data_dir / "nix-confirm.request"
        self.assertTrue(confirm_path.exists())
        # lê ts gravado
        text = confirm_path.read_text(encoding="utf-8")
        ts_line = [ln for ln in text.splitlines() if ln.startswith("ts=")][0]
        ts = int(ts_line.split("=", 1)[1])
        self.assertFalse(g.confirm_request_expired(now=ts + CONFIRM_TTL_S))
        self.assertTrue(g.confirm_request_expired(now=ts + CONFIRM_TTL_S + 1))

    def test_nega_veredito_e_emite_rollback_quando_solicitado(self) -> None:
        op = _opener(200, {"verdict": "Propose", "effect_allowed": False, "reason": "needs_hitl"})
        g = self.gate(opener=op)
        nix = self.valid_nix()
        g.propose_and_stage(nix, arm_ring=True)
        r = g.confirm_switch(
            g.staging_path, "dev-hitl-255", cert_digest=S0_CERT, emit_rollback_on_deny=True
        )
        self.assertFalse(r.ok)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())
        self.assertIsNotNone(r.rollback_request_path)
        self.assertTrue((self.data_dir / "nix-rollback.request").exists())
        rb = (self.data_dir / "nix-rollback.request").read_text(encoding="utf-8")
        self.assertIn("reason=", rb)
        self.assertIn(f"cert_digest={S0_CERT}", rb)
        self.assertIn(f"staging_digest={sha256_hex(nix.encode('utf-8'))}", rb)

    def test_nao_escreve_confirm_sem_hitl_token(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})
        g = self.gate(opener=op)
        nix = self.valid_nix()
        g.propose_and_stage(nix, arm_ring=True)
        r = g.confirm_switch(g.staging_path, "", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict.reason, "missing hitl_token")
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())
        self.assertIsNone(op.last_request)  # fail-closed antes de chamar rede

    # 3b) evidência: certificado do S0, não o digest do staging
    def test_confirm_sem_certificado_do_s0_nao_chama_rede(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255")
        self.assertFalse(r.ok)
        self.assertIn("certificado", r.note)
        self.assertIsNone(op.last_request)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_cert_digest_malformado_nao_chama_rede(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest="nao-hex")
        self.assertFalse(r.ok)
        self.assertIn("cert_digest", r.note)
        self.assertIsNone(op.last_request)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_cert_digest_nao_ecoado_nao_escreve_confirm(self) -> None:
        op = _opener(200, {"verdict": "Act", "effect_allowed": True}, echo_cert=False)
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertIn("não ecoado", r.verdict.reason)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_act_sem_postura_medida_e_recusado(self) -> None:
        def opener(req, timeout=0):
            body = json.loads(req.data.decode("utf-8"))
            # ecoa o certificado mas não mediu postura (S0 ausente na borda)
            return _Resp(200, {"verdict": "Act", "effect_allowed": True, "cert_digest": body["cert_digest"], "posture": None})

        g = self.gate(opener=opener)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertIn("postura", r.verdict.reason)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())


if __name__ == "__main__":
    unittest.main()
