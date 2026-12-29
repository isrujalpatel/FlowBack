"""Tests for FlowBack Phase 8: ML Engine (data-insufficient state, training, versioning, prediction)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from agent.snapshots import SnapshotManager
from agent.sqlite_store import SQLiteActivityStore
from backend.app import create_app
from backend.config import LocalAPIConfig
from intelligence.ml_engine import MIN_TRAINING_EVENTS, MLEngine


class TestMLEngine(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "flowback.db"
        self.models_dir = self.tmp_dir / "models"
        self.token = "phase8-token"
        self.headers = {"X-FlowBack-Token": self.token}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _seed_events(self, count: int) -> str:
        apps = ["Code.exe", "chrome.exe", "windowsterminal.exe"]
        base = datetime(2026, 12, 28, 9, 0, 0, tzinfo=timezone.utc)
        with SQLiteActivityStore(self.db_path) as store:
            sid = store.start_session("dev-1", base.isoformat(), primary_project="FlowBack")
            for i in range(count):
                t_start = base + timedelta(minutes=i * 5)
                t_end = t_start + timedelta(minutes=2)
                app_name = apps[i % len(apps)]
                store.record_activity_event(
                    session_id=sid,
                    app_id=None,
                    app_name=app_name,
                    exe_name=app_name,
                    window_title=f"Work {i} - FlowBack",
                    project_path="FlowBack",
                    started_at=t_start.isoformat(),
                    ended_at=t_end.isoformat(),
                    duration_seconds=120.0 + (i % 4) * 30.0,
                    idle_seconds=float(i % 10),
                    is_active=True,
                    is_measured=True,
                    platform="win32",
                    source_mode="windows_pywin32",
                )
            SnapshotManager.capture_from_session(store, session_id=sid, trigger_type="manual", label="FlowBack Setup")
            return sid

    def test_data_insufficient_state_never_fabricates(self) -> None:
        self._seed_events(5)
        engine = MLEngine(models_dir=self.models_dir)
        with SQLiteActivityStore(self.db_path) as store:
            res_train = engine.train(store)
            self.assertEqual(res_train["status"], "data_insufficient")
            self.assertFalse(res_train["trained"])

            res_pred = engine.predict(store, hour=9, weekday=0, current_app="Code.exe")
            self.assertEqual(res_pred["status"], "data_insufficient")

    def test_train_versioning_and_prediction_via_api(self) -> None:
        self._seed_events(MIN_TRAINING_EVENTS + 12)
        client = TestClient(create_app(LocalAPIConfig(db_path=self.db_path, api_token=self.token)))

        r_train = client.post("/api/v1/ml/train", headers=self.headers)
        self.assertEqual(r_train.status_code, 200)
        train_body = r_train.json()
        self.assertTrue(train_body["trained"])
        self.assertEqual(train_body["metrics"]["split_strategy"], "chronological_80_20")
        self.assertTrue(Path(train_body["artifact_path"]).exists())

        r_status = client.get("/api/v1/ml/status", headers=self.headers)
        self.assertTrue(r_status.json()["readiness"]["ready"])
        self.assertIsNotNone(r_status.json()["active_model"])

        r_pred = client.post(
            "/api/v1/ml/predict",
            headers=self.headers,
            json={
                "hour": 10,
                "weekday": 1,
                "current_app": "Code.exe",
                "prev_app": "windowsterminal.exe",
                "project_ctx": "FlowBack",
                "idle_seconds": 2.0,
            },
        )
        self.assertEqual(r_pred.status_code, 200)
        pred = r_pred.json()
        self.assertEqual(pred["status"], "ok")
        self.assertIn("confidence", pred["next_app"])
        self.assertTrue(pred["duration_forecast"]["is_estimate"])
        self.assertIn("is_unusual", pred["anomaly_detection"])
        self.assertIsNotNone(pred["recommended_workspace"])


if __name__ == "__main__":
    unittest.main()
