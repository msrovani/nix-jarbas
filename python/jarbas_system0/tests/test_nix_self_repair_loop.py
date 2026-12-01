"""Testes do NixSelfRepairLoop (Engrenagem 2) — auto-correção + memória."""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarbas_system0.device_recipes import seed_recipes
from jarbas_system0.nix_knowledge_indexer import recall_context
from jarbas_system0.nix_memory import (
    AUTHORITY_DOCS,
    AUTHORITY_VERIFIED,
    JsonlNixMemory,
)
from jarbas_system0.nix_ring_gate import NixRingGate
from jarbas_system0.nix_self_repair_loop import (
    DEFAULT_MAX_ATTEMPTS,
    RepairResult,
    SynthesisRequest,
    allowlist_description,
    run_eval_cmd,
    NixSelfRepairLoop,
)

# Formato do template do gate: módulo Nix com braces + uma atribuição por
# linha (o extrator linear do gate é linha-a-linha). Comentários marcadores
# (# SYNTAX_BROKEN_MARKER / # EVAL_FAIL_MARKER) cruzam o gate intactos e
# acionam os fakes de parse/eval — o gate só os ignora na allowlist.
VALID_NIX = "{ environment.systemPackages = [ pkgs.hello ]; }\n"
DENIED_NIX = "{ services.openssh.enable = true; }\n"
SYNTAX_BROKEN = "{ environment.systemPackages = [ pkgs.hello }\n# SYNTAX_BROKEN_MARKER\n"
EVAL_FAIL = "{ environment.systemPackages = [ pkgs.hello ]; }\n# EVAL_FAIL_MARKER\n"


def _gate(tmp: Path) -> NixRingGate:
    return NixRingGate(
        data_dir=tmp / "nosd",
        managed_path=tmp / "etc" / "ai-managed.nix",
        parse_cmd=None,  # sem nix-instantiate no host de dev
    )


class FakeSynthesizer:
    """Slot Coder falso: devolve o candidato N-ésimo da fila."""

    def __init__(self, candidates: list[str]) -> None:
        self.candidates = list(candidates)
        self.requests: list[SynthesisRequest] = []

    def __call__(self, request: SynthesisRequest) -> str:
        self.requests.append(request)
        if not self.candidates:
            raise RuntimeError("fila vazia")
        return self.candidates.pop(0)


class AllowlistDescriptionTests(unittest.TestCase):
    def test_describes_allowed_and_denied(self) -> None:
        lines = allowlist_description()
        self.assertTrue(any("environment.systemPackages" in l for l in lines))
        self.assertTrue(any("services.nosd.*" in l for l in lines))
        self.assertTrue(any("boot.loader.*" in l for l in lines))


class RunEvalCmdTests(unittest.TestCase):
    def test_placeholder_substitution(self) -> None:
        ok, err = run_eval_cmd(
            [sys.executable, "-c", "import sys; sys.exit(0)", "{candidate}"],
            "/tmp/fake.nix",
        )
        self.assertTrue(ok)
        self.assertEqual(err, "")

    def test_failing_command_returns_stderr_tail(self) -> None:
        ok, err = run_eval_cmd(
            [
                sys.executable,
                "-c",
                "import sys; print('erro-x'); sys.exit(1)",
            ],
            "/tmp/fake.nix",
        )
        self.assertFalse(ok)
        self.assertIn("erro-x", err)

    def test_placeholder_without_match_appends_path(self) -> None:
        # contrato: sem placeholder, o path do candidato é anexado ao argv
        argv = [sys.executable, "-c", "import sys;print(sys.argv[1])", "{candidate}"]
        ok, err = run_eval_cmd(argv, "/tmp/o/arquivo.nix")
        self.assertTrue(ok)
        self.assertEqual(err, "")

    def test_empty_cmd_is_noop(self) -> None:
        ok, err = run_eval_cmd([], "/tmp/x.nix")
        self.assertTrue(ok)


class RepairLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nix_repair_")
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.backend = JsonlNixMemory(self.tmp / "memory.jsonl")
        self.gate = self._gate()
        self.fake_nix_instantiate()
        seed_recipes(self.backend)
        self.backend.remember(
            "nix-option/environment.systemPackages",
            "environment.systemPackages : list of package",
            ["nix-option", "domain/environment"],
        )

    def _gate(self) -> NixRingGate:
        return NixRingGate(
            data_dir=self.tmp / "nosd",
            managed_path=self.tmp / "etc" / "ai-managed.nix",
            parse_cmd="nix-instantiate",  # fake binário no PATH (abaixo)
        )

    def fake_nix_instantiate(self) -> None:
        """Binário falso de parse: passa, ou falha com FAKE_NIX_PARSE_FAIL=1."""
        self._bin = self.tmp / "bin"
        self._bin.mkdir(exist_ok=True)
        if os.name == "nt":
            exe = self._bin / "nix-instantiate.bat"
            exe.write_text(
                "@echo off\r\n"
                'findstr /C:"SYNTAX_BROKEN_MARKER" >nul 2>&1 && (\r\n'
                "  echo nix-instantiate --parse failed: unexpected brace\r\n"
                "  exit /b 1\r\n"
                ")\r\n"
                "exit /b 0\r\n",
                encoding="utf-8",
            )
        else:
            exe = self._bin / "nix-instantiate"
            exe.write_text(
                "#!/bin/sh\n"
                'if grep -q "SYNTAX_BROKEN_MARKER"; then\n'
                '  echo "nix-instantiate --parse failed: unexpected brace"\n'
                "  exit 1\n"
                "fi\n"
                "exit 0\n",
                encoding="utf-8",
            )
            exe.chmod(0o755)
        patcher = mock.patch.dict(
            os.environ, {"PATH": str(self._bin) + os.pathsep + os.environ.get("PATH", "")}
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def loop(self, synth, **kw) -> NixSelfRepairLoop:
        return NixSelfRepairLoop(
            self.backend, gate=self.gate, synthesize=synth, **kw
        )

    def test_first_attempt_success_stages_and_records_patch(self) -> None:
        synth = FakeSynthesizer([VALID_NIX])
        result = self.loop(synth).repair("instalar hello no hospedeiro")
        self.assertIsInstance(result, RepairResult)
        self.assertTrue(result.ok)
        self.assertEqual(result.attempts, 1)
        self.assertTrue(result.patch_recorded)
        self.assertFalse(result.anti_pattern_recorded)
        self.assertIsNotNone(result.stage)
        staged = Path(result.stage.staging_path)
        self.assertEqual(
            staged.read_text(encoding="utf-8"), VALID_NIX
        )
        hits = self.backend.recall("hello", ["nix-patch"], k=5)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["key"], f"nix-patch/{result.stage.staging_digest[:16]}")
        self.assertEqual(hits[0]["authority"], AUTHORITY_DOCS)
        self.assertIn("verify-required", hits[0]["text"])

    def test_feedback_carries_previous_error_to_synthesizer(self) -> None:
        synth = FakeSynthesizer([DENIED_NIX, VALID_NIX])
        result = self.loop(synth).repair("instalar hello")
        self.assertTrue(result.ok)
        self.assertEqual(result.attempts, 2)
        first = synth.requests[1]
        self.assertIn("denied path: services.openssh", first.feedback)
        self.assertEqual(first.attempt, 2)

    def test_syntax_error_feedback(self) -> None:
        synth = FakeSynthesizer([SYNTAX_BROKEN, VALID_NIX])
        result = self.loop(synth).repair("instalar hello")
        self.assertTrue(result.ok)
        self.assertIn("nix-instantiate --parse failed", synth.requests[1].feedback)

    def test_exhausted_attempts_record_antipattern(self) -> None:
        synth = FakeSynthesizer([DENIED_NIX, DENIED_NIX, DENIED_NIX])
        result = self.loop(synth).repair("abrir porta ssh")
        self.assertFalse(result.ok)
        self.assertEqual(result.attempts, DEFAULT_MAX_ATTEMPTS)
        self.assertTrue(result.anti_pattern_recorded)
        hits = self.backend.recall("openssh", ["nix-antipattern"], k=5)
        self.assertEqual(len(hits), 1)
        self.assertIn("candidato_sha256=", hits[0]["text"])
        self.assertIn("error/allowlist", hits[0]["entities"])

    def test_synthesizer_exception_becomes_feedback_not_crash(self) -> None:
        synth = FakeSynthesizer([])  # fila vazia → levanta sempre
        result = self.loop(synth).repair("preciso de algo")
        self.assertFalse(result.ok)
        self.assertTrue(result.anti_pattern_recorded)
        self.assertIn("synthesizer raised", result.history[-1].error)

    def test_context_includes_recall_and_allowlist(self) -> None:
        synth = FakeSynthesizer([VALID_NIX])
        loop = self.loop(synth)
        context = loop.build_context("adicionar hello ao environment.systemPackages")
        self.assertIn("allowlist do ai-managed.nix:", context)
        self.assertIn("environment.systemPackages : list of package", context)
        # receita de hardware só entra quando o estímulo casa (teste de
        # acoplamento receita↔recall está em test_device_recipes.py)

    def test_eval_cmd_failure_triggers_retry(self) -> None:
        # eval quebra só no candidato marcado (tentativa 1); a 2ª passa.
        eval_cmd = [
            sys.executable,
            "-c",
            "import sys; data=open(sys.argv[1],encoding='utf-8').read();"
            " print('eval quebrou') if 'EVAL_FAIL_MARKER' in data else None;"
            " sys.exit(1 if 'EVAL_FAIL_MARKER' in data else 0)",
            "{candidate}",
        ]
        synth = FakeSynthesizer([EVAL_FAIL, VALID_NIX])
        result = self.loop(synth, eval_cmd=eval_cmd).repair("instalar hello")
        self.assertTrue(result.ok)
        self.assertEqual(result.attempts, 2)
        self.assertIn("eval quebrou", synth.requests[1].feedback)

    def test_eval_cmd_success_on_first_try(self) -> None:
        synth = FakeSynthesizer([VALID_NIX])
        loop = self.loop(
            synth,
            eval_cmd=[
                sys.executable,
                "-c",
                "import sys; data=open(sys.argv[1],'rb').read(); sys.exit(0)",
                "{candidate}",
            ],
        )
        result = loop.repair("instalar hello")
        self.assertTrue(result.ok)
        self.assertEqual(result.attempts, 1)

    def test_staging_never_arms_ring(self) -> None:
        with mock.patch.dict(os.environ, {"NOSD_NIX_RING": "1"}):
            self.gate.apply_request_path.parent.mkdir(parents=True, exist_ok=True)
            if self.gate.apply_request_path.exists():
                self.gate.apply_request_path.unlink()
            synth = FakeSynthesizer([VALID_NIX])
            result = self.loop(synth).repair("instalar hello")
            self.assertTrue(result.ok)
            # o loop stageia com arm_ring=False: request file nunca sai daqui
            self.assertFalse(self.gate.apply_request_path.exists())

    def test_missing_synthesizer_raises(self) -> None:
        loop = NixSelfRepairLoop(self.backend, gate=self.gate)
        with self.assertRaises(ValueError):
            loop.repair("qualquer")


