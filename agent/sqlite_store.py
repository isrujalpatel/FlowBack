"""SQLite primary activity store for FlowBack (Phase 2)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS apps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exe_name TEXT UNIQUE NOT NULL,
    display_name TEXT,
    category TEXT NOT NULL DEFAULT 'uncategorized',
    is_excluded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    active_seconds INTEGER NOT NULL DEFAULT 0,
    idle_seconds INTEGER NOT NULL DEFAULT 0,
    primary_project TEXT,
    summary TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_events (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    app_id INTEGER,
    app_name TEXT NOT NULL,
    exe_name TEXT,
    window_title TEXT,
    project_path TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    duration_seconds REAL NOT NULL,
    idle_seconds REAL NOT NULL,
    is_active INTEGER NOT NULL,
    is_measured INTEGER NOT NULL DEFAULT 1,
    is_redacted INTEGER NOT NULL DEFAULT 0,
    platform TEXT NOT NULL,
    source_mode TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (app_id) REFERENCES apps(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS app_transitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    from_app TEXT NOT NULL,
    to_app TEXT NOT NULL,
    transitioned_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS workspace_snapshots (
    id TEXT PRIMARY KEY,
    session_id TEXT,
    trigger_type TEXT NOT NULL,
    label TEXT,
    captured_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS restore_logs (
    id TEXT PRIMARY KEY,
    snapshot_id TEXT NOT NULL,
    restored_at TEXT NOT NULL,
    status TEXT NOT NULL,
    succeeded_json TEXT NOT NULL,
    failed_json TEXT NOT NULL,
    unrestorable_notes_json TEXT NOT NULL,
    FOREIGN KEY (snapshot_id) REFERENCES workspace_snapshots(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ml_models (
    id TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    version TEXT NOT NULL,
    trained_at TEXT NOT NULL,
    train_rows INTEGER NOT NULL,
    metrics_json TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sync_queue (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at TEXT NOT NULL,
    last_error TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS browser_tabs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    browser TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 0,
    is_redacted INTEGER NOT NULL DEFAULT 0,
    captured_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS browser_visits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT,
    browser TEXT NOT NULL,
    domain TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    visited_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_activity_events_session ON activity_events(session_id);
CREATE INDEX IF NOT EXISTS idx_browser_visits_visited ON browser_visits(visited_at);
CREATE INDEX IF NOT EXISTS idx_browser_visits_domain ON browser_visits(domain);
CREATE INDEX IF NOT EXISTS idx_activity_events_started ON activity_events(started_at);
CREATE INDEX IF NOT EXISTS idx_app_transitions_session ON app_transitions(session_id);
CREATE INDEX IF NOT EXISTS idx_sessions_started ON sessions(started_at);
"""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SQLiteActivityStore:
    """Offline-first SQLite database managing apps, sessions, events, and transitions."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        self._configure()
        self.initialize_schema()

    def _configure(self) -> None:
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.execute("PRAGMA journal_mode = WAL;")
        self._conn.execute("PRAGMA synchronous = NORMAL;")

    def initialize_schema(self) -> None:
        self._conn.executescript(SCHEMA_SQL)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "SQLiteActivityStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def set_setting(self, key: str, value: Any) -> None:
        now = _utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (key, json.dumps(value), now),
        )
        self._conn.commit()

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        return json.loads(row["value_json"])

    # ------------------------------------------------------------------
    # Apps
    # ------------------------------------------------------------------
    def upsert_app(
        self,
        exe_name: str,
        display_name: Optional[str] = None,
        category: str = "uncategorized",
        is_excluded: bool = False,
    ) -> int:
        normalized = (exe_name or "unknown").strip().lower()
        now = _utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO apps (exe_name, display_name, category, is_excluded, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(exe_name) DO UPDATE SET
                display_name = COALESCE(excluded.display_name, apps.display_name),
                category = CASE WHEN excluded.category != 'uncategorized' THEN excluded.category ELSE apps.category END,
                is_excluded = excluded.is_excluded
            """,
            (normalized, display_name or exe_name, category, int(is_excluded), now),
        )
        self._conn.commit()
        row = self._conn.execute("SELECT id FROM apps WHERE exe_name = ?", (normalized,)).fetchone()
        assert row is not None
        return int(row["id"])

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------
    def start_session(
        self,
        device_id: str,
        started_at: Optional[str] = None,
        primary_project: Optional[str] = None,
        is_synthetic: bool = False,
    ) -> str:
        session_id = str(uuid.uuid4())
        ts = started_at or _utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO sessions (
                id, device_id, started_at, ended_at,
                duration_seconds, active_seconds, idle_seconds,
                primary_project, summary, is_synthetic, updated_at
            ) VALUES (?, ?, ?, NULL, 0, 0, 0, ?, NULL, ?, ?)
            """,
            (session_id, device_id, ts, primary_project, int(is_synthetic), ts),
        )
        self._conn.commit()
        return session_id

    def update_session_progress(
        self,
        session_id: str,
        ended_at: str,
        add_active_seconds: float,
        add_idle_seconds: float,
        primary_project: Optional[str] = None,
    ) -> None:
        self._conn.execute(
            """
            UPDATE sessions
            SET ended_at = ?,
                active_seconds = active_seconds + ?,
                idle_seconds = idle_seconds + ?,
                duration_seconds = active_seconds + idle_seconds + ? + ?,
                primary_project = COALESCE(primary_project, ?),
                updated_at = ?
            WHERE id = ?
            """,
            (
                ended_at,
                int(round(add_active_seconds)),
                int(round(add_idle_seconds)),
                int(round(add_active_seconds)),
                int(round(add_idle_seconds)),
                primary_project,
                _utc_now_iso(),
                session_id,
            ),
        )
        self._conn.commit()

    def close_session(self, session_id: str, ended_at: Optional[str] = None) -> None:
        ts = ended_at or _utc_now_iso()
        self._conn.execute(
            "UPDATE sessions SET ended_at = COALESCE(ended_at, ?), updated_at = ? WHERE id = ?",
            (ts, _utc_now_iso(), session_id),
        )
        self._conn.commit()

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return dict(row) if row is not None else None

    def list_sessions(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM sessions ORDER BY started_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Events & Transitions
    # ------------------------------------------------------------------
    def record_activity_event(
        self,
        *,
        session_id: str,
        app_id: Optional[int],
        app_name: str,
        exe_name: str,
        window_title: str,
        project_path: Optional[str],
        started_at: str,
        ended_at: str,
        duration_seconds: float,
        idle_seconds: float,
        is_active: bool,
        platform: str,
        source_mode: str,
        is_measured: bool = True,
        is_redacted: bool = False,
    ) -> str:
        event_id = str(uuid.uuid4())
        self._conn.execute(
            """
            INSERT INTO activity_events (
                id, session_id, app_id, app_name, exe_name, window_title,
                project_path, started_at, ended_at, duration_seconds,
                idle_seconds, is_active, is_measured, is_redacted,
                platform, source_mode
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                session_id,
                app_id,
                app_name,
                exe_name,
                window_title,
                project_path,
                started_at,
                ended_at,
                round(duration_seconds, 3),
                round(idle_seconds, 3),
                int(is_active),
                int(is_measured),
                int(is_redacted),
                platform,
                source_mode,
            ),
        )
        self._conn.commit()
        return event_id

    def record_transition(
        self,
        session_id: str,
        from_app: str,
        to_app: str,
        transitioned_at: Optional[str] = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO app_transitions (session_id, from_app, to_app, transitioned_at)
            VALUES (?, ?, ?, ?)
            """,
            (session_id, from_app, to_app, transitioned_at or _utc_now_iso()),
        )
        self._conn.commit()

    def get_summary(self) -> Dict[str, Any]:
        """Return measured aggregate counts directly from SQLite."""
        sessions_count = self._conn.execute("SELECT COUNT(*) AS c FROM sessions").fetchone()["c"]
        events_count = self._conn.execute("SELECT COUNT(*) AS c FROM activity_events").fetchone()["c"]
        transitions_count = self._conn.execute("SELECT COUNT(*) AS c FROM app_transitions").fetchone()["c"]
        totals = self._conn.execute(
            "SELECT COALESCE(SUM(active_seconds), 0) AS active_s, COALESCE(SUM(idle_seconds), 0) AS idle_s FROM sessions"
        ).fetchone()
        top_apps = [
            dict(row)
            for row in self._conn.execute(
                """
                SELECT app_name, COUNT(*) AS event_count, ROUND(SUM(duration_seconds), 2) AS total_seconds
                FROM activity_events
                GROUP BY app_name
                ORDER BY total_seconds DESC
                LIMIT 10
                """
            ).fetchall()
        ]
        return {
            "sessions": int(sessions_count),
            "activity_events": int(events_count),
            "app_transitions": int(transitions_count),
            "active_seconds": int(totals["active_s"]),
            "idle_seconds": int(totals["idle_s"]),
            "top_apps": top_apps,
        }

    def list_transitions(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM app_transitions ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Browser Tabs (Phase 5)
    # ------------------------------------------------------------------
    def replace_browser_tabs(self, browser: str, tabs: List[Dict[str, Any]]) -> int:
        from urllib.parse import urlparse

        now = _utc_now_iso()
        prev_urls = {
            r["url"]
            for r in self._conn.execute(
                "SELECT url FROM browser_tabs WHERE browser = ?", (browser,)
            ).fetchall()
        }
        latest_sess = self._conn.execute(
            "SELECT id FROM sessions WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        session_id = latest_sess["id"] if latest_sess is not None else None

        self._conn.execute("DELETE FROM browser_tabs WHERE browser = ?", (browser,))
        for tab in tabs:
            self._conn.execute(
                """
                INSERT INTO browser_tabs (browser, title, url, is_active, is_redacted, captured_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    browser,
                    tab["title"],
                    tab["url"],
                    int(bool(tab.get("is_active", False))),
                    int(bool(tab.get("is_redacted", False))),
                    now,
                ),
            )
            # Log newly opened (or newly active) URLs into historical browser_visits
            if tab["url"] not in prev_urls:
                domain = (urlparse(tab["url"]).netloc or "").lower().lstrip("www.")
                self._conn.execute(
                    """
                    INSERT INTO browser_visits (session_id, browser, domain, title, url, visited_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (session_id, browser, domain, tab["title"], tab["url"], now),
                )
        self._conn.commit()
        return len(tabs)

    def list_browser_tabs(self, browser: Optional[str] = None) -> List[Dict[str, Any]]:
        if browser:
            rows = self._conn.execute(
                "SELECT browser, title, url, is_active, is_redacted, captured_at FROM browser_tabs WHERE browser = ? ORDER BY id ASC",
                (browser,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT browser, title, url, is_active, is_redacted, captured_at FROM browser_tabs ORDER BY id ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_history(self) -> None:
        """Delete all local activity, session, transition, browser tab, and snapshot records."""
        for table in ("restore_logs", "workspace_snapshots", "browser_visits", "browser_tabs", "app_transitions", "activity_events", "sessions"):
            self._conn.execute(f"DELETE FROM {table}")
        self._conn.commit()
