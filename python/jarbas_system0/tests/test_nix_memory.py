"""Testes da memória Nix (Engrenagem 1) — JSONL fallback + contrato nsgdb.

Roda com::

    python -m unittest discover -s python/jarbas_system0/tests -v
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarbas_system0.nix_memory import (
    AUTHORITY_DOCS,
    AUTHORITY_VERIFIED,
    JsonlNixMemory,
    NsgdbNixMemory,
    default_backend,
    format_hits,
)


class JsonlNixMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="nix_memory_")
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.db = self.tmp / "memory.jsonl"

    def store(self) -> JsonlNixMemory:
        return JsonlNixMemory(self.db)

    def test_remember_and_lexical_recall(self) -> None:
        backend = self.store()
        self.assertTrue(
            backend.remember(
                "nix-option/services.nosd.enable",
                "services.nosd.enable : boolean (default: false) — habilita o organismo",
                ["nix-option", "domain/services"],
            )
        )
        self.assertTrue(
            backend.remember(
                "nix-option/hardware.firmware",
                "hardware.firmware : list of package — firmware blobs do hospedeiro",
                ["nix-option", "domain/hardware"],
            )
        )
        hits = backend.recall("nosd enable", ["nix-option"], k=5)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["key"], "nix-option/services.nosd.enable")
        self.assertEqual(hits[0]["authority"], AUTHORITY_DOCS)

    def test_entity_filter_excludes_other_domains(self) -> None:
        backend = self.store()
        backend.remember("a", "services.nosd.enable boolean", ["nix-option", "domain/services"])
        backend.remember("b", "boot.kernelModules list", ["nix-option", "domain/boot"])
        hits = backend.recall("", ["domain/services"], k=10)
        self.assertEqual([h["key"] for h in hits], ["a"])

    def test_same_key_supersedes_and_latest_wins(self) -> None:
        backend = self.store()
        backend.remember("nix-recipe/gpu-amd", "receita v1", ["nix-recipe"])
        backend.remember("nix-recipe/gpu-amd", "receita v2 revisada", ["nix-recipe"])
        hits = backend.recall("receita", ["nix-recipe"], k=10)
        self.assertEqual(len(hits), 1)
        self.assertIn("v2", hits[0]["text"])
        # o journal mantém o histórico (append-only, nada é destruído)
        lines = [json.loads(l) for l in self.db.read_text(encoding="utf-8").splitlines()]
        versions = sorted(r["version"] for r in lines if r["key"] == "nix-recipe/gpu-amd")
        self.assertEqual(versions, [1, 2])

    def test_set_authority_promotes_latest_version(self) -> None:
        backend = self.store()
        backend.remember("nix-patch/abcd", "patch staged", ["nix-patch"])
        self.assertFalse(backend.set_authority("nix-patch/nao-existe", AUTHORITY_VERIFIED))
        self.assertTrue(backend.set_authority("nix-patch/abcd", AUTHORITY_VERIFIED))
        hits = backend.recall("patch", ["nix-patch"], k=5)
        self.assertEqual(hits[0]["authority"], AUTHORITY_VERIFIED)
        self.assertEqual(format_hits(hits)[0:10], "[VERIFIED]")

    def test_rejects_empty_key_or_text(self) -> None:
        backend = self.store()
        self.assertFalse(backend.remember("", "texto", []))
        self.assertFalse(backend.remember("k", "", []))

    def test_malformed_journal_lines_are_skipped(self) -> None:
        self.db.parent.mkdir(parents=True, exist_ok=True)
        self.db.write_text(
            "não é json\n"
            + json.dumps({"key": "ok", "text": "registro bom", "entities": ["x"]})
            + "\n",
            encoding="utf-8",
        )
        backend = JsonlNixMemory(self.db)
        self.assertEqual(len(backend.recall("registro", k=5)), 1)


class NsgdbNixMemoryTests(unittest.TestCase):
    """Contrato contra a sessão MCP real (fake aqui, binário no organismo)."""

    def _fake_session(self) -> mock.MagicMock:
        session = mock.MagicMock()
        session.scope = "jarbas"
        session.call.side_effect = None
        return session

    def test_remember_uses_layer3_key_and_fixes_authority(self) -> None:
        session = self._fake_session()
        session.call.return_value = {"results": [{"storage_key": "md/L3/nix-option/x"}]}
        backend = NsgdbNixMemory(session_factory=lambda: session, scope="jarbas")
        ok = backend.remember(
            "nix-option/x", "texto", ["nix-option", "domain/services"]
        )
        self.assertTrue(ok)
        call = session.call.call_args
        self.assertEqual(call.args[0], "remember")
        args = call.args[1]
        self.assertEqual(args["key"], "nix-option/x")
        self.assertEqual(args["layer"], "L3")
        self.assertEqual(args["author"], "system")
        self.assertEqual(args["scope"], "jarbas")
        session.curate.assert_called_once_with(
            "set_authority", key="md/L3/nix-option/x", authority=AUTHORITY_DOCS
        )

    def test_remember_without_storage_key_falls_back_to_key_path(self) -> None:
        session = self._fake_session()
        session.call.return_value = {}
        backend = NsgdbNixMemory(session_factory=lambda: session)
        backend.remember("nix-recipe/gpu-amd", "texto", ["nix-recipe"])
        session.curate.assert_called_once_with(
            "set_authority", key="md/L3/nix-recipe/gpu-amd", authority=AUTHORITY_DOCS
        )

    def test_recall_filters_by_entities_from_provenance(self) -> None:
        session = self._fake_session()
        session.call.return_value = {
            "hits": [
                {
                    "key": "md/L3/nix-option/a",
                    "text": "services.nosd.enable",
                    "authority": 96,
                    "provenance": {"entities": ["nix-option", "domain/services"]},
                },
                {
                    "key": "md/L3/trace-meta/z",
                    "text": "trace alheio",
                    "authority": 0,
                    "provenance": {"entities": ["trace"]},
                },
            ]
        }
        backend = NsgdbNixMemory(session_factory=lambda: session)
        hits = backend.recall("nosd", ["nix-option"], k=5)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["entities"], ["nix-option", "domain/services"])

    def test_set_authority_swallows_failure(self) -> None:
        session = self._fake_session()
        session.curate.side_effect = RuntimeError("nsgdb down")
        backend = NsgdbNixMemory(session_factory=lambda: session)
        self.assertFalse(backend.set_authority("md/L3/x", 200))


class DefaultBackendTests(unittest.TestCase):
    def test_env_points_backend_at_explicit_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "os.environ", {"JARBAS_NIX_MEMORY_DB": str(Path(tmp) / "db.jsonl")}
        ):
            backend = default_backend()
            self.assertIsInstance(backend, JsonlNixMemory)
            backend.remember("k", "texto", ["e"])
            self.assertTrue((Path(tmp) / "db.jsonl").is_file())


if __name__ == "__main__":
    unittest.main()
