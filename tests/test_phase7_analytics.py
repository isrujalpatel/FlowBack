"""Tests for FlowBack Phase 7: Analytics, filters, measured vs estimated, and CSV export."""

from __future__ import annotations

import csv
import io
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from agent.sqlite_store import SQLiteActivityStore
from backend.app import create_app
from backend.config import LocalAPIConfig


class TestAnalyticsAndCSV(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "flowback.db"
        self.token = "phase7-token"
        self.headers = {"X-FlowBack-Token": self.token}
        self._seed()
        self.client = TestClient(create_app(LocalAPIConfig(db_path=self.db_path, api_token=self.token)))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _seed(self) -> None:
        with SQLiteActivityStore(self.db_path) as store:
            sid = store.start_session("dev-1", "2026-12-28T09:00:00+00:00", primary_project="FlowBack")
            code_id = store.upsert_app("Code.exe", "VS Code", "development", False)
            chrome_id = store.upsert_app("chrome.exe", "Chrome", "browser", False)

            store.record_activity_event(
                session_id=sid,
                app_id=code_id,
                app_name="Code.exe",
                exe_name="Code.exe",
                window_title="app.py - FlowBack",
                project_path="FlowBack",
                started_at="2026-12-28T09:00:00+00:00",
                ended_at="2026-12-28T09:05:00+00:00",
                duration_seconds=300.0,
                idle_seconds=0.0,
                is_active=True,
                is_measured=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            store.record_activity_event(
                session_id=sid,
                app_id=chrome_id,
                app_name="chrome.exe",
                exe_name="chrome.exe",
                window_title="Docs - Chrome",
                project_path="Docs",
                started_at="2026-12-29T10:00:00+00:00",
                ended_at="2026-12-29T10:02:00+00:00",
                duration_seconds=120.0,
                idle_seconds=120.0,
                is_active=False,
                is_measured=False,  # explicitly estimated
                platform="win32",
                source_mode="windows_pywin32",
            )

    def test_daily_weekly_monthly_and_measured_vs_estimated(self) -> None:
        r_daily = self.client.get("/api/v1/analytics/report?granularity=daily", headers=self.headers)
        self.assertEqual(r_daily.status_code, 200)
        body = r_daily.json()
        self.assertEqual(body["measurement_breakdown"]["measured_seconds"], 300.0)
        self.assertEqual(body["measurement_breakdown"]["estimated_seconds"], 120.0)
        self.assertEqual(len(body["series"]), 2)

        r_weekly = self.client.get("/api/v1/analytics/report?granularity=weekly", headers=self.headers)
        self.assertEqual(len(r_weekly.json()["series"]), 1)

        r_monthly = self.client.get("/api/v1/analytics/report?granularity=monthly", headers=self.headers)
        self.assertEqual(r_monthly.json()["series"][0]["period"], "2026-12")

    def test_filters_and_csv_export(self) -> None:
        r_cat = self.client.get(
            "/api/v1/analytics/apps?category=development&start_date=2026-12-28&end_date=2026-12-28",
            headers=self.headers,
        )
        self.assertEqual(r_cat.status_code, 200)
        apps = r_cat.json()["apps"]
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["app_name"], "Code.exe")

        r_proj = self.client.get("/api/v1/analytics/projects?project=FlowBack", headers=self.headers)
        self.assertEqual(r_proj.json()["projects"][0]["active_seconds"], 300.0)

        r_csv = self.client.get("/api/v1/analytics/export.csv?granularity=daily", headers=self.headers)
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("text/csv", r_csv.headers["content-type"])
        rows = list(csv.reader(io.StringIO(r_csv.text)))
        self.assertEqual(rows[0][0], "period")
        self.assertEqual(len(rows), 3)  # header + 2 days


if __name__ == "__main__":
    unittest.main()
