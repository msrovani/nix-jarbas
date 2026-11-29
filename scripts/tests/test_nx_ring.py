"""Gate do anel declarativo NixOS (`scripts/nx-ring.py`), só stdlib.

Roda com::

    python -m unittest discover -s scripts/tests -p "test_nx_ring.py" -v

Cobre a parte que este host pode provar sem `nix`: allowlist/denylist,
HitlCard, token 255, instalação atômica, rollback por falha de switch e
watchdog com score/S0. `build_vm`/`switch` ficam em modo `simulated` quando
`nixos-rebuild` não existe — o teste aceita os dois mundos e verifica o
transcript, não o boot real.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "nx-ring.py"
SEED = ROOT / "module" / "ai-managed.nix"

sys.path.insert(0, str(SCRIPT.parent))
_spec = importlib.util.spec_from_file_location("nx_ring", SCRIPT)
nx = importlib.util.module_from_spec(_spec)
sys.modules["nx_ring"] = nx
assert _spec.loader is not None
_spec.loader.exec_module(nx)

CONFORME = """{ lib, ... }:
{
  environment.systemPackages = [ pkgs.htop pkgs.ripgrep ];
  hardware.firmware = [ pkgs.linux-firmware ];
  boot.kernelModules = [ "coretemp" ];
  services.nosd.enable = true;
  services.nosd.modelPath = "/var/lib/nosd/models";
  jarbas.cortexRing.models = [ ./models/planner.bin ];
}
"""


def s0_frame(**over) -> bytes:
    """Frame de 80 B do contrato `S0Snapshot v1` (espelho do Rust)."""
    buf = bytearray(80)
    buf[0:4] = b"AES0"
    struct.pack_into("<H", buf, 4, 1)
    struct.pack_into("<H", buf, 6, 80)
    struct.pack_into("<Q", buf, 8, over.get("tick", 7))
    struct.pack_into("<f", buf, 20, over.get("free_energy", 0.01))
    buf[32] = over.get("flow_regime", 0)
    struct.pack_into("<I", buf, 28, over.get("contradictions", 0))
    buf[33:37] = bytes([96, 120, 128, 200])
    buf[37] = over.get("niche_role", 0)
    struct.pack_into("<H", buf, 38, over.get("flags", 0))
    struct.pack_into("<I", buf, 76, zlib.crc32(bytes(buf[:76])) & 0xFFFFFFFF)
    return bytes(buf)


class RingCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nx_ring_")
        self.tmp = Path(self._tmp.name)
        self.state = self.tmp / "state"
        self.managed = self.tmp / "etc" / "ai-managed.nix"
        self.managed.parent.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # -- helpers -------------------------------------------------------
    def patch(self, text: str = CONFORME, name: str = "candidate.nix") -> Path:
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def token(self, digest: str, **fields) -> Path:
        doc = {"authority": 255, "digest": digest, **fields}
        path = self.tmp / "token.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def run_cli(self, *argv: str, env: dict[str, str] | None = None):
        base = {
            k: v
            for k, v in os.environ.items()
            if k not in ("NX_RING_HITL_KEY", "NOSD_SCORE", "AETHER_S0_PATH")
        }
        base.update(env or {})
        return subprocess.run(
            [sys.executable, str(SCRIPT), *argv],
            capture_output=True,
            text=True,
            env=base,
            check=False,
        )

    def apply_args(self, candidate: Path, *extra: str) -> tuple[str, ...]:
        return (
            "apply",
            str(candidate),
            "--state-dir",
            str(self.state),
            "--managed",
            str(self.managed),
            *extra,
        )

    def transcript(self) -> list[dict]:
        path = self.state / "transcript.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    # ------------------------------------------------------- validação
    def test_rejeita_superficies_criticas(self):
        casos = {
            "boot.loader.grub.enable = true;": "boot.loader",
            'fileSystems."/" = { device = "/dev/sda1"; };': "fileSystems",
            "networking.firewall.enable = false;": "networking.",
            "services.openssh.enable = true;": "services.openssh",
            "systemd.services.evil.enable = true;": "systemd.",
            "users.users.root.hashedPassword = \"x\";": "users.",
            "security.sudo.enable = false;": "security.",
            "nix.settings.experimental-features = [ \"nix-command\" ];": "nix.",
            "environment.etc.\"evil\".text = \"x\";": "environment.etc",
        }
        for line, expected in casos.items():
            with self.subTest(line=line):
                report = nx.validate_file(self.patch("{ }: {\n" + line + "\n}\n"))
                self.assertFalse(report.ok, line)
                detalhe = " ".join(f.detail for f in report.findings)
                self.assertIn(expected.rstrip("."), detalhe)

    def test_rejeita_linguagem_perigosa(self):
        casos = [
            "{ }: { services.nosd.x = import ./evil.nix; }\n",
            "{ }: { services.nosd.x = builtins.exec \"rm -rf /\"; }\n",
            "{ }: { services.nosd.x = builtins.fetchTarball \"https://x\"; }\n",
            "{ }: { services.nosd.x = fetchTarball \"https://x\"; }\n",
            '{ }: { services.nosd.x = "${pkgs.hello}"; }\n',
            "{ }: let y = 1; in { services.nosd.x = y; }\n",
            "{ }: with pkgs; { services.nosd.x = hello; }\n",
            "{ }: { services.nosd.x = if true then 1 else 2; }\n",
            "{ }: { services.nosd.x = pkgs.hello.override {}; }\n",
        ]
        for texto in casos:
            with self.subTest(texto=texto):
                self.assertFalse(nx.validate_file(self.patch(texto)).ok, texto)

    def test_aceita_patch_conforme(self):
        report = nx.validate_file(self.patch())
        self.assertTrue(report.ok, report.findings)
        self.assertIn("environment.systemPackages", report.paths)
        self.assertIn("services.nosd.modelPath", report.paths)
        self.assertIn("jarbas.cortexRing.models", report.paths)

    def test_semente_do_repositorio_valida(self):
        self.assertTrue(SEED.exists())
        report = nx.validate_file(SEED)
        self.assertTrue(report.ok, report.findings)
        self.assertEqual(report.paths, [])

    def test_modulo_de_kernel_fora_da_lista_e_recusado(self):
        texto = "{ }: { boot.kernelModules = [ \"evdi\" ]; }\n"
        report = nx.validate_file(self.patch(texto))
        self.assertFalse(report.ok)
        self.assertEqual(report.findings[0].rule, "kernel_module")

    def test_caminho_fora_da_allowlist(self):
        texto = "{ }: { services.nginx.enable = true; }\n"
        report = nx.validate_file(self.patch(texto))
        self.assertFalse(report.ok)
        self.assertEqual(report.findings[0].rule, "allowlist")

    # ------------------------------------------------------------- plan
    def test_plan_emite_cartao_hitl(self):
        candidato = self.patch()
        proc = self.run_cli(
            "plan", str(candidato), "--managed", str(self.managed), "--json"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        card = json.loads(proc.stdout)
        self.assertEqual(card["schema"], "hitl.card/1")
        self.assertEqual(card["authority_required"], 255)
        self.assertEqual(card["digest"], nx.digest_of(CONFORME))
        self.assertTrue(card["valid"])
        self.assertIn("+", card["diff"])

    def test_plan_recusa_patch_invalido(self):
        proc = self.run_cli(
            "plan", str(self.patch("{ }: { boot.loader.grub.enable = true; }\n")),
            "--managed",
            str(self.managed),
            "--json",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(json.loads(proc.stdout)["valid"])

    # ------------------------------------------------------------ apply
    def test_dry_run_sem_token_exige_hitl_e_nao_escreve(self):
        candidato = self.patch()
        proc = self.run_cli(*self.apply_args(candidato, "--dry-run"))
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertFalse(self.managed.exists())
        etapas = [e["stage"] for e in self.transcript()]
        self.assertIn("hitl", etapas)
        hitl = next(e for e in self.transcript() if e["stage"] == "hitl")
        self.assertEqual(hitl["reason"], "hitl_required")

    def test_token_valido_aplica_e_arma_guard(self):
        candidato = self.patch()
        token = self.token(nx.digest_of(CONFORME))
        proc = self.run_cli(
            *self.apply_args(
                candidato, "--dry-run", "--token", str(token), "--allow-unsigned-hitl"
            )
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["applied"])
        armed = json.loads((self.state / "armed.json").read_text(encoding="utf-8"))
        self.assertEqual(armed["digest"], nx.digest_of(CONFORME))
        self.assertEqual(armed["deadline_s"], 30)

    def test_token_com_digest_divergente_e_recusado(self):
        token = self.token("0" * 64)
        proc = self.run_cli(
            *self.apply_args(self.patch(), "--dry-run", "--token", str(token), "--allow-unsigned-hitl")
        )
        self.assertEqual(proc.returncode, 3)
        self.assertIn("digest", proc.stdout)

    def test_token_com_authority_menor_e_recusado(self):
        doc = self.tmp / "token.json"
        doc.write_text(json.dumps({"authority": 200, "digest": nx.digest_of(CONFORME)}))
        proc = self.run_cli(
            *self.apply_args(self.patch(), "--dry-run", "--token", str(doc), "--allow-unsigned-hitl")
        )
        self.assertEqual(proc.returncode, 3)
        self.assertIn("authority", proc.stdout)

    def test_hmac_obrigatorio_quando_ha_chave(self):
        candidato = self.patch()
        digest = nx.digest_of(CONFORME)
        sem_hmac = self.token(digest)
        proc = self.run_cli(
            *self.apply_args(candidato, "--dry-run", "--token", str(sem_hmac)),
            env={"NX_RING_HITL_KEY": "segredo"},
        )
        self.assertEqual(proc.returncode, 3)
        self.assertIn("hmac", proc.stdout)

        assinado = self.token(
            digest, hmac=hmac.new(b"segredo", digest.encode(), hashlib.sha256).hexdigest()
        )
        proc = self.run_cli(
            *self.apply_args(candidato, "--dry-run", "--token", str(assinado)),
            env={"NX_RING_HITL_KEY": "segredo"},
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_falha_de_build_vm_nao_escreve(self):
        proc = self.run_cli(*self.apply_args(self.patch(), "--simulate-fail", "build_vm"))
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)
        self.assertFalse(self.managed.exists())
        self.assertFalse((self.state / "armed.json").exists())

    def test_falha_de_switch_restaura_bytes(self):
        self.managed.write_text("# geração anterior\n", encoding="utf-8")
        anterior = self.managed.read_bytes()
        token = self.token(nx.digest_of(CONFORME))
        proc = self.run_cli(
            *self.apply_args(
                self.patch(),
                "--token",
                str(token),
                "--allow-unsigned-hitl",
                "--simulate-fail",
                "switch",
            )
        )
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["rolled_back"])
        self.assertEqual(self.managed.read_bytes(), anterior)
        self.assertFalse((self.state / "armed.json").exists())

    # ------------------------------------------------------------ guard
    @unittest.skipIf(nx.which("nixos-rebuild"), "host com nix: apply real, não simulado")
    def test_guard_com_score_baixo_desfaz(self):
        self.managed.write_text("# geração anterior\n", encoding="utf-8")
        anterior = self.managed.read_bytes()
        token = self.token(nx.digest_of(CONFORME))
        proc = self.run_cli(
            *self.apply_args(self.patch(), "--token", str(token), "--allow-unsigned-hitl")
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotEqual(self.managed.read_bytes(), anterior)

        proc = self.run_cli(
            "guard", "--check", "--state-dir", str(self.state), "--managed", str(self.managed),
            "--score", "10",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["mode"], "rolled_back")
        self.assertEqual(self.managed.read_bytes(), anterior)
        self.assertIn("guard_rollback", [e["stage"] for e in self.transcript()])

    @unittest.skipIf(nx.which("nixos-rebuild"), "host com nix: apply real, não simulado")
    def test_guard_saudavel_mantem_patch(self):
        frame = self.tmp / "aether_s0.bin"
        frame.write_bytes(s0_frame())
        token = self.token(nx.digest_of(CONFORME))
        proc = self.run_cli(
            *self.apply_args(self.patch(), "--token", str(token), "--allow-unsigned-hitl")
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        instalado = self.managed.read_bytes()

        proc = self.run_cli(
            "guard", "--check", "--state-dir", str(self.state), "--managed", str(self.managed),
            "--score", "90",
            env={"AETHER_S0_PATH": str(frame)},
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        saida = json.loads(proc.stdout)
        self.assertEqual(saida["mode"], "armed")
        self.assertEqual(saida["tick"], 7)
        self.assertEqual(self.managed.read_bytes(), instalado)

    def test_guard_sem_armar_e_idle(self):
        proc = self.run_cli("guard", "--check", "--state-dir", str(self.state))
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout)["mode"], "idle")

    def test_s0_invalido_rebaixa_o_guard(self):
        frame = self.tmp / "s0_ruim.bin"
        frame.write_bytes(b"AES0" + b"\x00" * 76)  # CRC zerado: frame inválido
        self.assertIsNone(nx.read_s0(frame))
        frame.write_bytes(s0_frame(contradictions=4))
        self.assertEqual(nx.read_s0(frame)["contradictions"], 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
