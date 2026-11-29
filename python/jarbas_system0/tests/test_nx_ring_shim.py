"""Testes do shim ``scripts/nx-ring.py`` (CLI deprecado).

O shim não pode conter lógica própria: cada subcomando tem de produzir o
mesmo efeito que ``jarbas_system0.nix_ring_gate`` produziria. Se alguém
reintroduzir validação/staging no script, estes testes continuam verdes —
o que eles garantem é o contrato: o request file só aparece pelo gate.
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SHIM = ROOT / "scripts" / "nx-ring.py"

VALID = """{ lib, pkgs, ... }:
{
  environment.systemPackages = [ ];
  services.nosd.enable = true;
}
"""

DENIED = '{ ... }: { boot.loader.grub.enable = true; }'


class ShimTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nx_shim_")
        self.tmp = Path(self._tmp.name)
        self.data = self.tmp / "nosd"
        self.candidate = self.tmp / "candidate.nix"
        self.candidate.write_text(VALID, encoding="utf-8", newline="\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_shim(self, *argv: str, env: dict[str, str] | None = None):
        base = {k: v for k, v in __import__("os").environ.items() if k != "NOSD_NIX_RING"}
        base.update(env or {})
        return subprocess.run(
            [sys.executable, str(SHIM), *argv, "--data-dir", str(self.data), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=base,
            check=False,
        )

    def test_validate_ok_e_avisa_depreciacao(self) -> None:
        r = self.run_shim("validate", str(self.candidate))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("deprecado", r.stderr)
        self.assertIn("jarbas_system0.nix_ring_gate", r.stderr)
        payload = json.loads(r.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["sha256"]), 64)

    def test_validate_rejeita_denylist(self) -> None:
        bad = self.tmp / "bad.nix"
        bad.write_text(DENIED, encoding="utf-8", newline="\n")
        r = self.run_shim("validate", str(bad))
        self.assertEqual(r.returncode, 1)
        payload = json.loads(r.stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(any("boot.loader" in e for e in payload["errors"]))

    def test_apply_desarmado_nao_escreve_apply_request(self) -> None:
        r = self.run_shim("apply", str(self.candidate))
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertTrue(payload["ok"])
        self.assertIsNone(payload["apply_request_path"])
        self.assertTrue((self.data / "staging-ai-managed.nix").exists())
        self.assertFalse((self.data / "nix-apply.request").exists())

    def test_apply_armado_escreve_apply_request(self) -> None:
        r = self.run_shim("apply", str(self.candidate), env={"NOSD_NIX_RING": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertTrue(payload["ok"])
        self.assertIsNotNone(payload["apply_request_path"])
        self.assertTrue((self.data / "nix-apply.request").exists())

    def test_confirm_sem_hitl_nao_escreve_confirm_request(self) -> None:
        self.run_shim("apply", str(self.candidate), env={"NOSD_NIX_RING": "1"})
        r = self.run_shim("confirm", str(self.data / "staging-ai-managed.nix"))
        self.assertEqual(r.returncode, 1)
        payload = json.loads(r.stdout)
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["confirm_request_path"])
        self.assertFalse((self.data / "nix-confirm.request").exists())

    def test_rollback_e_status(self) -> None:
        r = self.run_shim("rollback", "--reason", "teste")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.data / "nix-rollback.request").exists())

        s = self.run_shim("status")
        self.assertEqual(s.returncode, 0, s.stderr)
        payload = json.loads(s.stdout)
        self.assertTrue(payload["rollback_request"])
        self.assertFalse(payload["confirm_request"])


if __name__ == "__main__":
    unittest.main()
