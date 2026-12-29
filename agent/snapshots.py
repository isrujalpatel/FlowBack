"""Periodic, event-driven, and manual workspace snapshot capture (Phase 4)."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from agent.sqlite_store import SQLiteActivityStore
from agent.workspace_capture import capture_workspace_context

DEFAULT_UNRESTORABLE_NOTES: List[str] = [
    "Unsaved internal application state (unsaved documents, form inputs, scroll positions) cannot be restored.",
    "Running terminal processes and arbitrary shell commands are never automatically rerun for safety.",
    "Private/incognito browser windows and excluded applications are not captured or restored.",
]


@dataclass
class WorkspaceSnapshotPayload:
    apps: List[Dict[str, str]] = field(default_factory=list)
    vscode_projects: List[Dict[str, Optional[str]]] = field(default_factory=list)
    folders: List[str] = field(default_factory=list)
    terminals: List[Dict[str, str]] = field(default_factory=list)
    browser_tabs: List[Dict[str, str]] = field(default_factory=list)
    unrestorable_notes: List[str] = field(default_factory=lambda: list(DEFAULT_UNRESTORABLE_NOTES))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class SnapshotManager:
    """Builds and persists workspace snapshots from measured SQLite session data."""

    @staticmethod
    def capture_from_session(
        store: SQLiteActivityStore,
        session_id: Optional[str] = None,
        trigger_type: str = "manual",
        label: Optional[str] = None,
        browser_tabs: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        if trigger_type not in {"periodic", "manual", "event"}:
            raise ValueError("trigger_type must be 'periodic', 'manual', or 'event'.")

        target_session_id = session_id
        if target_session_id is None:
            sessions = store.list_sessions(limit=1)
            if sessions:
                target_session_id = sessions[0]["id"]

        payload = WorkspaceSnapshotPayload()
        seen_apps = set()
        seen_vscode = set()
        seen_folders = set()
        seen_terminals = set()

        if target_session_id is not None:
            rows = store._conn.execute(
                """
                SELECT app_name, exe_name, window_title, project_path, is_redacted
                FROM activity_events
                WHERE session_id = ?
                ORDER BY started_at ASC
                """,
                (target_session_id,),
            ).fetchall()

            for row in rows:
                app_name = row["app_name"] or ""
                exe_name = row["exe_name"] or app_name
                title = row["window_title"] or ""
                project_path = row["project_path"]
                is_redacted = bool(row["is_redacted"])

                if app_name and app_name.lower() not in seen_apps:
                    seen_apps.add(app_name.lower())
                    payload.apps.append({"app_name": app_name, "exe_name": exe_name})

                if is_redacted:
                    continue

                ctx = capture_workspace_context(app_name, exe_name, title)
                if ctx.app_type == "vscode" and (ctx.project_name or project_path):
                    key = (ctx.project_name or "", project_path or "")
                    if key not in seen_vscode:
                        seen_vscode.add(key)
                        payload.vscode_projects.append(
                            {
                                "project_name": ctx.project_name,
                                "project_path": project_path,
                                "open_file_hint": ctx.open_file_hint,
                            }
                        )
                elif ctx.app_type == "explorer" and (ctx.project_path or project_path):
                    folder = ctx.project_path or project_path
                    if folder and folder not in seen_folders:
                        seen_folders.add(folder)
                        payload.folders.append(folder)
                elif ctx.app_type == "terminal" and project_path:
                    if project_path not in seen_terminals:
                        seen_terminals.add(project_path)
                        payload.terminals.append({"app_name": app_name, "cwd": project_path})

        tabs_to_store = browser_tabs
        if tabs_to_store is None:
            tabs_to_store = [
                {"title": t["title"], "url": t["url"]}
                for t in store.list_browser_tabs()
            ]

        for tab in tabs_to_store:
            url = (tab.get("url") or "").strip()
            title = (tab.get("title") or url).strip()
            if url:
                payload.browser_tabs.append({"title": title, "url": url})

        snapshot_id = str(uuid.uuid4())
        captured_at = datetime.now(timezone.utc).isoformat()
        store._conn.execute(
            """
            INSERT INTO workspace_snapshots (id, session_id, trigger_type, label, captured_at, payload_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot_id,
                target_session_id,
                trigger_type,
                label,
                captured_at,
                json.dumps(payload.to_dict(), ensure_ascii=False),
            ),
        )
        store._conn.commit()
        return {
            "id": snapshot_id,
            "session_id": target_session_id,
            "trigger_type": trigger_type,
            "label": label,
            "captured_at": captured_at,
            "payload": payload.to_dict(),
        }

    @staticmethod
    def list_snapshots(store: SQLiteActivityStore, limit: int = 25) -> List[Dict[str, Any]]:
        rows = store._conn.execute(
            """
            SELECT id, session_id, trigger_type, label, captured_at, payload_json
            FROM workspace_snapshots
            ORDER BY captured_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        results: List[Dict[str, Any]] = []
        for r in rows:
            results.append(
                {
                    "id": r["id"],
                    "session_id": r["session_id"],
                    "trigger_type": r["trigger_type"],
                    "label": r["label"],
                    "captured_at": r["captured_at"],
                    "payload": json.loads(r["payload_json"]),
                }
            )
        return results

    @staticmethod
    def get_snapshot(store: SQLiteActivityStore, snapshot_id: str) -> Optional[Dict[str, Any]]:
        row = store._conn.execute(
            """
            SELECT id, session_id, trigger_type, label, captured_at, payload_json
            FROM workspace_snapshots
            WHERE id = ?
            """,
            (snapshot_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "session_id": row["session_id"],
            "trigger_type": row["trigger_type"],
            "label": row["label"],
            "captured_at": row["captured_at"],
            "payload": json.loads(row["payload_json"]),
        }
