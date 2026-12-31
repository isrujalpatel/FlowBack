"""Local FastAPI application serving measured FlowBack SQLite data."""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from agent.config import DEFAULT_EXCLUDED_APPS
from agent.privacy import sanitize_window_title
from agent.recovery import _is_safe_http_url, RecoveryManager
from agent.snapshots import SnapshotManager
from agent.sqlite_store import SQLiteActivityStore
from agent.sync_queue import make_http_sync_sender, OfflineSyncQueue
from backend.analytics import AnalyticsFilter, AnalyticsService
from backend.config import LocalAPIConfig
from intelligence.ml_engine import MLEngine
from intelligence.rag_assistant import WorkspaceRAGAssistant


class SettingValuePayload(BaseModel):
    value: Any = Field(..., description="JSON-serializable setting value")


class SnapshotCreatePayload(BaseModel):
    session_id: Optional[str] = None
    trigger_type: str = Field(default="manual", pattern="^(periodic|manual|event)$")
    label: Optional[str] = None
    browser_tabs: Optional[List[Dict[str, str]]] = None


class RestoreConfirmPayload(BaseModel):
    confirmed: bool = False
    selected_indices: Optional[List[int]] = None


class BrowserTabItem(BaseModel):
    title: str = ""
    url: str
    incognito: bool = False
    active: bool = False


class BrowserTabsSyncPayload(BaseModel):
    browser: str = Field(default="chrome", pattern="^(chrome|edge)$")
    tabs: List[BrowserTabItem] = Field(default_factory=list)


class LocalSyncEnqueuePayload(BaseModel):
    device_id: str = "local-device"


class LocalSyncFlushPayload(BaseModel):
    cloud_api_url: str
    access_token: str


class MLPredictPayload(BaseModel):
    hour: int = Field(ge=0, le=23)
    weekday: int = Field(ge=0, le=6)
    current_app: str
    prev_app: str = "__start__"
    project_ctx: str = "Unassigned"
    idle_seconds: float = Field(default=0.0, ge=0.0)


class AssistantAskPayload(BaseModel):
    query: str
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    project: Optional[str] = None
    top_k: int = Field(default=3, ge=1, le=10)
    use_ollama: bool = False
    ollama_model: str = "llama3.2"
    cloud_api_url: Optional[str] = None
    cloud_access_token: Optional[str] = None


class CloudConnectionPayload(BaseModel):
    cloud_api_url: str
    access_token: str = ""


class AgentConsentPayload(BaseModel):
    consent_given: bool


class AgentPausePayload(BaseModel):
    paused: bool


class AgentPreferencesPayload(BaseModel):
    capture_interval_seconds: float = Field(default=2.0, ge=0.5, le=60.0)
    excluded_apps: List[str] = Field(default_factory=list)


class OpenResourcePayload(BaseModel):
    resource_type: str = Field(pattern="^(url|path)$")
    target: str


class AssistantConfigPayload(BaseModel):
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"


def _build_synthetic_demo_overview() -> Dict[str, Any]:
    """Clearly labeled synthetic demo payload for UI layout preview only."""
    return {
        "is_synthetic": True,
        "notice": "SYNTHETIC DEMO DATA — Not measured from your computer.",
        "summary": {
            "sessions": 4,
            "activity_events": 128,
            "app_transitions": 34,
            "active_seconds": 14520,
            "idle_seconds": 1680,
            "top_apps": [
                {"app_name": "Code.exe", "event_count": 64, "total_seconds": 7800.0},
                {"app_name": "chrome.exe", "event_count": 32, "total_seconds": 3900.0},
                {"app_name": "windowsterminal.exe", "event_count": 20, "total_seconds": 2100.0},
                {"app_name": "explorer.exe", "event_count": 12, "total_seconds": 720.0},
            ],
        },
        "projects": [
            {"project_path": "FlowBack", "total_seconds": 9420.0, "event_count": 78},
            {"project_path": "Docs", "total_seconds": 2400.0, "event_count": 22},
        ],
    }


