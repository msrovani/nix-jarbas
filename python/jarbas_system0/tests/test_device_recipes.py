"""Testes da semente DeviceRecipe (detecção de hardware → proposta Nix)."""

from __future__ import annotations

import _bootstrap  # noqa: F401  (sys.path da raiz do repo)

import json
import tempfile
import unittest
from pathlib import Path

from jarbas_system0.device_recipes import (
    RECIPE_PROPOSALS,
    detect,
    detect_gpus,
    detect_usb_serial,
    merge_proposals,
    proposal_json,
    seed_recipes,
)
from jarbas_system0.nix_knowledge_indexer import recall_context
from jarbas_system0.nix_memory import JsonlNixMemory
from jarbas_system0.nix_ring_gate import parse_proposal_json, render_proposal, validate_nix_text


def _sys_tree(tmp: Path, vendors: list[str]) -> Path:
    """Monta uma árvore /sys falsa com vendors de DRM."""
    for index, vendor in enumerate(vendors):
        dev = tmp / "class" / "drm" / f"card{index}" / "device"
        dev.mkdir(parents=True, exist_ok=True)
        (dev / "vendor").write_text(vendor + "\n", encoding="utf-8")
    return tmp


class GpuDetectionTests(unittest.TestCase):
    def test_detects_nvidia_amd_intel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _sys_tree(Path(tmp), ["0x10de", "0x1002", "0x8086"])
            self.assertEqual(
                detect_gpus(root), ["gpu-nvidia", "gpu-amd", "gpu-intel"]
            )

    def test_deduplicates_same_vendor_cards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _sys_tree(Path(tmp), ["0x10de", "0x10de"])
            self.assertEqual(detect_gpus(root), ["gpu-nvidia"])

    def test_unknown_vendor_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _sys_tree(Path(tmp), ["0x1234"])
            self.assertEqual(detect_gpus(root), [])

    def test_missing_sys_root_returns_empty(self) -> None:
        self.assertEqual(detect_gpus("/definitivamente/inexistente"), [])


class UsbSerialDetectionTests(unittest.TestCase):
    def _device(self, root: Path, name: str, vid: str, pid: str) -> None:
        dev = root / "bus" / "usb" / "devices" / name
        dev.mkdir(parents=True, exist_ok=True)
        (dev / "idVendor").write_text(vid + "\n", encoding="utf-8")
        (dev / "idProduct").write_text(pid + "\n", encoding="utf-8")

    def test_detects_known_adapters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._device(root, "1-1", "0403", "6001")      # FTDI (qualquer pid)
            self._device(root, "1-2", "10c4", "ea60")      # CP210x
            self._device(root, "1-3", "1a86", "7523")      # CH341
            self.assertEqual(
                detect_usb_serial(root), ["usb-ftdi", "usb-cp210x", "usb-ch341"]
            )

    def test_pid_must_match_when_not_wildcard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._device(root, "1-1", "10c4", "beef")  # não é ea60
            self.assertEqual(detect_usb_serial(root), [])

    def test_missing_sys_root_returns_empty(self) -> None:
        self.assertEqual(detect_usb_serial("/definitivamente/inexistente"), [])


class RecipeProposalTests(unittest.TestCase):
    def test_nvidia_recipe_produces_gate_valid_proposal(self) -> None:
        text = proposal_json(["gpu-nvidia"])
        assert text is not None
        spec = parse_proposal_json(text)  # não levanta
        self.assertEqual(
            spec and spec.get("kernelModules"), ["nvidia", "nvidia_uvm"]
        )
        self.assertIn("linuxPackages.nvidia_x11", spec.get("packages", []))
        # o gate renderiza e valida limpo (sem nix-instantiate no host dev)
        nix = render_proposal(spec)
        validation = validate_nix_text(nix, parse_cmd=None)
        self.assertTrue(validation.ok, validation.errors)

    def test_merge_deduplicates_and_sorts(self) -> None:
        merged = merge_proposals(["gpu-nvidia", "gpu-nvidia", "usb-ch341"])
        self.assertEqual(merged["kernelModules"], ["ch341", "nvidia", "nvidia_uvm"])
        self.assertEqual(merged["packages"], ["linuxPackages.nvidia_x11"])
        self.assertEqual(merged["firmware"], [])

    def test_unknown_signature_merges_to_empty(self) -> None:
        merged = merge_proposals(["device-aliens"])
        self.assertFalse(any(merged.values()))
        self.assertIsNone(proposal_json(["device-aliens"]))

    def test_all_seeded_recipes_are_gate_valid(self) -> None:
        for signature, recipe in RECIPE_PROPOSALS.items():
            if not any(recipe.values()):
                continue
            merged = merge_proposals([signature])
            spec = {
                key: merged[key]
                for key in ("packages", "kernelModules", "firmware")
            }
            nix = render_proposal(spec)
            validation = validate_nix_text(nix, parse_cmd=None)
            self.assertTrue(
                validation.ok, f"{signature}: {validation.errors}"
            )


class SeedRecallTests(unittest.TestCase):
    def test_seed_makes_recipes_recallable_without_llm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = JsonlNixMemory(Path(tmp) / "memory.jsonl")
            seeded = seed_recipes(backend)
            self.assertEqual(seeded, len(RECIPE_PROPOSALS))
            hits = backend.recall("nvidia", ["nix-recipe"], k=5)
            self.assertTrue(hits)
            self.assertIn("gpu-nvidia", hits[0]["key"])
            self.assertIn("device/gpu-nvidia", hits[0]["entities"])
            # o contexto de síntese puxa a receita sem gastar tokens de LLM
            context = recall_context(backend, "GPU NVIDIA conectada", k=5)
            self.assertIn("gpu-nvidia", context)

    def test_end_to_end_detect_then_proposal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _sys_tree(Path(tmp), ["0x10de"])
            signatures = detect(root)
            self.assertEqual(signatures, ["gpu-nvidia"])
            text = proposal_json(signatures)
            assert text is not None
            spec = json.loads(text)
            self.assertIn("nvidia", spec["kernelModules"])


if __name__ == "__main__":
    unittest.main()
