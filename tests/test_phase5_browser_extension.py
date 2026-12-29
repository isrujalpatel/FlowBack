"""Tests for FlowBack Phase 5: Chrome/Edge MV3 extension & browser_tabs API."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from agent.privacy import REDACTED_TITLE
from agent.snapshots import SnapshotManager
from agent.sqlite_store import SQLiteActivityStore
from backend.app import create_app
from backend.config import LocalAPIConfig


class TestBrowserExtensionSync(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "flowback.db"
        self.token = "phase5-token"
        self.headers = {"X-FlowBack-Token": self.token}
        self.client = TestClient(create_app(LocalAPIConfig(db_path=self.db_path, api_token=self.token)))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_manifest_v3_permissions_and_loopback_only(self) -> None:
        manifest_path = Path(__file__).resolve().parent.parent / "extension" / "manifest.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(data["manifest_version"], 3)
        self.assertEqual(set(data["permissions"]), {"tabs", "storage", "alarms"})
        self.assertEqual(data["host_permissions"], ["http://127.0.0.1:8000/*"])

    def test_browser_tabs_filters_incognito_unsafe_urls_and_redacts_titles(self) -> None:
        res = self.client.post(
            "/api/v1/browser/tabs",
            headers=self.headers,
            json={
                "browser": "chrome",
                "tabs": [
                    {"title": "FlowBack Docs", "url": "https://example.com/docs", "incognito": False, "active": True},
                    {"title": "Enter your password - Login", "url": "https://example.com/auth", "incognito": False, "active": False},
                    {"title": "Secret", "url": "https://private.example.com", "incognito": True, "active": False},
                    {"title": "Settings", "url": "chrome://settings", "incognito": False, "active": False},
                    {"title": "XSS", "url": "javascript:alert(1)", "incognito": False, "active": False},
                ],
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["stored_count"], 2)
        self.assertEqual(body["skipped_count"], 3)

        got = self.client.get("/api/v1/browser/tabs", headers=self.headers).json()
        self.assertEqual(got["count"], 2)
        self.assertEqual(got["tabs"][0]["url"], "https://example.com/docs")
        self.assertEqual(got["tabs"][1]["title"], REDACTED_TITLE)
        self.assertEqual(got["tabs"][1]["is_redacted"], 1)

        # Snapshot automatically picks up stored browser tabs
        with SQLiteActivityStore(self.db_path) as store:
            snap = SnapshotManager.capture_from_session(store, trigger_type="manual")
            self.assertEqual(len(snap["payload"]["browser_tabs"]), 2)


if __name__ == "__main__":
    unittest.main()
