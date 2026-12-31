"""Validation tests for FlowBack Phase 10 packaging, persistent token, & consent UX."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import LocalAPIConfig

ROOT = Path(__file__).resolve().parent.parent


class TestPhase10Packaging(unittest.TestCase):
    def test_tauri_config_and_capabilities_valid_json(self) -> None:
        tauri_cfg = json.loads((ROOT / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
        self.assertEqual(tauri_cfg["productName"], "FlowBack")
        self.assertIn("binaries/flowback-service", tauri_cfg["bundle"]["externalBin"])

        caps = json.loads((ROOT / "desktop" / "src-tauri" / "capabilities" / "default.json").read_text(encoding="utf-8"))
        self.assertEqual(caps["windows"], ["main"])

        main_rs = (ROOT / "desktop" / "src-tauri" / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertIn("get_local_token", main_rs)

    def test_inno_setup_autostart_is_opt_in_only(self) -> None:
        iss_text = (ROOT / "installer" / "FlowBackSetup.iss").read_text(encoding="utf-8")
        self.assertIn('Name: "autostart"', iss_text)
        self.assertIn("Flags: unchecked", iss_text)
        self.assertIn("flowback-service.exe", iss_text)

    def test_launcher_imports_cleanly(self) -> None:
        import logging
        import sys
        import installer.flowback_launcher as launcher

        orig_out, orig_err = sys.stdout, sys.stderr
        try:
            with tempfile.TemporaryDirectory() as tmp:
                sys.stdout = None  # type: ignore
                sys.stderr = None  # type: ignore
                fh = launcher._configure_stdio_and_logging(Path(tmp))
                self.assertIsNotNone(sys.stdout)
                self.assertIsNotNone(sys.stderr)
                for h in list(logging.getLogger().handlers):
                    h.close()
                    logging.getLogger().removeHandler(h)
                if fh is not None:
                    fh.close()
        finally:
            sys.stdout = orig_out
            sys.stderr = orig_err

    def test_app_and_extension_logos_exist(self) -> None:
        for rel in (
            "desktop/src-tauri/icons/icon.png",
            "desktop/src-tauri/icons/icon.ico",
            "extension/icons/icon16.png",
            "extension/icons/icon32.png",
            "extension/icons/icon48.png",
            "extension/icons/icon128.png",
        ):
            p = ROOT / rel
            self.assertTrue(p.exists() and p.stat().st_size > 0, f"Missing logo: {rel}")

    def test_persistent_token_and_consent_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "flowback.db"
            cfg1 = LocalAPIConfig(db_path=db_path)
            cfg2 = LocalAPIConfig(db_path=db_path)
            self.assertEqual(cfg1.api_token, cfg2.api_token)
            self.assertTrue((Path(tmp) / "local_token.txt").exists())

            client = TestClient(create_app(cfg1))
            headers = {"X-FlowBack-Token": cfg1.api_token}

            s0 = client.get("/api/v1/agent/status", headers=headers).json()
            self.assertFalse(s0["consent_given"])
            self.assertFalse(s0["paused"])

            self.assertTrue(
                client.post("/api/v1/agent/consent", headers=headers, json={"consent_given": True}).json()["consent_given"]
            )
            self.assertTrue(
                client.post("/api/v1/agent/pause", headers=headers, json={"paused": True}).json()["paused"]
            )
            prefs = client.put(
                "/api/v1/agent/preferences",
                headers=headers,
                json={"capture_interval_seconds": 3.5, "excluded_apps": ["1password.exe"]},
            ).json()
            self.assertEqual(prefs["capture_interval_seconds"], 3.5)

            s1 = client.get("/api/v1/agent/status", headers=headers).json()
            self.assertTrue(s1["consent_given"])
            self.assertTrue(s1["paused"])
            self.assertEqual(s1["excluded_apps"], ["1password.exe"])


if __name__ == "__main__":
    unittest.main()
