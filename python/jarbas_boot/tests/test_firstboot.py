import _bootstrap  # noqa: F401

import tempfile
import unittest
from pathlib import Path

from jarbas_boot.firstboot import ensure_openjarvis_home, main, openjarvis_is_configured, persist_networkmanager
from jarbas_boot.hw import canonical_signature_payload, compute_hw_signature
from jarbas_boot.state import (
    BootDecision,
    BootMode,
    BootState,
    decide_boot,
    ensure_layout,
    load_state,
    save_state_atomic,
    write_marker,
)


class TestState(unittest.TestCase):
    def test_save_load_atomic_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "jarbas" / "state.json"
            state = BootState(mode="live", provisioned=True, hw_signature="abc", nix_profile="cuda")
            save_state_atomic(path, state)
            loaded = load_state(path)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertTrue(loaded.provisioned)
            self.assertEqual(loaded.hw_signature, "abc")
            self.assertEqual(loaded.nix_profile, "cuda")

    def test_ensure_layout_creates_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "jarbas"
            ensure_layout(root)
            self.assertTrue((root / "markers").is_dir())
            self.assertTrue((root / "networkmanager" / "system-connections").is_dir())
            self.assertTrue((root / "openjarvis").is_dir())


class TestDecision(unittest.TestCase):
    def test_no_persist_is_degraded(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "nope"
            d = decide_boot(persist_root=missing, current_hw_signature="sig", mode=BootMode.LIVE)
            self.assertEqual(d, BootDecision.DEGRADED_NO_PERSIST)

    def test_first_boot_without_state(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d = decide_boot(persist_root=root, current_hw_signature="sig", mode=BootMode.LIVE)
            self.assertEqual(d, BootDecision.FIRST_BOOT)

    def test_resume_same_hw(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jarbas = root / "jarbas"
            ensure_layout(jarbas)
            state = BootState(mode="live", provisioned=True, hw_signature="same")
            save_state_atomic(jarbas / "state.json", state)
            write_marker(jarbas / "markers", "provisioned.ok")
            d = decide_boot(persist_root=root, current_hw_signature="same", mode=BootMode.LIVE)
            self.assertEqual(d, BootDecision.RESUME_SAME_HW)

    def test_different_hw_preserves_data_branch(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jarbas = root / "jarbas"
            ensure_layout(jarbas)
            state = BootState(mode="live", provisioned=True, hw_signature="old")
            save_state_atomic(jarbas / "state.json", state)
            write_marker(jarbas / "markers", "provisioned.ok")
            d = decide_boot(persist_root=root, current_hw_signature="new", mode=BootMode.LIVE)
            self.assertEqual(d, BootDecision.RESUME_DIFFERENT_HW)

    def test_unprovisioned_marker_means_first_boot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jarbas = root / "jarbas"
            ensure_layout(jarbas)
            state = BootState(mode="live", provisioned=True, hw_signature="same")
            save_state_atomic(jarbas / "state.json", state)
            # sem marker provisioned.ok
            d = decide_boot(persist_root=root, current_hw_signature="same", mode=BootMode.LIVE)
            self.assertEqual(d, BootDecision.FIRST_BOOT)


class TestHwSignature(unittest.TestCase):
    def test_signature_stable_for_same_payload(self):
        report = {
            "arch": "x86_64",
            "boot_mode": "uefi",
            "cpu": {"model": "X", "logical_cores": 8},
            "mem_total_gib": 16,
            "dmi": {"product_name": "Test"},
            "gpus": [{"vendor": "10de", "device": "1234", "class": "0300"}],
        }
        a = compute_hw_signature(report)
        b = compute_hw_signature(dict(report))
        self.assertEqual(a, b)
        self.assertEqual(len(a), 64)

    def test_volatile_fields_ignored(self):
        base = {
            "arch": "x86_64",
            "boot_mode": "uefi",
            "cpu": {"model": "X", "logical_cores": 8},
            "mem_total_gib": 16,
            "dmi": {"product_name": "Test"},
            "gpus": [],
        }
        a = compute_hw_signature({**base, "kernel": "6.1", "collected_at": "now"})
        b = compute_hw_signature({**base, "kernel": "6.2", "collected_at": "later"})
        self.assertEqual(a, b)
        payload = canonical_signature_payload({**base, "kernel": "6.1"})
        self.assertNotIn("kernel", payload)


class TestOpenJarvisGate(unittest.TestCase):
    def test_seed_and_detect_configured(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            seed_cfg = Path(td) / "config.toml"
            seed_soul = Path(td) / "SOUL.md"
            seed_cfg.write_text("[intelligence]\ntemperature = 0.3\n", encoding="utf-8")
            seed_soul.write_text("# soul\n", encoding="utf-8")
            status = ensure_openjarvis_home(
                openjarvis_home=home, seed_config=seed_cfg, seed_soul=seed_soul, log_path=None
            )
            self.assertTrue(status["config_present"])
            self.assertTrue(status["soul_present"])
            self.assertTrue(openjarvis_is_configured(home))

    def test_incomplete_not_configured(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            home.mkdir()
            (home / "config.toml").write_text("", encoding="utf-8")
            self.assertFalse(openjarvis_is_configured(home))


class TestNetworkManager(unittest.TestCase):
    def test_persist_and_restore_nm_connections(self):
        with tempfile.TemporaryDirectory() as td:
            persist = Path(td) / "persist"
            nm = Path(td) / "nm"
            nm.mkdir(parents=True)
            (nm / "wifi.nmconnection").write_text("[connection]\nid=wifi\n", encoding="utf-8")
            r = persist_networkmanager(persist_root=persist, nm_system_connections=nm, log_path=None)
            self.assertEqual(r["saved"], 1)
            (nm / "wifi.nmconnection").unlink()
            r2 = persist_networkmanager(persist_root=persist, nm_system_connections=nm, log_path=None)
            self.assertEqual(r2["restored"], 1)
            self.assertTrue((nm / "wifi.nmconnection").exists())


class TestCLI(unittest.TestCase):
    def test_first_boot_creates_state_and_markers(self):
        with tempfile.TemporaryDirectory() as td:
            persist = Path(td) / "persist"
            persist.mkdir()
            home = Path(td) / "home"
            seed_cfg = Path(td) / "config.toml"
            seed_soul = Path(td) / "SOUL.md"
            seed_cfg.write_text("[intelligence]\ntemperature=0.3\n", encoding="utf-8")
            seed_soul.write_text("# soul\n", encoding="utf-8")
            nm = Path(td) / "nm"
            nm.mkdir()
            rc = main(
                [
                    "--persist-root", str(persist),
                    "--mode", "live",
                    "--openjarvis-home", str(home),
                    "--nm-system-connections", str(nm),
                    "--seed-config", str(seed_cfg),
                    "--seed-soul", str(seed_soul),
                ]
            )
            self.assertEqual(rc, 0)
            state = load_state(persist / "jarbas" / "state.json")
            self.assertIsNotNone(state)
            assert state is not None
            self.assertTrue(state.provisioned)
            self.assertTrue(state.openjarvis_configured)
            self.assertEqual(state.last_decision, "FIRST_BOOT")
            self.assertTrue((persist / "jarbas" / "markers" / "provisioned.ok").exists())

    def test_second_boot_same_hw_resumes(self):
        with tempfile.TemporaryDirectory() as td:
            persist = Path(td) / "persist"
            persist.mkdir()
            home = Path(td) / "home"
            seed_cfg = Path(td) / "config.toml"
            seed_soul = Path(td) / "SOUL.md"
            seed_cfg.write_text("[intelligence]\ntemperature=0.3\n", encoding="utf-8")
            seed_soul.write_text("# soul\n", encoding="utf-8")
            nm = Path(td) / "nm"
            nm.mkdir()
            args = [
                "--persist-root", str(persist), "--mode", "live",
                "--openjarvis-home", str(home), "--nm-system-connections", str(nm),
                "--seed-config", str(seed_cfg), "--seed-soul", str(seed_soul),
            ]
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 0)
            state = load_state(persist / "jarbas" / "state.json")
            assert state is not None
            self.assertEqual(state.last_decision, "RESUME_SAME_HW")

    def test_degraded_without_persist(self):
        with tempfile.TemporaryDirectory() as td:
            persist = Path(td) / "missing"
            home = Path(td) / "home"
            nm = Path(td) / "nm"
            nm.mkdir()
            seed_cfg = Path(td) / "config.toml"
            seed_soul = Path(td) / "SOUL.md"
            seed_cfg.write_text("[intelligence]\ntemperature=0.3\n", encoding="utf-8")
            seed_soul.write_text("# soul\n", encoding="utf-8")
            rc = main(
                [
                    "--persist-root", str(persist), "--mode", "live",
                    "--openjarvis-home", str(home), "--nm-system-connections", str(nm),
                    "--seed-config", str(seed_cfg), "--seed-soul", str(seed_soul),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertFalse((persist / "jarbas" / "state.json").exists())
            self.assertTrue((home / "config.toml").exists())


if __name__ == "__main__":
    unittest.main()
