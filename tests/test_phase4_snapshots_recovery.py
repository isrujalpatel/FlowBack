"""Tests for FlowBack Phase 4: Workspace snapshots and supported recovery."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple

from fastapi.testclient import TestClient

from agent.recovery import RecoveryManager
from agent.snapshots import SnapshotManager
from agent.sqlite_store import SQLiteActivityStore
from backend.app import create_app
from backend.config import LocalAPIConfig


class TestSnapshotsAndRecovery(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "flowback.db"
        self.proj_dir = self.tmp_dir / "MyProject"
        self.proj_dir.mkdir(parents=True, exist_ok=True)
        self.token = "phase4-token"
        self.headers = {"X-FlowBack-Token": self.token}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _seed_session(self) -> str:
        with SQLiteActivityStore(self.db_path) as store:
            sid = store.start_session("dev-1", "2026-12-29T12:00:00+00:00", primary_project="MyProject")
            store.record_activity_event(
                session_id=sid,
                app_id=None,
                app_name="Code.exe",
                exe_name="Code.exe",
                window_title="main.py - MyProject - Visual Studio Code",
                project_path=str(self.proj_dir),
                started_at="2026-12-29T12:00:00+00:00",
                ended_at="2026-12-29T12:00:05+00:00",
                duration_seconds=5.0,
                idle_seconds=0.0,
                is_active=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            store.record_activity_event(
                session_id=sid,
                app_id=None,
                app_name="windowsterminal.exe",
                exe_name="windowsterminal.exe",
                window_title="Windows PowerShell",
                project_path=str(self.proj_dir),
                started_at="2026-12-29T12:00:06+00:00",
                ended_at="2026-12-29T12:00:10+00:00",
                duration_seconds=4.0,
                idle_seconds=0.0,
                is_active=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            return sid

    def test_snapshot_preview_confirmation_and_partial_report(self) -> None:
        sid = self._seed_session()
        launched: List[Tuple[str, str]] = []

        def fake_launcher(rtype: str, target: str) -> None:
            if rtype == "terminal":
                raise RuntimeError("Simulated terminal launch error")
            launched.append((rtype, target))

        with SQLiteActivityStore(self.db_path) as store:
            snap = SnapshotManager.capture_from_session(
                store,
                session_id=sid,
                trigger_type="periodic",
                label="Before lunch",
                browser_tabs=[
                    {"title": "FastAPI", "url": "https://fastapi.tiangolo.com"},
                    {"title": "Unsafe", "url": "javascript:alert(1)"},
                ],
            )
            preview = RecoveryManager.build_preview(snap)
            self.assertTrue(preview["requires_confirmation"])
            self.assertEqual(preview["restorable_count"], 3)  # vscode + terminal + https tab
            self.assertEqual(preview["unrestorable_count"], 1)  # javascript: tab blocked
            self.assertTrue(len(preview["unrestorable_notes"]) >= 3)

            with self.assertRaises(PermissionError):
                RecoveryManager.execute_restore(store, snap, confirmed=False, launcher=fake_launcher)

            report = RecoveryManager.execute_restore(store, snap, confirmed=True, launcher=fake_launcher)
            self.assertEqual(report["status"], "partial")
            self.assertEqual(report["progress_pct"], 100)
            self.assertEqual(len(report["succeeded"]), 2)
            self.assertEqual(len(report["failed"]), 1)
            self.assertEqual(len(report["unrestorable"]), 1)
            self.assertIn(("vscode", str(self.proj_dir)), launched)
            self.assertIn(("browser_tab", "https://fastapi.tiangolo.com"), launched)

            logs = RecoveryManager.list_restore_logs(store)
            self.assertEqual(len(logs), 1)
            self.assertEqual(logs[0]["status"], "partial")

    def test_api_snapshot_preview_and_confirmation_gate(self) -> None:
        sid = self._seed_session()
        app = create_app(LocalAPIConfig(db_path=self.db_path, api_token=self.token))
        client = TestClient(app)

        r_create = client.post(
            "/api/v1/snapshots",
            json={"session_id": sid, "trigger_type": "manual", "label": "Checkpoint"},
            headers=self.headers,
        )
        self.assertEqual(r_create.status_code, 200)
        snap_id = r_create.json()["snapshot"]["id"]

        r_list = client.get("/api/v1/snapshots", headers=self.headers)
        self.assertEqual(r_list.json()["count"], 1)

        r_prev = client.get(f"/api/v1/snapshots/{snap_id}/preview", headers=self.headers)
        self.assertEqual(r_prev.status_code, 200)
        self.assertTrue(r_prev.json()["requires_confirmation"])

        # Must reject unconfirmed restore
        r_reject = client.post(
            f"/api/v1/snapshots/{snap_id}/restore",
            json={"confirmed": False},
            headers=self.headers,
        )
        self.assertEqual(r_reject.status_code, 400)


if __name__ == "__main__":
    unittest.main()
