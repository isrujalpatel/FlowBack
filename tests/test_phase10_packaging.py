"""Validation tests for FlowBack Phase 10 packaging & Tauri configuration."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestPhase10Packaging(unittest.TestCase):
    def test_tauri_config_and_capabilities_valid_json(self) -> None:
        tauri_cfg = json.loads((ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
        self.assertEqual(tauri_cfg["productName"], "FlowBack")
        self.assertIn("binaries/flowback-service", tauri_cfg["bundle"]["externalBin"])

        caps = json.loads((ROOT / "desktop" / "src-tauri" / "capabilities" / "default.json").read_text(encoding="utf-8"))
        self.assertEqual(caps["windows"], ["main"])

    def test_inno_setup_autostart_is_opt_in_only(self) -> None:
        iss_text = (ROOT / "installer" / "FlowBackSetup.iss").read_text(encoding="utf-8")
        self.assertIn('Name: "autostart"', iss_text)
        self.assertIn("Flags: unchecked", iss_text)
        self.assertIn("flowback-service.exe", iss_text)

    def test_launcher_imports_cleanly(self) -> None:
        import installer.flowback_launcher  # noqa: F401


if __name__ == "__main__":
    unittest.main()
