"""Automated tests for FlowBack Phase 3 local FastAPI backend."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from agent.sqlite_store import SQLiteActivityStore
from backend.app import create_app
from backend.config import LocalAPIConfig


class TestLocalAPISecurityAndEndpoints(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "flowback.db"
        self.token = "test-local-token-123"
        self.cfg = LocalAPIConfig(host="127.0.0.1", port=8000, db_path=self.db_path, api_token=self.token)
        self.app = create_app(self.cfg)
        self.client = TestClient(self.app)
        self.headers = {"X-FlowBack-Token": self.token}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_refuses_non_loopback_host(self) -> None:
        with self.assertRaises(ValueError):
            LocalAPIConfig(host="0.0.0.0", db_path=self.db_path, api_token=self.token)

    def test_health_open_and_protected_requires_token(self) -> None:
        r_health = self.client.get("/health")
        self.assertEqual(r_health.status_code, 200)
        self.assertTrue(r_health.json()["loopback_only"])

        self.assertEqual(self.client.get("/api/v1/summary").status_code, 401)
        self.assertEqual(
            self.client.get("/api/v1/summary", headers={"X-FlowBack-Token": "wrong"}).status_code,
            401,
        )

    def test_cors_allows_localhost_and_blocks_unknown_origin(self) -> None:
        allowed = self.client.options(
            "/api/v1/summary",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(allowed.headers.get("access-control-allow-origin"), "http://localhost:5173")

        blocked = self.client.options(
            "/api/v1/summary",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertIsNone(blocked.headers.get("access-control-allow-origin"))

    def test_real_sqlite_data_endpoints_and_delete(self) -> None:
        with SQLiteActivityStore(self.db_path) as store:
            sid = store.start_session("dev-1", "2026-12-29T10:00:00+00:00", primary_project="FlowBack")
            app_id = store.upsert_app("Code.exe", "VS Code", "development", False)
            store.record_activity_event(
                session_id=sid,
                app_id=app_id,
                app_name="Code.exe",
                exe_name="Code.exe",
                window_title="app.py - FlowBack - Visual Studio Code",
                project_path="FlowBack",
                started_at="2026-12-29T10:00:00+00:00",
                ended_at="2026-12-29T10:00:10+00:00",
                duration_seconds=10.0,
                idle_seconds=1.0,
                is_active=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            store.update_session_progress(sid, "2026-12-29T10:00:10+00:00", 10.0, 0.0, "FlowBack")
            store.record_transition(sid, "Code.exe", "chrome.exe", "2026-12-29T10:00:11+00:00")

        r_sum = self.client.get("/api/v1/summary", headers=self.headers)
        self.assertEqual(r_sum.status_code, 200)
        body = r_sum.json()
        self.assertFalse(body["is_synthetic"])
        self.assertTrue(body["is_measured"])
        self.assertEqual(body["sessions"], 1)
        self.assertEqual(body["activity_events"], 1)
        self.assertEqual(body["active_seconds"], 10)

        r_apps = self.client.get("/api/v1/apps/usage", headers=self.headers)
        self.assertEqual(r_apps.json()["apps"][0]["app_name"], "Code.exe")

        r_proj = self.client.get("/api/v1/projects", headers=self.headers)
        self.assertEqual(r_proj.json()["projects"][0]["project_path"], "FlowBack")

        r_live = self.client.get("/api/v1/activity/live", headers=self.headers)
        self.assertEqual(r_live.json()["count"], 1)

        r_trans = self.client.get("/api/v1/transitions", headers=self.headers)
        self.assertEqual(r_trans.json()["count"], 1)

        # Settings round-trip
        self.assertEqual(
            self.client.put(
                "/api/v1/settings/paused",
                json={"value": True},
                headers=self.headers,
            ).status_code,
            200,
        )
        self.assertTrue(
            self.client.get("/api/v1/settings/paused", headers=self.headers).json()["value"]
        )

        # Demo overview is explicitly synthetic
        r_demo = self.client.get("/api/v1/demo/overview", headers=self.headers)
        self.assertEqual(r_demo.status_code, 200)
        self.assertTrue(r_demo.json()["is_synthetic"])

        # Delete history wipes real data
        self.assertEqual(self.client.delete("/api/v1/history", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/summary", headers=self.headers).json()["sessions"], 0)


if __name__ == "__main__":
    unittest.main()
