"""Tests for FlowBack Phase 9: Hybrid SQL + RAG AI Workspace Assistant."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from agent.sqlite_store import SQLiteActivityStore
from backend.app import create_app
from backend.config import LocalAPIConfig
from intelligence.rag_assistant import WorkspaceRAGAssistant


class TestWorkspaceRAGAssistant(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "flowback.db"
        self.token = "phase9-token"
        self.headers = {"X-FlowBack-Token": self.token}
        self._seed()
        self.client = TestClient(create_app(LocalAPIConfig(db_path=self.db_path, api_token=self.token)))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _seed(self) -> None:
        with SQLiteActivityStore(self.db_path) as store:
            s1 = store.start_session("dev-1", "2026-12-28T09:00:00+00:00", primary_project="FlowBack")
            store.record_activity_event(
                session_id=s1,
                app_id=None,
                app_name="Code.exe",
                exe_name="Code.exe",
                window_title="recovery.py - Workspace Recovery - Visual Studio Code",
                project_path="FlowBack",
                started_at="2026-12-28T09:00:00+00:00",
                ended_at="2026-12-28T09:30:00+00:00",
                duration_seconds=1800.0,
                idle_seconds=0.0,
                is_active=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            store.update_session_progress(s1, "2026-12-28T09:30:00+00:00", 1800.0, 0.0, "FlowBack")

            s2 = store.start_session("dev-1", "2026-12-29T14:00:00+00:00", primary_project="Docs")
            store.record_activity_event(
                session_id=s2,
                app_id=None,
                app_name="chrome.exe",
                exe_name="chrome.exe",
                window_title="FastAPI Authentication Tutorial - Google Chrome",
                project_path="Docs",
                started_at="2026-12-29T14:00:00+00:00",
                ended_at="2026-12-29T14:15:00+00:00",
                duration_seconds=900.0,
                idle_seconds=0.0,
                is_active=True,
                platform="win32",
                source_mode="windows_pywin32",
            )
            store.update_session_progress(s2, "2026-12-29T14:15:00+00:00", 900.0, 0.0, "Docs")

    def test_numerical_question_routes_to_sql_with_sources(self) -> None:
        r = self.client.post(
            "/api/v1/assistant/ask",
            headers=self.headers,
            json={"query": "How many hours did I spend in total?"},
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["mode"], "sql")
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["metrics"]["active_seconds"], 2700)
        self.assertEqual(len(body["sources"]), 2)

    def test_semantic_question_retrieves_grounded_session_and_handles_missing_evidence(self) -> None:
        r_rag = self.client.post(
            "/api/v1/assistant/ask",
            headers=self.headers,
            json={"query": "When did I work on FastAPI authentication?"},
        )
        self.assertEqual(r_rag.status_code, 200)
        rag_body = r_rag.json()
        self.assertEqual(rag_body["mode"], "rag")
        self.assertEqual(rag_body["status"], "ok")
        self.assertEqual(rag_body["sources"][0]["primary_project"], "Docs")
        self.assertTrue(rag_body["sources"][0]["link"].startswith("/sessions/"))

        r_missing = self.client.post(
            "/api/v1/assistant/ask",
            headers=self.headers,
            json={"query": "When did I edit Kubernetes Helm charts?"},
        )
        self.assertEqual(r_missing.json()["status"], "insufficient_evidence")

    def test_index_endpoint(self) -> None:
        r = self.client.post("/api/v1/assistant/index", headers=self.headers)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["indexed_sessions"], 2)


if __name__ == "__main__":
    unittest.main()