def create_app(config: Optional[LocalAPIConfig] = None) -> FastAPI:
    cfg = config or LocalAPIConfig()

    app = FastAPI(
        title="FlowBack Local API",
        version="0.3.0",
        description="Loopback-only authenticated API backed by the local SQLite database.",
    )
    app.state.config = cfg

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.allowed_origins,
        allow_origin_regex=r"^(chrome|edge|ms-browser)-extension://[a-z0-9]+$|^extension://[a-z0-9]+$",
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "X-FlowBack-Token", "Content-Type"],
    )

    def require_token(
        x_flowback_token: Optional[str] = Header(default=None, alias="X-FlowBack-Token"),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> None:
        candidate = x_flowback_token
        if not candidate and authorization and authorization.lower().startswith("bearer "):
            candidate = authorization[7:].strip()
        if not candidate or not secrets.compare_digest(candidate, cfg.api_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing local API token.",
            )

    def _open_store() -> SQLiteActivityStore:
        return SQLiteActivityStore(cfg.db_path)

    @app.get("/health")
    def health() -> Dict[str, Any]:
        return {"status": "ok", "service": "flowback-local-api", "loopback_only": True}

    @app.get("/api/v1/summary", dependencies=[Depends(require_token)])
    def get_summary() -> Dict[str, Any]:
        with _open_store() as store:
            data = store.get_summary()
        return {"is_synthetic": False, "is_measured": True, **data}

    @app.get("/api/v1/sessions", dependencies=[Depends(require_token)])
    def list_sessions(
        limit: int = Query(default=50, ge=1, le=500),
        project: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        with _open_store() as store:
            sessions = store.list_sessions(limit=limit)
        if project:
            needle = project.lower()
            sessions = [
                s for s in sessions if (s.get("primary_project") or "").lower().find(needle) != -1
            ]
        return {"is_synthetic": False, "count": len(sessions), "sessions": sessions}

    @app.get("/api/v1/sessions/{session_id}", dependencies=[Depends(require_token)])
    def get_session(session_id: str) -> Dict[str, Any]:
        with _open_store() as store:
            session = store.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found.")
        return {"is_synthetic": False, "session": session}

    @app.get("/api/v1/activity/live", dependencies=[Depends(require_token)])
    def get_live_activity(limit: int = Query(default=25, ge=1, le=200)) -> Dict[str, Any]:
        with _open_store() as store:
            rows = store._conn.execute(
                """
                SELECT id, session_id, app_name, exe_name, window_title, project_path,
                       started_at, ended_at, duration_seconds, idle_seconds,
                       is_active, is_measured, is_redacted, platform, source_mode
                FROM activity_events
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        events = [dict(r) for r in rows]
        return {"is_synthetic": False, "count": len(events), "events": events}

    @app.get("/api/v1/apps/usage", dependencies=[Depends(require_token)])
    def get_apps_usage(limit: int = Query(default=25, ge=1, le=200)) -> Dict[str, Any]:
        with _open_store() as store:
            rows = store._conn.execute(
                """
                SELECT app_name, COUNT(*) AS event_count,
                       ROUND(SUM(duration_seconds), 2) AS total_seconds,
                       SUM(CASE WHEN is_active = 1 THEN duration_seconds ELSE 0 END) AS active_seconds
                FROM activity_events
                GROUP BY app_name
                ORDER BY total_seconds DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        apps = [dict(r) for r in rows]
        return {"is_synthetic": False, "count": len(apps), "apps": apps}

    @app.get("/api/v1/projects", dependencies=[Depends(require_token)])
    def get_project_analytics(limit: int = Query(default=25, ge=1, le=200)) -> Dict[str, Any]:
        with _open_store() as store:
            rows = store._conn.execute(
                """
                SELECT COALESCE(project_path, 'Unassigned') AS project_path,
                       COUNT(*) AS event_count,
                       ROUND(SUM(duration_seconds), 2) AS total_seconds
                FROM activity_events
                GROUP BY COALESCE(project_path, 'Unassigned')
                ORDER BY total_seconds DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        projects = [dict(r) for r in rows]
        return {"is_synthetic": False, "count": len(projects), "projects": projects}

    @app.get("/api/v1/transitions", dependencies=[Depends(require_token)])
    def get_transitions(limit: int = Query(default=50, ge=1, le=500)) -> Dict[str, Any]:
        with _open_store() as store:
            items: List[Dict[str, Any]] = store.list_transitions(limit=limit)
        return {"is_synthetic": False, "count": len(items), "transitions": items}

    @app.get("/api/v1/settings/{key}", dependencies=[Depends(require_token)])
    def get_setting(key: str) -> Dict[str, Any]:
        with _open_store() as store:
            value = store.get_setting(key)
        return {"key": key, "value": value}

    @app.put("/api/v1/settings/{key}", dependencies=[Depends(require_token)])
    def set_setting(key: str, payload: SettingValuePayload) -> Dict[str, Any]:
        with _open_store() as store:
            store.set_setting(key, payload.value)
        return {"key": key, "value": payload.value, "saved": True}

    @app.delete("/api/v1/history", dependencies=[Depends(require_token)])
    def delete_history() -> Dict[str, Any]:
        with _open_store() as store:
            store.delete_history()
        return {"deleted": True}

    @app.get("/api/v1/demo/overview", dependencies=[Depends(require_token)])
    def get_demo_overview() -> Dict[str, Any]:
        return _build_synthetic_demo_overview()

    # ------------------------------------------------------------------
    # Phase 4: Workspace Snapshots & Supported Recovery
    # ------------------------------------------------------------------
    @app.get("/api/v1/snapshots", dependencies=[Depends(require_token)])
    def list_snapshots(limit: int = Query(default=25, ge=1, le=200)) -> Dict[str, Any]:
        with _open_store() as store:
            items = SnapshotManager.list_snapshots(store, limit=limit)
        return {"is_synthetic": False, "count": len(items), "snapshots": items}

    @app.post("/api/v1/snapshots", dependencies=[Depends(require_token)])
    def create_snapshot(payload: SnapshotCreatePayload) -> Dict[str, Any]:
        with _open_store() as store:
            snapshot = SnapshotManager.capture_from_session(
                store,
                session_id=payload.session_id,
                trigger_type=payload.trigger_type,
                label=payload.label,
                browser_tabs=payload.browser_tabs,
            )
        return {"snapshot": snapshot}

    @app.get("/api/v1/snapshots/{snapshot_id}/preview", dependencies=[Depends(require_token)])
    def preview_snapshot_restore(snapshot_id: str) -> Dict[str, Any]:
        with _open_store() as store:
            snapshot = SnapshotManager.get_snapshot(store, snapshot_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="Snapshot not found.")
        return RecoveryManager.build_preview(snapshot)

    @app.post("/api/v1/snapshots/{snapshot_id}/restore", dependencies=[Depends(require_token)])
    def restore_snapshot(snapshot_id: str, payload: RestoreConfirmPayload) -> Dict[str, Any]:
        if not payload.confirmed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Explicit user confirmation (confirmed=true) is required before restoring.",
            )
        with _open_store() as store:
            snapshot = SnapshotManager.get_snapshot(store, snapshot_id)
            if snapshot is None:
                raise HTTPException(status_code=404, detail="Snapshot not found.")
            return RecoveryManager.execute_restore(
                store,
                snapshot,
                confirmed=True,
                selected_indices=payload.selected_indices,
            )

    @app.get("/api/v1/restore-logs", dependencies=[Depends(require_token)])
    def list_restore_logs(limit: int = Query(default=25, ge=1, le=200)) -> Dict[str, Any]:
        with _open_store() as store:
            logs = RecoveryManager.list_restore_logs(store, limit=limit)
        return {"count": len(logs), "logs": logs}

    # ------------------------------------------------------------------
    # Phase 5: Chrome / Edge Manifest V3 Browser Tabs
    # ------------------------------------------------------------------
    @app.post("/api/v1/browser/tabs", dependencies=[Depends(require_token)])
    def sync_browser_tabs(payload: BrowserTabsSyncPayload) -> Dict[str, Any]:
        with _open_store() as store:
            if bool(store.get_setting("monitoring_paused", False)) or store.get_setting("monitoring_consent") is False:
                return {
                    "browser": payload.browser,
                    "stored_count": 0,
                    "skipped_count": len(payload.tabs),
                    "paused_or_revoked": True,
                }
        safe_tabs: List[Dict[str, Any]] = []
        skipped_count = 0
        for tab in payload.tabs:
            if tab.incognito or not _is_safe_http_url(tab.url):
                skipped_count += 1
                continue
            clean_title, was_redacted = sanitize_window_title(tab.title or tab.url)
            safe_tabs.append(
                {
                    "title": clean_title,
                    "url": tab.url.strip(),
                    "is_active": tab.active,
                    "is_redacted": was_redacted,
                }
            )
        with _open_store() as store:
            stored_count = store.replace_browser_tabs(payload.browser, safe_tabs)
        return {
            "browser": payload.browser,
            "stored_count": stored_count,
            "skipped_count": skipped_count,
        }

    @app.get("/api/v1/browser/tabs", dependencies=[Depends(require_token)])
    def get_browser_tabs(browser: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        with _open_store() as store:
            tabs = store.list_browser_tabs(browser=browser)
        return {"count": len(tabs), "tabs": tabs}

    # ------------------------------------------------------------------
    # Phase 6: Local Offline-First Sync Queue Control
    # ------------------------------------------------------------------
    @app.get("/api/v1/sync/status", dependencies=[Depends(require_token)])
    def get_sync_status() -> Dict[str, Any]:
        with _open_store() as store:
            counts = OfflineSyncQueue.get_status(store)
        return {"queue": counts}

    @app.post("/api/v1/sync/enqueue-sessions", dependencies=[Depends(require_token)])
    def enqueue_sessions_for_sync(payload: LocalSyncEnqueuePayload) -> Dict[str, Any]:
        with _open_store() as store:
            queued = OfflineSyncQueue.enqueue_unsynced_sessions(store, device_id=payload.device_id)
            counts = OfflineSyncQueue.get_status(store)
        return {"queued": queued, "queue": counts}

    @app.post("/api/v1/sync/flush", dependencies=[Depends(require_token)])
    def flush_sync_queue(payload: LocalSyncFlushPayload) -> Dict[str, Any]:
        sender = make_http_sync_sender(payload.cloud_api_url, payload.access_token)
        with _open_store() as store:
            store.set_setting("cloud_api_url", payload.cloud_api_url.strip())
            if payload.access_token.strip():
                store.set_setting("cloud_access_token", payload.access_token.strip())
            return OfflineSyncQueue.flush(store, sender)

    @app.post("/api/v1/cloud/config", dependencies=[Depends(require_token)])
    def save_cloud_connection(payload: CloudConnectionPayload) -> Dict[str, Any]:
        with _open_store() as store:
            store.set_setting("cloud_api_url", payload.cloud_api_url.strip())
            if payload.access_token.strip():
                store.set_setting("cloud_access_token", payload.access_token.strip())
        return {"saved": True, "cloud_api_url": payload.cloud_api_url.strip()}

    # ------------------------------------------------------------------
    # Phase 7: Analytics & CSV Reporting
    # ------------------------------------------------------------------
    def _make_filter(
        start_date: Optional[str],
        end_date: Optional[str],
        app_name: Optional[str],
        project: Optional[str],
        category: Optional[str],
    ) -> AnalyticsFilter:
        return AnalyticsFilter(
            start_date=start_date,
            end_date=end_date,
            app_name=app_name,
            project=project,
            category=category,
        )

    @app.get("/api/v1/analytics/report", dependencies=[Depends(require_token)])
    def analytics_report(
        granularity: str = Query(default="daily", pattern="^(daily|weekly|monthly)$"),
        start_date: Optional[str] = Query(default=None),
        end_date: Optional[str] = Query(default=None),
        app_name: Optional[str] = Query(default=None),
        project: Optional[str] = Query(default=None),
        category: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        flt = _make_filter(start_date, end_date, app_name, project, category)
        with _open_store() as store:
            return AnalyticsService.get_report(store, granularity=granularity, flt=flt)

    @app.get("/api/v1/analytics/apps", dependencies=[Depends(require_token)])
    def analytics_apps(
        start_date: Optional[str] = Query(default=None),
        end_date: Optional[str] = Query(default=None),
        app_name: Optional[str] = Query(default=None),
        project: Optional[str] = Query(default=None),
        category: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        flt = _make_filter(start_date, end_date, app_name, project, category)
        with _open_store() as store:
            items = AnalyticsService.get_app_breakdown(store, flt=flt)
        return {"is_synthetic": False, "count": len(items), "apps": items}

    @app.get("/api/v1/analytics/projects", dependencies=[Depends(require_token)])
    def analytics_projects(
        start_date: Optional[str] = Query(default=None),
        end_date: Optional[str] = Query(default=None),
        app_name: Optional[str] = Query(default=None),
        project: Optional[str] = Query(default=None),
        category: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        flt = _make_filter(start_date, end_date, app_name, project, category)
        with _open_store() as store:
            items = AnalyticsService.get_project_breakdown(store, flt=flt)
        return {"is_synthetic": False, "count": len(items), "projects": items}

    @app.get("/api/v1/analytics/timeline", dependencies=[Depends(require_token)])
    def analytics_timeline(
        start_date: Optional[str] = Query(default=None),
        end_date: Optional[str] = Query(default=None),
        app_name: Optional[str] = Query(default=None),
        project: Optional[str] = Query(default=None),
        category: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> Dict[str, Any]:
        flt = _make_filter(start_date, end_date, app_name, project, category)
        with _open_store() as store:
            return AnalyticsService.get_timeline(store, flt=flt, limit=limit)

    @app.get("/api/v1/analytics/export.csv", dependencies=[Depends(require_token)])
    def analytics_export_csv(
        granularity: str = Query(default="daily", pattern="^(daily|weekly|monthly)$"),
        start_date: Optional[str] = Query(default=None),
        end_date: Optional[str] = Query(default=None),
        app_name: Optional[str] = Query(default=None),
        project: Optional[str] = Query(default=None),
        category: Optional[str] = Query(default=None),
    ) -> Response:
        flt = _make_filter(start_date, end_date, app_name, project, category)
        with _open_store() as store:
            csv_text = AnalyticsService.export_csv(store, granularity=granularity, flt=flt)
        return Response(
            content=csv_text,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="flowback-report.csv"'},
        )

    # ------------------------------------------------------------------
    # Phase 8: Local Machine Learning Engine
    # ------------------------------------------------------------------
    def _ml_engine() -> MLEngine:
        return MLEngine(models_dir=cfg.db_path.parent / "models")

    @app.get("/api/v1/ml/status", dependencies=[Depends(require_token)])
    def ml_status() -> Dict[str, Any]:
        with _open_store() as store:
            readiness = _ml_engine().check_data_readiness(store)
            active = store._conn.execute(
                "SELECT id, model_name, version, trained_at, train_rows, metrics_json FROM ml_models WHERE is_active = 1 LIMIT 1"
            ).fetchone()
        return {
            "readiness": readiness,
            "active_model": dict(active) if active is not None else None,
        }

    @app.get("/api/v1/ml/insights", dependencies=[Depends(require_token)])
    def ml_insights(
        gaming_warning_hours: float = Query(default=4.0, ge=0.5, le=24.0),
        daily_app_warning_hours: float = Query(default=6.0, ge=0.5, le=24.0),
    ) -> Dict[str, Any]:
        with _open_store() as store:
            return MLEngine.get_behavior_insights(
                store,
                gaming_warning_hours=gaming_warning_hours,
                daily_app_warning_hours=daily_app_warning_hours,
            )

    @app.get("/api/v1/ml/daily-analysis", dependencies=[Depends(require_token)])
    def ml_daily_analysis(
        date: Optional[str] = Query(default=None, description="YYYY-MM-DD (defaults to today UTC)"),
    ) -> Dict[str, Any]:
        target_date = date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        is_today = target_date == datetime.now(timezone.utc).strftime("%Y-%m-%d")
        start_iso = f"{target_date}T00:00:00"
        end_iso = f"{target_date}T23:59:59.999999+00:00"

        with _open_store() as store:
            ev_rows = store._conn.execute(
                """
                SELECT e.app_name, e.window_title, e.project_path, e.started_at,
                       e.duration_seconds, e.is_active,
                       COALESCE(a.category, 'other') AS category
                FROM activity_events e
                LEFT JOIN apps a ON e.app_id = a.id
                WHERE e.started_at >= ? AND e.started_at <= ?
                ORDER BY e.started_at ASC
                """,
                (start_iso, end_iso),
            ).fetchall()
            visit_rows = store._conn.execute(
                """
                SELECT domain, title, url, visited_at
                FROM browser_visits
                WHERE visited_at >= ? AND visited_at <= ?
                ORDER BY visited_at DESC
                """,
                (start_iso, end_iso),
            ).fetchall()

        total_sec = 0.0
        active_sec = 0.0
        idle_sec = 0.0
        cat_map: Dict[str, float] = {}
        app_map: Dict[str, Dict[str, Any]] = {}
        hourly: List[float] = [0.0] * 24
        timeline: List[Dict[str, Any]] = []

        for r in ev_rows:
            dur = float(r["duration_seconds"] or 0.0)
            cat = str(r["category"] or "other").lower()
            total_sec += dur
            if r["is_active"]:
                active_sec += dur
            else:
                idle_sec += dur
            cat_map[cat] = cat_map.get(cat, 0.0) + dur

            a_entry = app_map.setdefault(
                r["app_name"],
                {"app_name": r["app_name"], "category": cat, "total_seconds": 0.0, "opens": 0},
            )
            a_entry["total_seconds"] += dur
            a_entry["opens"] += 1

            try:
                hr = datetime.fromisoformat(str(r["started_at"]).replace("Z", "+00:00")).hour
                hourly[hr] += dur
            except Exception:
                pass

            timeline.append(
                {
                    "app_name": r["app_name"],
                    "category": cat,
                    "title": r["window_title"] or "",
                    "path": r["project_path"],
                    "started_at": r["started_at"],
                    "duration_seconds": round(dur, 1),
                }
            )

        denom = total_sec if total_sec > 0 else 1.0
        categories = [
            {
                "category": k,
                "seconds": round(v, 2),
                "hours": round(v / 3600.0, 2),
                "pct": round(v / denom * 100.0, 1),
            }
            for k, v in sorted(cat_map.items(), key=lambda x: x[1], reverse=True)
        ]
        top_apps = sorted(
            [
                {**v, "total_seconds": round(v["total_seconds"], 2), "hours": round(v["total_seconds"] / 3600.0, 2)}
                for v in app_map.values()
            ],
            key=lambda x: x["total_seconds"],
            reverse=True,
        )

        suggestions: List[Dict[str, str]] = []
        gaming_hrs = cat_map.get("gaming", 0.0) / 3600.0
        if gaming_hrs >= 6.0:
            suggestions.append(
                {
                    "severity": "high",
                    "message": f"You gamed for {round(gaming_hrs, 1)} hours on {target_date}. Slow down your gaming and balance with breaks or focus time.",
                }
            )
        elif gaming_hrs >= 4.0:
            suggestions.append(
                {
                    "severity": "warning",
                    "message": f"Gaming time reached {round(gaming_hrs, 1)} hours on {target_date}. Consider setting a daily limit.",
                }
            )
        total_hrs = active_sec / 3600.0
        if total_hrs >= 8.0:
            suggestions.append(
                {
                    "severity": "warning",
                    "message": f"High screen time ({round(total_hrs, 1)}h active). Take regular eye breaks and step away from the PC.",
                }
            )
        if not suggestions and total_sec > 0:
            suggestions.append(
                {
                    "severity": "ok",
                    "message": "Your screen time looks balanced for this day. Keep taking short breaks every hour.",
                }
            )

        return {
            "date": target_date,
            "is_today_till_now": is_today,
            "total_seconds": round(total_sec, 2),
            "active_seconds": round(active_sec, 2),
            "idle_seconds": round(idle_sec, 2),
            "distinct_apps": len(app_map),
            "website_visits": len(visit_rows),
            "categories": categories,
            "top_apps": top_apps,
            "hourly_seconds": [round(x, 1) for x in hourly],
            "timeline": timeline[-60:],
            "recent_websites": [dict(v) for v in visit_rows[:30]],
            "suggestions": suggestions,
        }

    @app.post("/api/v1/open-resource", dependencies=[Depends(require_token)])
    def open_resource(payload: OpenResourcePayload) -> Dict[str, Any]:
        target = payload.target.strip()
        if payload.resource_type == "url":
            if not _is_safe_http_url(target):
                raise HTTPException(status_code=400, detail="Only http:// and https:// URLs are allowed.")
            webbrowser.open_new_tab(target)
            return {"opened": True, "resource_type": "url", "target": target}

        p = Path(target)
        blocked_exts = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".scr"}
        if p.suffix.lower() in blocked_exts:
            raise HTTPException(status_code=400, detail="Refusing to directly launch executable/script files.")
        if not p.exists():
            raise HTTPException(status_code=404, detail="Path does not exist on disk.")
        if sys.platform == "win32":
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)], shell=False)
        else:
            subprocess.Popen(["xdg-open", str(p)], shell=False)
        return {"opened": True, "resource_type": "path", "target": str(p)}

    @app.post("/api/v1/ml/train", dependencies=[Depends(require_token)])
    def ml_train() -> Dict[str, Any]:
        with _open_store() as store:
            return _ml_engine().train(store)

    @app.post("/api/v1/ml/predict", dependencies=[Depends(require_token)])
    def ml_predict(payload: MLPredictPayload) -> Dict[str, Any]:
        with _open_store() as store:
            return _ml_engine().predict(
                store,
                hour=payload.hour,
                weekday=payload.weekday,
                current_app=payload.current_app,
                prev_app=payload.prev_app,
                project_ctx=payload.project_ctx,
                idle_seconds=payload.idle_seconds,
            )

    # ------------------------------------------------------------------
    # Phase 9: AI Workspace Assistant & Hybrid SQL/RAG
    # ------------------------------------------------------------------
    @app.post("/api/v1/assistant/index", dependencies=[Depends(require_token)])
    def assistant_index_sessions() -> Dict[str, Any]:
        with _open_store() as store:
            docs = WorkspaceRAGAssistant.build_session_docs(store)
        return {"indexed_sessions": len(docs)}

    @app.get("/api/v1/assistant/config", dependencies=[Depends(require_token)])
    def get_assistant_config() -> Dict[str, Any]:
        with _open_store() as store:
            saved = bool((store.get_setting("gemini_api_key", "") or "").strip())
            model = str(store.get_setting("gemini_model", "gemini-2.0-flash"))
        has_env = bool(os.getenv("GEMINI_API_KEY", "").strip())
        return {
            "has_gemini_key": saved or has_env,
            "source": "local_settings" if saved else ("env" if has_env else "none"),
            "gemini_model": model,
        }

    @app.post("/api/v1/assistant/config", dependencies=[Depends(require_token)])
    def set_assistant_config(payload: AssistantConfigPayload) -> Dict[str, Any]:
        with _open_store() as store:
            store.set_setting("gemini_api_key", payload.gemini_api_key.strip())
            store.set_setting("gemini_model", payload.gemini_model.strip() or "gemini-2.0-flash")
        return {
            "saved": True,
            "has_gemini_key": bool(payload.gemini_api_key.strip()),
            "gemini_model": payload.gemini_model.strip() or "gemini-2.0-flash",
        }

    @app.post("/api/v1/assistant/ask", dependencies=[Depends(require_token)])
    def assistant_ask(payload: AssistantAskPayload) -> Dict[str, Any]:
        assistant = WorkspaceRAGAssistant()
        with _open_store() as store:
            model = str(store.get_setting("gemini_model", "gemini-2.0-flash"))
            return assistant.ask(
                store,
                payload.query,
                start_date=payload.start_date,
                end_date=payload.end_date,
                project=payload.project,
                top_k=payload.top_k,
                use_ollama=payload.use_ollama,
                ollama_model=payload.ollama_model,
                gemini_model=model,
                cloud_api_url=payload.cloud_api_url,
                cloud_access_token=payload.cloud_access_token,
            )

    # ------------------------------------------------------------------
    # First-Run Consent & Agent Control
    # ------------------------------------------------------------------
    @app.get("/api/v1/agent/status", dependencies=[Depends(require_token)])
    def get_agent_status() -> Dict[str, Any]:
        with _open_store() as store:
            consent = bool(store.get_setting("monitoring_consent", False))
            paused = bool(store.get_setting("monitoring_paused", False))
            interval = float(store.get_setting("capture_interval_seconds", 2.0))
            excluded = store.get_setting("excluded_apps", list(DEFAULT_EXCLUDED_APPS))
        return {
            "consent_given": consent,
            "paused": paused,
            "capture_interval_seconds": interval,
            "excluded_apps": excluded,
            "platform": sys.platform,
        }

    @app.post("/api/v1/agent/consent", dependencies=[Depends(require_token)])
    def set_agent_consent(payload: AgentConsentPayload) -> Dict[str, Any]:
        with _open_store() as store:
            store.set_setting("monitoring_consent", payload.consent_given)
        return {"consent_given": payload.consent_given}

    @app.post("/api/v1/agent/pause", dependencies=[Depends(require_token)])
    def set_agent_pause(payload: AgentPausePayload) -> Dict[str, Any]:
        with _open_store() as store:
            store.set_setting("monitoring_paused", payload.paused)
        return {"paused": payload.paused}

    @app.put("/api/v1/agent/preferences", dependencies=[Depends(require_token)])
    def set_agent_preferences(payload: AgentPreferencesPayload) -> Dict[str, Any]:
        with _open_store() as store:
            store.set_setting("capture_interval_seconds", payload.capture_interval_seconds)
            store.set_setting("excluded_apps", payload.excluded_apps)
        return {
            "capture_interval_seconds": payload.capture_interval_seconds,
            "excluded_apps": payload.excluded_apps,
        }

    return app
