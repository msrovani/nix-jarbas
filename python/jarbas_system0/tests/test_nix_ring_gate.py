"""Testes do gate NX.1 two-phase (nix-jarbas) com veredito AETHER fail-closed.

Roda com::

    PYTHONPATH=python python -m unittest discover -s python/jarbas_system0/tests -v
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import hashlib
import hmac
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from jarbas_system0.nix_ring_gate import (
    CONFIRM_TTL_S,
    RECEIPT_MISMATCH_REASON,
    RECEIPT_SECRET_MISSING_REASON,
    RECEIPT_V2_SCHEMA,
    NixRingGate,
    receipt_canonical_string,
    verify_receipt_signature,
    verify_receipt_v2_bindings,
    rollback_canonical_string,
    sign_rollback,
    sha256_hex,
    validate_nix_text,
    verify_receipt_mac,
)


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
RECEIPT_TICK = 78


def _expected_mac(payload: dict, secret: str) -> str:
    """HMAC do contrato `48eb123`, escrito à mão (não usa o módulo sob teste)."""
    artifact = payload.get("artifact_digest")
    canonical = "aether.receipt/1|{}|{}|{}|{}|{}|{}".format(
        payload["tick"],
        payload["posture"],
        payload["cert_digest"],
        artifact if artifact else "none",
        payload["verdict"],
        "true" if payload["effect_allowed"] else "false",
    )
    return hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def _opener(
    status: int,
    body: dict | None,
    *,
    echo_cert: bool = True,
    receipt_secret: str | None = None,
    tamper_mac: bool = False,
    omit_mac: bool = False,
):
    def _open(req, timeout=0):
        # expõe o request para inspeção via atributo
        _open.last_request = req
        _open.last_headers = {k.lower(): v for k, v in req.header_items()}
        _open.last_body = json.loads(req.data.decode("utf-8"))
        presented = dict(body or {})
        # AETHER real: ecoa cert_digest/artifact_digest/tick, mede a postura e
        # (com segredo) assina o recibo sobre os campos ecoados.
        sent = _open.last_body
        if echo_cert and sent.get("cert_digest"):
            presented.setdefault("cert_digest", sent["cert_digest"])
            presented.setdefault("posture", "Normal")
        if receipt_secret is not None:
            presented.setdefault("tick", RECEIPT_TICK)
            presented.setdefault("artifact_digest", sent.get("artifact_digest"))
            presented.setdefault("effect_allowed", True)
            if not omit_mac:
                presented["receipt_mac"] = (
                    "0" * 64 if tamper_mac else _expected_mac(presented, receipt_secret)
                )
        if 400 <= status:
            raise urllib.error.HTTPError(req.full_url, status, "err", hdrs=None, fp=io.BytesIO(json.dumps(presented).encode("utf-8")))
        return _Resp(status, presented)

    _open.last_request = None
    _open.last_headers = {}
    _open.last_body = {}
    return _open


class NixRingGateTests(unittest.TestCase):
    def setUp(self) -> None:
        # Isola o ambiente: o segredo do recibo vem de AETHER_HITL_TOKEN.
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in (
            "AETHER_HITL_TOKEN",
            "AETHER_RECEIPT_SECRET",
            "NOSD_NIX_REQUIRE_RECEIPT_MAC",
            "NOSD_NIX_RING",
            "NOSD_NIX_TWO_PHASE",
        ):
            os.environ.pop(name, None)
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

    def test_payload_adversarial_nao_tem_redos(self) -> None:
        import time

        payload = "{ ... }: {\n  " + "a" + ".a" * 4000 + "!\n}\n"
        start = time.perf_counter()
        result = validate_nix_text(payload, parse_cmd=None)
        elapsed = time.perf_counter() - start
        self.assertFalse(result.ok)
        self.assertLess(elapsed, 0.5, f"validador cresceu com a entrada: {elapsed:.3f}s")

    def test_comentario_nao_bloqueia_e_multilinha_nao_escapa(self) -> None:
        commented = "{ ... }: {\n  # systemd.services nao e allowlist\n  environment.systemPackages = [ ];\n}\n"
        self.assertTrue(validate_nix_text(commented, parse_cmd=None).ok)
        multiline = "{ ... }: {\n  systemd\n    .services.pwn.enable = true;\n}\n"
        result = validate_nix_text(multiline, parse_cmd=None)
        self.assertFalse(result.ok)
        self.assertTrue(any("systemd" in e for e in result.errors))

    def test_proposta_json_renderiza_template_fixo(self) -> None:
        g = self.gate()
        proposal = json.dumps(
            {
                "packages": ["pkgs.htop"],
                "kernelModules": ["coretemp"],
                "firmware": [],
                "nosd": {"enable": True},
            }
        )
        r = g.propose_and_stage(proposal, arm_ring=False)
        self.assertTrue(r.ok, r.validation.errors)
        text = Path(r.staging_path).read_text(encoding="utf-8")
        self.assertIn("environment.systemPackages", text)
        self.assertIn("pkgs.htop", text)
        self.assertIn('"coretemp"', text)
        self.assertNotIn("activationScripts", text)

    def test_proposta_json_rejeita_tipo_errado(self) -> None:
        g = self.gate()
        r = g.propose_and_stage('{"nosd": {"enable": "false"}}')
        self.assertFalse(r.ok)
        self.assertTrue(any("booleano" in e for e in r.validation.errors))

    def test_proposta_json_rejeita_chave_desconhecida(self) -> None:
        g = self.gate()
        r = g.propose_and_stage('{"activationScripts": {"x": "pwn"}}')
        self.assertFalse(r.ok)
        self.assertTrue(any("não suportadas" in e for e in r.validation.errors))

    def test_anel_armado_exige_recibo_por_default(self) -> None:
        # V-09: com NOSD_NIX_RING=1 e two-phase, recibo é exigido sem env extra.
        os.environ["NOSD_NIX_RING"] = "1"
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})  # sem assinatura
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict.reason, RECEIPT_MISMATCH_REASON)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_efeito_allowed_string_e_recusado(self) -> None:
        def opener(req, timeout=0):
            body = json.loads(req.data.decode("utf-8"))
            return _Resp(
                200,
                {
                    "verdict": "Act",
                    "effect_allowed": "false",
                    "cert_digest": body["cert_digest"],
                    "posture": "Normal",
                    "tick": 1,
                },
            )

        g = self.gate(opener=opener)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertIn("booleano", r.verdict.reason)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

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
        self.assertIn("nonce=", rb)
        self.assertIn("rollback_canonical=jarbas.rollback/1|", rb)
        self.assertIn("rollback_mac=", rb)

    def test_confirm_com_ts_no_futuro_e_tratado_como_expirado(self) -> None:
        g = self.gate(opener=_opener(200, {"verdict": "Act", "effect_allowed": True}))
        path = self.data_dir / "nix-confirm.request"
        path.write_text("ts=9999999999\n", encoding="utf-8")
        self.assertTrue(g.confirm_request_expired(now=1_700_000_000))

    def test_rollback_mac_cobre_todos_os_campos(self) -> None:
        g = self.gate(opener=_opener(200, {"verdict": "Act", "effect_allowed": True}))
        with mock.patch.dict(
            os.environ, {"AETHER_RECEIPT_SECRET": "segredo-de-teste"}, clear=False
        ):
            path = Path(g.request_rollback("hitl_rejected", cert_digest=S0_CERT, staging_digest="abc"))
        text = path.read_text(encoding="utf-8")
        fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
        canonical = rollback_canonical_string(
            ts=int(fields["ts"]),
            cert_digest=S0_CERT,
            staging_digest="abc",
            reason="hitl_rejected",
            nonce=fields["nonce"],
        )
        self.assertEqual(fields["rollback_canonical"], canonical)
        self.assertEqual(fields["rollback_mac"], sign_rollback(canonical, "segredo-de-teste"))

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

    # 3c) recibo assinado (AETHER 48eb123)
    def test_canonico_e_recibo_batem_com_o_contrato(self) -> None:
        payload = {
            "tick": RECEIPT_TICK,
            "posture": "DeepFocus",
            "cert_digest": S0_CERT,
            "artifact_digest": "cd" * 32,
            "verdict": "Act",
            "effect_allowed": True,
        }
        payload["receipt_mac"] = _expected_mac(payload, "segredo")
        self.assertEqual(
            receipt_canonical_string(payload),
            f"aether.receipt/1|{RECEIPT_TICK}|DeepFocus|{S0_CERT}|{'cd' * 32}|Act|true",
        )
        self.assertTrue(verify_receipt_mac(payload, "segredo"))
        # qualquer campo coberto pelo canônico invalida o recibo
        self.assertFalse(verify_receipt_mac({**payload, "tick": 79}, "segredo"))
        self.assertFalse(verify_receipt_mac({**payload, "posture": "Normal"}, "segredo"))
        self.assertFalse(
            verify_receipt_mac({**payload, "artifact_digest": "ef" * 32}, "segredo")
        )
        self.assertFalse(verify_receipt_mac({**payload, "effect_allowed": False}, "segredo"))
        self.assertFalse(verify_receipt_mac(payload, "outro-segredo"))
        self.assertFalse(verify_receipt_mac(payload, ""))
        self.assertFalse(
            verify_receipt_mac(
                {k: v for k, v in payload.items() if k != "receipt_mac"}, "segredo"
            )
        )
        # ausência de artefato entra como `none`
        sem_artefato = {**payload, "artifact_digest": None}
        self.assertEqual(
            receipt_canonical_string(sem_artefato),
            f"aether.receipt/1|{RECEIPT_TICK}|DeepFocus|{S0_CERT}|none|Act|true",
        )

    def test_recibo_valido_grava_confirm_com_mac_e_tick(self) -> None:
        os.environ["AETHER_HITL_TOKEN"] = "dev-hitl-255"
        op = _opener(
            200, {"verdict": "Act", "effect_allowed": True}, receipt_secret="dev-hitl-255"
        )
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertTrue(r.ok, r.note)
        raw = r.verdict.raw or {}
        self.assertEqual(r.receipt_mac, raw["receipt_mac"])
        self.assertEqual(r.verdict_tick, RECEIPT_TICK)
        self.assertTrue(verify_receipt_mac(raw, "dev-hitl-255"))
        body = (self.data_dir / "nix-confirm.request").read_text(encoding="utf-8")
        self.assertIn(f"receipt_mac={r.receipt_mac}", body)
        self.assertIn(f"verdict_tick={RECEIPT_TICK}", body)

    def test_recibo_adulterado_falha_fechado(self) -> None:
        os.environ["AETHER_HITL_TOKEN"] = "dev-hitl-255"
        op = _opener(
            200,
            {"verdict": "Act", "effect_allowed": True},
            receipt_secret="dev-hitl-255",
            tamper_mac=True,
        )
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict.reason, RECEIPT_MISMATCH_REASON)
        self.assertEqual(r.verdict.http_status, 200)
        self.assertIsNone(r.confirm_request_path)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_recibo_ausente_falha_fechado(self) -> None:
        os.environ["AETHER_HITL_TOKEN"] = "dev-hitl-255"
        op = _opener(
            200,
            {"verdict": "Act", "effect_allowed": True},
            receipt_secret="dev-hitl-255",
            omit_mac=True,
        )
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict.reason, RECEIPT_MISMATCH_REASON)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_recibo_conferido_com_segredo_explicito(self) -> None:
        op = _opener(
            200, {"verdict": "Act", "effect_allowed": True}, receipt_secret="segredo-x"
        )
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(
            g.staging_path, "dev-hitl-255", cert_digest=S0_CERT, receipt_secret="segredo-x"
        )
        self.assertTrue(r.ok, r.note)
        self.assertIsNotNone(r.receipt_mac)

    def test_sem_aether_hitl_token_nao_exige_recibo(self) -> None:
        # borda sem segredo configurado (ou anterior ao 48eb123): sem verificação
        op = _opener(200, {"verdict": "Act", "effect_allowed": True})
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertTrue(r.ok, r.note)
        self.assertIsNone(r.receipt_mac)
        self.assertIsNone(r.verdict_tick)
        body = (self.data_dir / "nix-confirm.request").read_text(encoding="utf-8")
        self.assertNotIn("receipt_mac=", body)

    def test_abstain_stale_or_unknown_cert_falha_fechado(self) -> None:
        # A borda recusou o certificado (janela de quadros): nada é escrito,
        # mesmo com segredo configurado.
        os.environ["AETHER_HITL_TOKEN"] = "dev-hitl-255"
        op = _opener(
            200,
            {
                "verdict": "Abstain",
                "effect_allowed": False,
                "reason": "stale_or_unknown_cert",
            },
            receipt_secret="dev-hitl-255",
        )
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest="cd" * 32)
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict.http_status, 200)
        self.assertEqual(r.verdict.verdict, "Abstain")
        self.assertEqual((r.verdict.raw or {}).get("reason"), "stale_or_unknown_cert")
        self.assertIsNone(r.confirm_request_path)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_require_receipt_mac_por_ambiente_confere_recibo(self) -> None:
        # Flag de ambiente força a conferência; sem env de segredo o token
        # HITL já enviado é o segredo (é o mesmo que a borda usa para assinar).
        os.environ["NOSD_NIX_REQUIRE_RECEIPT_MAC"] = "1"
        op = _opener(
            200, {"verdict": "Act", "effect_allowed": True}, receipt_secret="dev-hitl-255"
        )
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertTrue(r.ok, r.note)
        self.assertIsNotNone(r.receipt_mac)

    def test_require_receipt_mac_recusa_segredo_vazio_explicito(self) -> None:
        # Exigir recibo e passar segredo vazio é insolúvel: recusa antes da rede.
        op = _opener(200, {"verdict": "Act", "effect_allowed": True}, receipt_secret="s")
        g = self.gate(opener=op, require_receipt_mac=True)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(
            g.staging_path, "dev-hitl-255", cert_digest=S0_CERT, receipt_secret=""
        )
        self.assertFalse(r.ok)
        self.assertEqual(r.verdict.reason, RECEIPT_SECRET_MISSING_REASON)
        self.assertIsNone(op.last_request)
        self.assertFalse((self.data_dir / "nix-confirm.request").exists())

    def test_require_receipt_mac_cai_no_hitl_token(self) -> None:
        # Sem env de segredo, o token HITL já enviado vira o segredo do recibo.
        op = _opener(
            200, {"verdict": "Act", "effect_allowed": True}, receipt_secret="dev-hitl-255"
        )
        g = self.gate(opener=op, require_receipt_mac=True)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "dev-hitl-255", cert_digest=S0_CERT)
        self.assertTrue(r.ok, r.note)
        self.assertIsNotNone(r.receipt_mac)

    def test_aether_receipt_secret_tem_precedencia_sobre_o_hitl_token(self) -> None:
        os.environ["AETHER_HITL_TOKEN"] = "token-hitl"
        os.environ["AETHER_RECEIPT_SECRET"] = "segredo-recibo"
        op = _opener(
            200, {"verdict": "Act", "effect_allowed": True}, receipt_secret="segredo-recibo"
        )
        g = self.gate(opener=op)
        g.propose_and_stage(self.valid_nix(), arm_ring=True)
        r = g.confirm_switch(g.staging_path, "token-hitl", cert_digest=S0_CERT)
        self.assertTrue(r.ok, r.note)
        self.assertIsNotNone(r.receipt_mac)


class ReceiptV2AuditTests(unittest.TestCase):
    """Auditoria 2026-11-30 — recibo v2 com assinatura Ed25519."""

    @staticmethod
    def _payload(authority: int = 255, tick: int = 123) -> dict:
        cert = "a" * 64
        canonical = (
            f"{RECEIPT_V2_SCHEMA}|{tick}|Normal|{cert}|none|Act|true|"
            f"{authority}|1700000000|abcd"
        )
        return {
            "schema": "aether.verdict/1",
            "verdict": "Act",
            "effect_allowed": True,
            "posture": "Normal",
            "cert_digest": cert,
            "authority": authority,
            "tick": tick,
            "artifact_digest": None,
            "receipt_schema": RECEIPT_V2_SCHEMA,
            "receipt_canonical": canonical,
            "receipt_sig": "ab" * 64,
            "receipt_mac": "00" * 32,
        }

    def test_bindings_e_canonical_preferido(self) -> None:
        payload = self._payload()
        self.assertTrue(verify_receipt_v2_bindings(payload, payload["receipt_canonical"]))
        self.assertEqual(receipt_canonical_string(payload), payload["receipt_canonical"])
        # authority 120 não pode se passar por sanção humana
        bad = self._payload(authority=120)
        self.assertFalse(verify_receipt_v2_bindings(bad, bad["receipt_canonical"]))
        with self.assertRaises(ValueError):
            receipt_canonical_string(bad)

    def test_assinatura_exigida_quando_chave_publica_configurada(self) -> None:
        payload = self._payload()
        with mock.patch.dict(
            os.environ, {"AETHER_HITL_PUBLIC_KEY": "/run/secrets/hitl.pub"}, clear=False
        ):
            # sem chave pública o modo legado vale; com ela, openssl decide.
            with mock.patch(
                "jarbas_system0.nix_ring_gate.subprocess.run"
            ) as runner:
                runner.return_value.returncode = 0
                self.assertTrue(verify_receipt_signature(payload))
                self.assertIn("pkeyutl", runner.call_args.args[0])
                runner.return_value.returncode = 1
                self.assertFalse(verify_receipt_signature(payload))


if __name__ == "__main__":
    unittest.main()
