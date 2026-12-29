"""Offline-first synchronization queue with retries, deduplication, and backoff (Phase 6)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

import httpx

from agent.sqlite_store import SQLiteActivityStore

SyncSender = Callable[[List[Dict[str, Any]]], Dict[str, Any]]


def _utc_now(now: Optional[datetime] = None) -> datetime:
    return now or datetime.now(timezone.utc)


def make_http_sync_sender(cloud_api_url: str, access_token: str) -> SyncSender:
    """Create an outbound-only HTTPS sender targeting the Render Cloud API."""
    base = cloud_api_url.rstrip("/")

    def _send(items: List[Dict[str, Any]]) -> Dict[str, Any]:
        sessions = [i["payload"] for i in items if i["entity_type"] == "session"]
        daily_reports = [i["payload"] for i in items if i["entity_type"] == "daily_report"]
        res = httpx.post(
            f"{base}/api/v1/sync/batch",
            headers={"Authorization": f"Bearer {access_token}"},
            json={"sessions": sessions, "daily_reports": daily_reports},
            timeout=15.0,
        )
        res.raise_for_status()
        return res.json()

    return _send


class OfflineSyncQueue:
    """Manages local SQLite sync_queue rows for offline-first cloud sync."""

    MAX_ATTEMPTS = 10

    @staticmethod
    def enqueue(
        store: SQLiteActivityStore,
        *,
        entity_type: str,
        entity_id: str,
        operation: str,
        payload: Dict[str, Any],
        now: Optional[datetime] = None,
    ) -> str:
        """Enqueue or deduplicate an existing pending item for the same entity & operation."""
        ts = _utc_now(now).isoformat()
        existing = store._conn.execute(
            """
            SELECT id FROM sync_queue
            WHERE entity_type = ? AND entity_id = ? AND operation = ? AND status = 'pending'
            LIMIT 1
            """,
            (entity_type, entity_id, operation),
        ).fetchone()

        if existing is not None:
            queue_id = str(existing["id"])
            store._conn.execute(
                """
                UPDATE sync_queue
                SET payload_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(payload, ensure_ascii=False), ts, queue_id),
            )
            store._conn.commit()
            return queue_id

        queue_id = str(uuid.uuid4())
        store._conn.execute(
            """
            INSERT INTO sync_queue (
                id, entity_type, entity_id, operation, payload_json,
                attempts, next_retry_at, last_error, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 0, ?, NULL, 'pending', ?, ?)
            """,
            (
                queue_id,
                entity_type,
                entity_id,
                operation,
                json.dumps(payload, ensure_ascii=False),
                ts,
                ts,
                ts,
            ),
        )
        store._conn.commit()
        return queue_id

    @staticmethod
    def enqueue_unsynced_sessions(store: SQLiteActivityStore, device_id: str) -> int:
        """Queue local non-synthetic sessions for cloud metadata sync."""
        rows = store._conn.execute(
            """
            SELECT id, device_id, started_at, ended_at, active_seconds,
                   idle_seconds, primary_project, summary, updated_at
            FROM sessions
            WHERE is_synthetic = 0
            ORDER BY started_at DESC
            LIMIT 200
            """
        ).fetchall()

        queued = 0
        for r in rows:
            payload = {
                "id": r["id"],
                "device_id": device_id or r["device_id"],
                "started_at": r["started_at"],
                "ended_at": r["ended_at"],
                "active_seconds": int(r["active_seconds"]),
                "idle_seconds": int(r["idle_seconds"]),
                "primary_project": r["primary_project"],
                "summary": r["summary"],
                "metadata_json": {"source": "local_sqlite"},
                "client_updated_at": r["updated_at"],
            }
            OfflineSyncQueue.enqueue(
                store,
                entity_type="session",
                entity_id=r["id"],
                operation="upsert",
                payload=payload,
            )
            queued += 1
        return queued

    @staticmethod
    def get_status(store: SQLiteActivityStore) -> Dict[str, int]:
        rows = store._conn.execute(
            "SELECT status, COUNT(*) AS c FROM sync_queue GROUP BY status"
        ).fetchall()
        counts = {"pending": 0, "synced": 0, "failed": 0}
        for r in rows:
            counts[r["status"]] = int(r["c"])
        return counts

    @staticmethod
    def flush(
        store: SQLiteActivityStore,
        sender: SyncSender,
        *,
        now: Optional[datetime] = None,
        batch_size: int = 50,
    ) -> Dict[str, Any]:
        """Attempt to send due pending items. Applies exponential backoff on failure."""
        current = _utc_now(now)
        current_iso = current.isoformat()

        rows = store._conn.execute(
            """
            SELECT id, entity_type, entity_id, operation, payload_json, attempts
            FROM sync_queue
            WHERE status = 'pending' AND next_retry_at <= ?
            ORDER BY created_at ASC
            LIMIT ?
            """,
            (current_iso, batch_size),
        ).fetchall()

        if not rows:
            return {"sent": 0, "failed": 0, "status": OfflineSyncQueue.get_status(store)}

        items = [
            {
                "id": r["id"],
                "entity_type": r["entity_type"],
                "entity_id": r["entity_id"],
                "operation": r["operation"],
                "payload": json.loads(r["payload_json"]),
                "attempts": int(r["attempts"]),
            }
            for r in rows
        ]

        try:
            cloud_resp = sender(items)
            ids = [(current_iso, item["id"]) for item in items]
            store._conn.executemany(
                "UPDATE sync_queue SET status = 'synced', last_error = NULL, updated_at = ? WHERE id = ?",
                ids,
            )
            store._conn.commit()
            return {
                "sent": len(items),
                "failed": 0,
                "cloud_response": cloud_resp,
                "status": OfflineSyncQueue.get_status(store),
            }
        except Exception as exc:
            err_msg = str(exc)[:500]
            for item in items:
                attempts = item["attempts"] + 1
                new_status = "failed" if attempts >= OfflineSyncQueue.MAX_ATTEMPTS else "pending"
                backoff_secs = min(3600, 15 * (2 ** attempts))
                next_retry = (current + timedelta(seconds=backoff_secs)).isoformat()
                store._conn.execute(
                    """
                    UPDATE sync_queue
                    SET attempts = ?, next_retry_at = ?, last_error = ?, status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (attempts, next_retry, err_msg, new_status, current_iso, item["id"]),
                )
            store._conn.commit()
            return {
                "sent": 0,
                "failed": len(items),
                "error": err_msg,
                "status": OfflineSyncQueue.get_status(store),
            }
