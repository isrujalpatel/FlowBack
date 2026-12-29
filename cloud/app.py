"""FlowBack Cloud FastAPI application (Render + Supabase Auth/PostgreSQL)."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from cloud.auth import AuthenticatedUser, TokenVerifier, build_auth_dependency
from cloud.store import CloudRepository, SupabaseRestRepository


class DeviceRegisterPayload(BaseModel):
    id: str
    device_name: str
    os_version: Optional[str] = None
    agent_version: Optional[str] = None


class CloudSessionPayload(BaseModel):
    id: str
    device_id: str
    started_at: str
    ended_at: Optional[str] = None
    active_seconds: int = 0
    idle_seconds: int = 0
    primary_project: Optional[str] = None
    summary: Optional[str] = None
    metadata_json: Dict[str, Any] = Field(default_factory=dict)
    client_updated_at: str


class DailyReportPayload(BaseModel):
    id: str
    device_id: Optional[str] = None
    report_date: str
    active_seconds: int = 0
    idle_seconds: int = 0
    top_apps_json: List[Dict[str, Any]] = Field(default_factory=list)
    project_totals_json: Dict[str, Any] = Field(default_factory=dict)


class SyncBatchPayload(BaseModel):
    sessions: List[CloudSessionPayload] = Field(default_factory=list)
    daily_reports: List[DailyReportPayload] = Field(default_factory=list)


def create_cloud_app(
    repo: Optional[CloudRepository] = None,
    verifier: Optional[TokenVerifier] = None,
) -> FastAPI:
    app = FastAPI(
        title="FlowBack Cloud API",
        version="0.6.0",
        description="Authenticated HTTPS sync API backed by Supabase Auth & PostgreSQL RLS.",
    )

    raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173")
    origins = [o.strip() for o in raw_origins.split(",") if o.strip()]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    require_user = build_auth_dependency(verifier)

    def _get_repo() -> CloudRepository:
        return repo if repo is not None else SupabaseRestRepository()

    @app.get("/health")
    def health() -> Dict[str, Any]:
        return {"status": "ok", "service": "flowback-cloud-api"}

    @app.post("/api/v1/devices/register")
    def register_device(
        payload: DeviceRegisterPayload,
        user: AuthenticatedUser = Depends(require_user),
    ) -> Dict[str, Any]:
        try:
            record = _get_repo().register_device(user.user_id, user.access_token, payload.model_dump())
            return {"device": record}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.get("/api/v1/devices")
    def list_devices(user: AuthenticatedUser = Depends(require_user)) -> Dict[str, Any]:
        devices = _get_repo().list_devices(user.user_id, user.access_token)
        return {"count": len(devices), "devices": devices}

    @app.post("/api/v1/devices/{device_id}/revoke")
    def revoke_device(
        device_id: str,
        user: AuthenticatedUser = Depends(require_user),
    ) -> Dict[str, Any]:
        ok = _get_repo().revoke_device(user.user_id, user.access_token, device_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Device not found.")
        return {"revoked": True, "device_id": device_id}

    @app.post("/api/v1/sync/batch")
    def sync_batch(
        payload: SyncBatchPayload,
        user: AuthenticatedUser = Depends(require_user),
    ) -> Dict[str, Any]:
        r = _get_repo()
        upserted_sessions = 0
        skipped_stale = 0
        upserted_reports = 0

        try:
            for s in payload.sessions:
                outcome = r.upsert_session(user.user_id, user.access_token, s.model_dump())
                if outcome == "upserted":
                    upserted_sessions += 1
                else:
                    skipped_stale += 1

            for rep in payload.daily_reports:
                r.upsert_daily_report(user.user_id, user.access_token, rep.model_dump())
                upserted_reports += 1
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        return {
            "upserted_sessions": upserted_sessions,
            "skipped_stale": skipped_stale,
            "upserted_reports": upserted_reports,
        }

    @app.get("/api/v1/sessions")
    def list_cloud_sessions(
        limit: int = Query(default=50, ge=1, le=500),
        user: AuthenticatedUser = Depends(require_user),
    ) -> Dict[str, Any]:
        items = _get_repo().list_sessions(user.user_id, user.access_token, limit=limit)
        return {"count": len(items), "sessions": items}

    @app.get("/api/v1/reports/daily")
    def list_daily_reports(
        limit: int = Query(default=30, ge=1, le=365),
        user: AuthenticatedUser = Depends(require_user),
    ) -> Dict[str, Any]:
        items = _get_repo().list_daily_reports(user.user_id, user.access_token, limit=limit)
        return {"count": len(items), "reports": items}

    @app.get("/api/v1/account/export")
    def export_account_data(user: AuthenticatedUser = Depends(require_user)) -> Dict[str, Any]:
        return _get_repo().export_user_data(user.user_id, user.access_token)

    @app.delete("/api/v1/account/data")
    def delete_account_data(user: AuthenticatedUser = Depends(require_user)) -> Dict[str, Any]:
        deleted = _get_repo().delete_user_data(user.user_id, user.access_token)
        return {"deleted": True, "summary": deleted}

    return app
