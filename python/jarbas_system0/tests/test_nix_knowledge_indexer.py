"""Testes do indexador options.json → nsgdb + módulos do repo (Engrenagem 1)."""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarbas_system0.nix_knowledge_indexer import (
    index_modules,
    index_options_json,
    locate_options_json,
    option_domain,
    option_text,
    promote_verified,
    recall_context,
    stats,
)
from jarbas_system0.nix_memory import (
    AUTHORITY_DOCS,
    AUTHORITY_VERIFIED,
    JsonlNixMemory,
)

SAMPLE_OPTIONS = {
    "services.nosd.enable": {
        "type": "boolean",
        "default": False,
        "description": "Habilita o daemon do organismo (nosd) no hospedeiro.",
    },
    "hardware.firmware": {
        "type": "list of package",
        "default": {"_type": "literalExpression", "text": "[ ]"},
        "description": ["Blobs de firmware.", "Segundo parágrafo irrelevante."],
    },
    "boot.kernelModules": {
        "type": "list of string",
        "default": [],
        "description": "Módulos de kernel carregados no boot.",
    },
}

SAMPLE_MODULE = """\
# Módulo canônico do anel NX.1 — único consumidor privilegiado.
{ config, lib, ... }:
{
  options.jarbas.cortexRing.models = lib.mkOption {
    type = lib.types.listOf lib.types.str;
    default = [];
  };
  environment.systemPackages = with pkgs; [ hello ];
}
"""


class OptionsIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nix_indexer_")
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.db = self.tmp / "memory.jsonl"
        self.backend = JsonlNixMemory(self.db)

    def test_option_text_is_compact_and_correct(self) -> None:
        text = option_text("services.nosd.enable", SAMPLE_OPTIONS["services.nosd.enable"])
        self.assertIn("services.nosd.enable : boolean", text)
        self.assertIn("(default: false)", text)
        self.assertIn("habilita o daemon", text.lower())

    def test_option_text_handles_list_description_and_literal_expression(self) -> None:
        text = option_text("hardware.firmware", SAMPLE_OPTIONS["hardware.firmware"])
        self.assertIn("hardware.firmware : list of package", text)
        self.assertIn("(default: [ ])", text)
        self.assertIn("blobs de firmware", text.lower())

    def test_option_domain_is_first_segment(self) -> None:
        self.assertEqual(option_domain("services.nosd.enable"), "services")
        self.assertEqual(option_domain("Boot.weird"), "boot")

    def test_index_options_json_records_keys_and_entities(self) -> None:
        path = self.tmp / "options.json"
        path.write_text(json.dumps(SAMPLE_OPTIONS), encoding="utf-8")
        indexed, total = index_options_json(self.backend, path)
        self.assertEqual((indexed, total), (3, 3))
        hits = self.backend.recall("nosd enable", ["nix-option"], k=10)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["key"], "nix-option/services.nosd.enable")
        self.assertIn("domain/services", hits[0]["entities"])
        self.assertIn("opt/services.nosd", hits[0]["entities"])
        self.assertEqual(hits[0]["authority"], AUTHORITY_DOCS)
        # re-indexar supersede: não duplica
        index_options_json(self.backend, path)
        self.assertEqual(stats(self.backend)["nix-option"], 3)

    def test_rejects_non_object_options_json(self) -> None:
        path = self.tmp / "bad.json"
        path.write_text("[]", encoding="utf-8")
        with self.assertRaises(ValueError):
            index_options_json(self.backend, path)


