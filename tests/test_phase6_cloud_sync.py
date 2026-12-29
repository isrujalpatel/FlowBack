"""Tests for FlowBack Phase 6: Cloud Auth/RLS API and Offline-First Sync Queue."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient

from agent.sqlite_store import SQLiteActivityStore
from agent.sync_queue import OfflineSyncQueue
from cloud.app import create_cloud_app
from cloud.auth import AuthenticatedUser
from cloud.store import InMemoryCloudRepository


def _fake_verifier(token: str) -> AuthenticatedUser:
    if token == "valid-user-1":
        return AuthenticatedUser(user_id="user-1", email="u1@example.com", access_token=token)
    if token == "valid-user-2":
        return AuthenticatedUser(user_id="user-2", email="u2@example.com", access_token=token)
    raise ValueError("Invalid token")


class TestCloudAPIAndConflictHandling(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = InMemoryCloudRepository()
        self.app = create_cloud_app(repo=self.repo, verifier=_fake_verifier)
        self.client = TestClient(self.app)
        self.h1 = {"Authorization": "Bearer valid-user-1"}
        self.h2 = {"Authorization": "Bearer valid-user-2"}

    def test_requires_bearer_jwt(self) -> None:
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/devices").status_code, 401)

    def test_device_register_sync_conflict_export_and_delete(self) -> None:
        # Register device
        r_dev = self.client.post(
            "/api/v1/devices/register",
            headers=self.h1,
            json={"id": "dev-1", "device_name": "Work-PC", "os_version": "Windows 11", "agent_version": "0.6.0"},
        )
        self.assertEqual(r_dev.status_code, 200)

        # Sync session v2 (newer)
        r_sync1 = self.client.post(
            "/api/v1/sync/batch",
            headers=self.h1,
            json={
                "sessions": [
                    {
                        "id": "sess-1",
                        "device_id": "dev-1",
                        "started_at": "2026-12-29T10:00:00+00:00",
                        "ended_at": "2026-12-29T10:30:00+00:00",
                        "active_seconds": 1500,
                        "idle_seconds": 300,
                        "primary_project": "FlowBack",
                        "client_updated_at": "2026-12-29T10:30:05+00:00",
                    }
                ]
            },
        )
        self.assertEqual(r_sync1.status_code, 200)
        self.assertEqual(r_sync1.json()["upserted_sessions"], 1)

        # Stale update must NOT overwrite newer record
        r_stale = self.client.post(
            "/api/v1/sync/batch",
            headers=self.h1,
            json={
                "sessions": [
                    {
                        "id": "sess-1",
                        "device_id": "dev-1",
                        "started_at": "2026-12-29T10:00:00+00:00",
                        "active_seconds": 10,
                        "idle_seconds": 0,
                        "client_updated_at": "2026-12-29T10:05:00+00:00",
                    }
                ]
            },
        )
        self.assertEqual(r_stale.json()["skipped_stale"], 1)

        # User 2 cannot read User 1's data
        self.assertEqual(self.client.get("/api/v1/sessions", headers=self.h2).json()["count"], 0)

        # Export & Delete
        exported = self.client.get("/api/v1/account/export", headers=self.h1).json()
        self.assertEqual(len(exported["sessions"]), 1)
        self.assertEqual(exported["sessions"][0]["active_seconds"], 1500)

        self.assertEqual(self.client.delete("/api/v1/account/data", headers=self.h1).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/sessions", headers=self.h1).json()["count"], 0)


class TestOfflineSyncQueue(unittest.TestCase):
    def test_dedup_exponential_backoff_and_flush(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "flowback.db"
            t0 = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
            with SQLiteActivityStore(db_path) as store:
                q1 = OfflineSyncQueue.enqueue(
                    store,
                    entity_type="session",
                    entity_id="s-1",
                    operation="upsert",
                    payload={"id": "s-1", "active_seconds": 10},
                    now=t0,
                )
                # Deduplicates pending item for same entity/operation
                q2 = OfflineSyncQueue.enqueue(
                    store,
                    entity_type="session",
                    entity_id="s-1",
                    operation="upsert",
                    payload={"id": "s-1", "active_seconds": 25},
                    now=t0,
                )
                self.assertEqual(q1, q2)
                self.assertEqual(OfflineSyncQueue.get_status(store)["pending"], 1)

                # Simulate offline failure -> schedules retry in +30s
                def offline_sender(items: List[Dict[str, Any]]) -> Dict[str, Any]:
                    raise ConnectionError("Offline")

                res_fail = OfflineSyncQueue.flush(store, offline_sender, now=t0)
                self.assertEqual(res_fail["failed"], 1)
                self.assertEqual(OfflineSyncQueue.get_status(store)["pending"], 1)

                # Too early (+5s): should not retry yet
                sent_batches: List[List[Dict[str, Any]]] = []

                def online_sender(items: List[Dict[str, Any]]) -> Dict[str, Any]:
                    sent_batches.append(items)
                    return {"upserted_sessions": len(items)}

                res_early = OfflineSyncQueue.flush(store, online_sender, now=t0 + timedelta(seconds=5))
                self.assertEqual(res_early["sent"], 0)

                # After backoff (+60s): succeeds and marks synced
                res_ok = OfflineSyncQueue.flush(store, online_sender, now=t0 + timedelta(seconds=60))
                self.assertEqual(res_ok["sent"], 1)
                self.assertEqual(OfflineSyncQueue.get_status(store)["synced"], 1)
                self.assertEqual(sent_batches[0][0]["payload"]["active_seconds"], 25)


if __name__ == "__main__":
    unittest.main()