class MemoryPromotionTests(unittest.TestCase):
    def test_mark_verified_promotes_patch_to_200(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            backend = JsonlNixMemory(tmp / "memory.jsonl")
            gate = _gate(tmp)
            loop = NixSelfRepairLoop(
                backend, gate=gate, synthesize=lambda r: VALID_NIX
            )
            result = loop.repair("instalar hello")
            self.assertTrue(result.ok)
            self.assertTrue(loop.mark_verified(result.stage.staging_digest))
            hits = backend.recall("hello", ["nix-patch"], k=5)
            self.assertEqual(hits[0]["authority"], AUTHORITY_VERIFIED)

    def test_record_negative_links_rollback_to_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            backend = JsonlNixMemory(tmp / "memory.jsonl")
            loop = NixSelfRepairLoop(
                backend, gate=_gate(tmp), synthesize=lambda r: VALID_NIX
            )
            key = loop.record_negative(
                "tuning de kernel",
                "boot.kernelModules = [ xyz ];",
                "rollback pós-switch: NOSD_SCORE caiu para 40",
            )
            self.assertIn("nix-antipattern/", key)
            hits = backend.recall("rollback", ["nix-antipattern"], k=5)
            self.assertTrue(hits)
            self.assertIn("rollback pós-switch", hits[0]["text"])


class CliTests(unittest.TestCase):
    def test_cli_run_and_promote_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            db = tmp / "memory.jsonl"
            # sintetizador fake via stdin/stdout (o mesmo contrato do Coder)
            synth_py = tmp / "synth.py"
            synth_py.write_text(
                "import sys, json\nrequest = json.load(sys.stdin)\n"
                "if request['attempt'] == 1:\n"
                "    print('{ services.openssh.enable = true; }')\n"
                "else:\n"
                "    print('{ environment.systemPackages = [ pkgs.hello ]; }')\n",
                encoding="utf-8",
            )
            from jarbas_system0.nix_self_repair_loop import cli

            env_cmd = f'"{sys.executable}" "{synth_py}"'
            with mock.patch.dict(
                os.environ, {"NOSD_DATA_DIR": str(tmp / "nosd")}
            ):
                code = cli(
                    [
                        "--memory-db",
                        str(db),
                        "--json",
                        "run",
                        "--need",
                        "instalar hello",
                        "--synth-cmd",
                        env_cmd,
                        "--attempts",
                        "2",
                    ]
                )
            self.assertEqual(code, 0)
            staged = tmp / "nosd" / "staging-ai-managed.nix"
            self.assertTrue(staged.is_file())
            self.assertIn("pkgs.hello", staged.read_text(encoding="utf-8"))
            backend = JsonlNixMemory(db)
            # a 1ª tentativa falhou na allowlist, mas a 2ª passou: sem
            # anti-pattern (memória negativa é só para falha final do laço)
            anti = backend.recall("openssh", ["nix-antipattern"], k=5)
            self.assertEqual(len(anti), 0)
            patch = backend.recall("hello", ["nix-patch"], k=5)
            self.assertEqual(len(patch), 1)
            digest = patch[0]["key"].split("/")[1]
            code = cli(
                ["--memory-db", str(db), "--json", "promote", "--staging-digest", digest]
            )
            self.assertEqual(code, 0)
            # instância nova: o journal é re-carregado (latest-by-key vence)
            promoted = JsonlNixMemory(db).recall("hello", ["nix-patch"], k=5)
            self.assertEqual(promoted[0]["authority"], AUTHORITY_VERIFIED)

    def test_cli_record_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.jsonl"
            from jarbas_system0.nix_self_repair_loop import cli

            code = cli(
                [
                    "--memory-db",
                    str(db),
                    "--json",
                    "record-rollback",
                    "--need",
                    "tuning sched_ext",
                    "--staging-digest",
                    "ab" * 32,
                    "--reason",
                    "NOSD_SCORE caiu",
                ]
            )
            self.assertEqual(code, 0)
            backend = JsonlNixMemory(db)
            hits = backend.recall("NOSD_SCORE", ["nix-antipattern"], k=5)
            self.assertEqual(len(hits), 1)


if __name__ == "__main__":
    unittest.main()