class LocateOptionsTests(unittest.TestCase):
    def test_explicit_path_wins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "options.json"
            path.write_text("{}", encoding="utf-8")
            self.assertEqual(locate_options_json(path), path)

    def test_env_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env-options.json"
            path.write_text("{}", encoding="utf-8")
            with mock.patch.dict(
                "os.environ", {"JARBAS_NIX_OPTIONS_JSON": str(path)}
            ):
                self.assertEqual(locate_options_json(None), path)

    def test_missing_everywhere_returns_none(self) -> None:
        # sem env e sem os paths default (host não-NixOS) → None é válido
        from jarbas_system0.nix_knowledge_indexer import DEFAULT_OPTIONS_PATHS

        with mock.patch(
            "jarbas_system0.nix_knowledge_indexer.DEFAULT_OPTIONS_PATHS",
            (Path("/definitivamente/inexistente/options.json"),),
        ):
            self.assertIsNone(locate_options_json(None))


class ModuleIndexTests(unittest.TestCase):
    def test_index_modules_extracts_declared_attrs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ai-managed.nix").write_text(SAMPLE_MODULE, encoding="utf-8")
            backend = JsonlNixMemory(Path(tmp) / "memory.jsonl")
            indexed = index_modules(backend, root)
            self.assertEqual(indexed, 1)
            hits = backend.recall("systemPackages", ["nix-module"], k=5)
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["key"], "nix-module/ai-managed")
            self.assertIn("module/ai-managed", hits[0]["entities"])
            self.assertIn("domain/environment", hits[0]["entities"])
            self.assertIn("declares:", hits[0]["text"])
            self.assertIn("environment.systemPackages", hits[0]["text"])


class RecallContextTests(unittest.TestCase):
    def test_context_merges_sections_and_antipatterns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = JsonlNixMemory(Path(tmp) / "memory.jsonl")
            backend.remember(
                "nix-option/boot.kernelModules",
                "boot.kernelModules : list of string — módulos carregados no boot",
                ["nix-option", "domain/boot"],
            )
            backend.remember(
                "nix-recipe/gpu-nvidia",
                "receita gpu-nvidia: kernelModules=[nvidia]",
                ["nix-recipe", "device/gpu-nvidia"],
            )
            backend.remember(
                "nix-antipattern/abcd",
                "antipattern syntax p/ gpu: nix-instantiate --parse failed: unexpected }",
                ["nix-antipattern", "error/syntax"],
            )
            context = recall_context(backend, "gpu nvidia kernelModules", k=5)
            self.assertIn("boot.kernelModules", context)
            self.assertIn("gpu-nvidia", context)
            self.assertIn("anti-patterns conhecidos:", context)
            self.assertIn("[docs]", context)

    def test_empty_backend_yields_placeholder_in_loop_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = JsonlNixMemory(Path(tmp) / "memory.jsonl")
            # recall_context cru devolve vazio; o placeholder é do loop
            self.assertEqual(recall_context(backend, "qualquer coisa"), "")
            from jarbas_system0.nix_self_repair_loop import NixSelfRepairLoop

            loop = NixSelfRepairLoop(backend, synthesize=lambda r: "")
            self.assertIn("nenhum conhecimento indexado", loop.build_context("x"))

    def test_domain_filter_restricts_options(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = JsonlNixMemory(Path(tmp) / "memory.jsonl")
            backend.remember(
                "nix-option/services.nosd.enable",
                "services.nosd.enable : boolean",
                ["nix-option", "domain/services"],
            )
            backend.remember(
                "nix-option/boot.kernelModules",
                "boot.kernelModules : list of string",
                ["nix-option", "domain/boot"],
            )
            context = recall_context(backend, "kernelModules", domains=["boot"])
            self.assertNotIn("services.nosd.enable", context)
            self.assertIn("boot.kernelModules", context)


class PromoteVerifiedTests(unittest.TestCase):
    def test_promotion_sets_authority_200(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = JsonlNixMemory(Path(tmp) / "memory.jsonl")
            backend.remember("nix-patch/abcd", "patch staged", ["nix-patch"])
            self.assertTrue(promote_verified(backend, "nix-patch/abcd"))
            hits = backend.recall("patch", ["nix-patch"], k=5)
            self.assertEqual(hits[0]["authority"], AUTHORITY_VERIFIED)


if __name__ == "__main__":
    unittest.main()
