"""Tests for behavior insights, gaming overuse alerts, date briefs, and site open counts."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from agent.sqlite_store import SQLiteActivityStore
from backend.app import create_app
from backend.config import LocalAPIConfig
from intelligence.rag_assistant import extract_date_from_query


class TestInsightsDateQueriesAndSiteCounts(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "flowback.db"
        self.token = "phase11-token"
        self.headers = {"X-FlowBack-Token": self.token}
        self.client = TestClient(create_app(LocalAPIConfig(db_path=self.db_path, api_token=self.token)))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_extract_date_from_natural_queries(self) -> None:
        ref = datetime(2026, 12, 31, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(extract_date_from_query("What did I do on 30 December?", ref), "2026-12-30")
        self.assertEqual(extract_date_from_query("Summary for December 30, 2026", ref), "2026-12-30")
        self.assertEqual(extract_date_from_query("What did I do yesterday?", ref), "2026-12-30")
        self.assertEqual(extract_date_from_query("What did I do today?", ref), "2026-12-31")

    def test_excessive_gaming_alert_and_where_you_left_off(self) -> None:
        with SQLiteActivityStore(self.db_path) as store:
            sid = store.start_session("win-1", "2026-12-30T14:00:00+00:00", primary_project="Gaming")
            game_id = store.upsert_app("valorant.exe", "VALORANT", "gaming", False)
            code_id = store.upsert_app("Code.exe", "VS Code", "development", False)

            store.record_activity_event(
                session_id=sid,
                app_id=game_id,
                app_name="valorant.exe",
                exe_name="valorant.exe",
                window_title="VALORANT",
                project_path=None,
                started_at="2026-12-30T14:00:00+00:00",
                ended_at="2026-12-30T21:00:00+00:00",
                duration_seconds=25200.0,  # 7.0 hours
                idle_seconds=0.0,
                is_active=True,
                is_measured=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            store.record_activity_event(
                session_id=sid,
                app_id=code_id,
                app_name="Code.exe",
                exe_name="Code.exe",
                window_title="app.py - FlowBack - Visual Studio Code",
                project_path="FlowBack",
                started_at="2026-12-30T21:05:00+00:00",
                ended_at="2026-12-30T21:35:00+00:00",
                duration_seconds=1800.0,
                idle_seconds=0.0,
                is_active=True,
                is_measured=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            store.update_session_progress(sid, "2026-12-30T21:35:00+00:00", 27000.0, 0.0, "FlowBack")

        r = self.client.get("/api/v1/ml/insights", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["dominant_category"], "gaming")
        self.assertEqual(body["usage_alerts"][0]["type"], "excessive_gaming")
        self.assertEqual(body["usage_alerts"][0]["severity"], "high")
        self.assertEqual(body["usage_alerts"][0]["hours"], 7.0)
        self.assertEqual(body["where_you_left_off"]["last_app"], "Code.exe")

    def test_youtube_open_count_and_30_december_summary(self) -> None:
        with SQLiteActivityStore(self.db_path) as store:
            sid = store.start_session("win-1", "2026-12-30T09:00:00+00:00", primary_project="FlowBack")
            store.record_activity_event(
                session_id=sid,
                app_id=None,
                app_name="Code.exe",
                exe_name="Code.exe",
                window_title="rag_assistant.py - FlowBack",
                project_path="FlowBack",
                started_at="2026-12-30T09:00:00+00:00",
                ended_at="2026-12-30T09:20:00+00:00",
                duration_seconds=1200.0,
                idle_seconds=0.0,
                is_active=True,
                is_measured=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            store.update_session_progress(sid, "2026-12-30T09:20:00+00:00", 1200.0, 0.0, "FlowBack")
            store._conn.execute(
                """
                INSERT INTO browser_visits (session_id, browser, domain, title, url, visited_at)
                VALUES (?, 'chrome', 'youtube.com', 'FastAPI Tutorial - YouTube', 'https://www.youtube.com/watch?v=1', '2026-12-30T09:25:00+00:00'),
                       (?, 'chrome', 'youtube.com', 'Tauri v2 Guide - YouTube', 'https://www.youtube.com/watch?v=2', '2026-12-30T11:10:00+00:00')
                """,
                (sid, sid),
            )
            store._conn.commit()

        r_yt = self.client.post(
            "/api/v1/assistant/ask",
            headers=self.headers,
            json={"query": "How many times did I open YouTube?"},
        )
        self.assertEqual(r_yt.status_code, 200)
        yt_body = r_yt.json()
        self.assertEqual(yt_body["mode"], "sql")
        self.assertEqual(yt_body["metrics"]["browser_visits"], 2)

        r_dec30 = self.client.post(
            "/api/v1/assistant/ask",
            headers=self.headers,
            json={"query": "What did I do on 30 December 2026?"},
        )
        self.assertEqual(r_dec30.status_code, 200)
        dec_body = r_dec30.json()
        self.assertEqual(dec_body["status"], "ok")
        self.assertIn("youtube.com", dec_body["websites"])
        self.assertIn("FlowBack", dec_body["answer"])

        r_empty = self.client.post(
            "/api/v1/assistant/ask",
            headers=self.headers,
            json={"query": "What did I do on 15 January 2026?"},
        )
        self.assertEqual(r_empty.json()["status"], "insufficient_evidence")

    def test_daily_analysis_chrome_alias_and_safe_open_resource(self) -> None:
        with SQLiteActivityStore(self.db_path) as store:
            sid = store.start_session("win-1", "2025-12-30T10:00:00+00:00", primary_project="Research")
            chrome_id = store.upsert_app("chrome.exe", "Google Chrome", "browser", False)
            game_id = store.upsert_app("valorant.exe", "VALORANT", "gaming", False)
            store.record_activity_event(
                session_id=sid,
                app_id=chrome_id,
                app_name="chrome.exe",
                exe_name="chrome.exe",
                window_title="Docs - Google Chrome",
                project_path="Research",
                started_at="2025-12-30T10:00:00+00:00",
                ended_at="2025-12-30T10:30:00+00:00",
                duration_seconds=1800.0,
                idle_seconds=0.0,
                is_active=True,
                is_measured=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            store.record_activity_event(
                session_id=sid,
                app_id=game_id,
                app_name="valorant.exe",
                exe_name="valorant.exe",
                window_title="VALORANT",
                project_path=None,
                started_at="2025-12-30T14:00:00+00:00",
                ended_at="2025-12-30T21:00:00+00:00",
                duration_seconds=25200.0,  # 7h gaming
                idle_seconds=0.0,
                is_active=True,
                is_measured=True,
                platform="win32",
                source_mode="windows_pywin32",
            )

        r_daily = self.client.get("/api/v1/ml/daily-analysis?date=2025-12-30", headers=self.headers)
        self.assertEqual(r_daily.status_code, 200)
        d_body = r_daily.json()
        self.assertEqual(d_body["distinct_apps"], 2)
        self.assertEqual(len(d_body["hourly_seconds"]), 24)
        self.assertEqual(d_body["suggestions"][0]["severity"], "high")
        self.assertIn("gaming", d_body["suggestions"][0]["message"].lower())

        r_chrome = self.client.post(
            "/api/v1/assistant/ask",
            headers=self.headers,
            json={"query": "On 30 December 2025 how many times I opened Google Chrome?"},
        )
        self.assertEqual(r_chrome.status_code, 200)
        c_body = r_chrome.json()
        self.assertEqual(c_body["status"], "ok")
        self.assertEqual(c_body["metrics"]["activity_events"], 1)
        self.assertEqual(len(c_body["details"]), 1)

        # Safe opener must block javascript: URLs and .exe scripts
        self.assertEqual(
            self.client.post(
                "/api/v1/open-resource",
                headers=self.headers,
                json={"resource_type": "url", "target": "javascript:alert(1)"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/open-resource",
                headers=self.headers,
                json={"resource_type": "path", "target": r"C:\Windows\System32\cmd.exe"},
            ).status_code,
            400,
        )

    def test_assistant_gemini_key_config_never_leaks_secret(self) -> None:
        r0 = self.client.get("/api/v1/assistant/config", headers=self.headers)
        self.assertEqual(r0.status_code, 200)
        self.assertFalse(r0.json()["has_gemini_key"])

        r_save = self.client.post(
            "/api/v1/assistant/config",
            headers=self.headers,
            json={"gemini_api_key": "fake-test-key-never-leak"},
        )
        self.assertEqual(r_save.status_code, 200)
        self.assertTrue(r_save.json()["has_gemini_key"])

        r1 = self.client.get("/api/v1/assistant/config", headers=self.headers)
        self.assertTrue(r1.json()["has_gemini_key"])
        self.assertNotIn("fake-test-key-never-leak", r1.text)

    def test_cloud_ai_proxy_auth_and_local_cloud_config(self) -> None:
        import os
        from unittest.mock import patch
        from cloud.app import create_cloud_app
        from cloud.auth import AuthenticatedUser
        from cloud.store import InMemoryCloudRepository

        cloud_app = create_cloud_app(
            repo=InMemoryCloudRepository(),
            verifier=lambda tok: AuthenticatedUser(user_id="u1", access_token=tok),
        )
        cloud_client = TestClient(cloud_app)

        # Requires Bearer JWT when AI_PROXY_REQUIRE_AUTH is default ('true')
        self.assertEqual(
            cloud_client.post("/api/v1/ai/parse-intent", json={"query": "Chrome"}).status_code,
            401,
        )

        class _FakeResp:
            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": '{"intent": "count_app_or_site", "target": "chrome", "date": "2025-12-30"}'}
                                ]
                            }
                        }
                    ]
                }

        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-server-secret"}), patch(
            "cloud.app.httpx.post", return_value=_FakeResp()
        ):
            r_ok = cloud_client.post(
                "/api/v1/ai/parse-intent",
                headers={"Authorization": "Bearer user-jwt"},
                json={"query": "How many time I use Chrome on 30 Dec 2025", "today": "2026-12-31"},
            )
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.json()["parsed"]["target"], "chrome")

        r_cfg = self.client.post(
            "/api/v1/cloud/config",
            headers=self.headers,
            json={"cloud_api_url": "https://flowback.example.com", "access_token": "jwt-123"},
        )
        self.assertEqual(r_cfg.status_code, 200)
        self.assertTrue(r_cfg.json()["saved"])


if __name__ == "__main__":
    unittest.main()
