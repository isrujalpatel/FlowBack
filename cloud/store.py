"""Cloud persistence repositories for FlowBack (Supabase PostgREST & In-Memory)."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class CloudRepository(ABC):
    @abstractmethod
    def register_device(self, user_id: str, token: str, device: Dict[str, Any]) -> Dict[str, Any]:
        pass

    @abstractmethod
    def list_devices(self, user_id: str, token: str) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def revoke_device(self, user_id: str, token: str, device_id: str) -> bool:
        pass

    @abstractmethod
    def upsert_session(self, user_id: str, token: str, session: Dict[str, Any]) -> str:
        """Upsert session with timestamp conflict check. Returns 'upserted' or 'skipped_stale'."""

    @abstractmethod
    def list_sessions(self, user_id: str, token: str, limit: int = 50) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def upsert_daily_report(self, user_id: str, token: str, report: Dict[str, Any]) -> str:
        pass

    @abstractmethod
    def list_daily_reports(self, user_id: str, token: str, limit: int = 30) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def export_user_data(self, user_id: str, token: str) -> Dict[str, Any]:
        pass

    @abstractmethod
    def delete_user_data(self, user_id: str, token: str) -> Dict[str, int]:
        pass


class InMemoryCloudRepository(CloudRepository):
    """Thread-safe/testable in-memory store mirroring Supabase RLS & conflict rules."""

    def __init__(self) -> None:
        self.devices: Dict[str, Dict[str, Any]] = {}
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.daily_reports: Dict[str, Dict[str, Any]] = {}

    def register_device(self, user_id: str, token: str, device: Dict[str, Any]) -> Dict[str, Any]:
        did = device["id"]
        existing = self.devices.get(did)
        if existing and existing["user_id"] != user_id:
            raise PermissionError("Device belongs to another user.")
        record = {
            **device,
            "user_id": user_id,
            "last_seen_at": _utc_now_iso(),
            "revoked_at": None,
        }
        self.devices[did] = record
        return record

    def list_devices(self, user_id: str, token: str) -> List[Dict[str, Any]]:
        return [d for d in self.devices.values() if d["user_id"] == user_id]

    def revoke_device(self, user_id: str, token: str, device_id: str) -> bool:
        dev = self.devices.get(device_id)
        if not dev or dev["user_id"] != user_id:
            return False
        dev["revoked_at"] = _utc_now_iso()
        return True

    def upsert_session(self, user_id: str, token: str, session: Dict[str, Any]) -> str:
        sid = session["id"]
        existing = self.sessions.get(sid)
        if existing:
            if existing["user_id"] != user_id:
                raise PermissionError("Session belongs to another user.")
            if existing["client_updated_at"] > session["client_updated_at"]:
                return "skipped_stale"
        self.sessions[sid] = {**session, "user_id": user_id, "synced_at": _utc_now_iso()}
        return "upserted"

    def list_sessions(self, user_id: str, token: str, limit: int = 50) -> List[Dict[str, Any]]:
        items = [s for s in self.sessions.values() if s["user_id"] == user_id]
        items.sort(key=lambda x: x.get("started_at", ""), reverse=True)
        return items[:limit]

    def upsert_daily_report(self, user_id: str, token: str, report: Dict[str, Any]) -> str:
        rid = report["id"]
        existing = self.daily_reports.get(rid)
        if existing and existing["user_id"] != user_id:
            raise PermissionError("Report belongs to another user.")
        self.daily_reports[rid] = {**report, "user_id": user_id, "updated_at": _utc_now_iso()}
        return "upserted"

    def list_daily_reports(self, user_id: str, token: str, limit: int = 30) -> List[Dict[str, Any]]:
        items = [r for r in self.daily_reports.values() if r["user_id"] == user_id]
        items.sort(key=lambda x: x.get("report_date", ""), reverse=True)
        return items[:limit]

    def export_user_data(self, user_id: str, token: str) -> Dict[str, Any]:
        return {
            "user_id": user_id,
            "exported_at": _utc_now_iso(),
            "devices": self.list_devices(user_id, token),
            "sessions": self.list_sessions(user_id, token, limit=10000),
            "daily_reports": self.list_daily_reports(user_id, token, limit=10000),
        }

    def delete_user_data(self, user_id: str, token: str) -> Dict[str, int]:
        dev_keys = [k for k, v in self.devices.items() if v["user_id"] == user_id]
        sess_keys = [k for k, v in self.sessions.items() if v["user_id"] == user_id]
        rep_keys = [k for k, v in self.daily_reports.items() if v["user_id"] == user_id]
        for k in dev_keys:
            del self.devices[k]
        for k in sess_keys:
            del self.sessions[k]
        for k in rep_keys:
            del self.daily_reports[k]
        return {"devices": len(dev_keys), "sessions": len(sess_keys), "daily_reports": len(rep_keys)}


class SupabaseRestRepository(CloudRepository):
    """PostgREST client forwarding the user's Supabase JWT so Postgres RLS is enforced."""

    def __init__(self, supabase_url: Optional[str] = None, anon_key: Optional[str] = None) -> None:
        self.base_url = (supabase_url or os.getenv("SUPABASE_URL", "")).rstrip("/")
        self.anon_key = (anon_key or os.getenv("SUPABASE_ANON_KEY", "")).strip()
        if not self.base_url or not self.anon_key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_ANON_KEY must be configured.")

    def _headers(self, token: str, prefer: Optional[str] = None) -> Dict[str, str]:
        h = {
            "apikey": self.anon_key,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        if prefer:
            h["Prefer"] = prefer
        return h

    def register_device(self, user_id: str, token: str, device: Dict[str, Any]) -> Dict[str, Any]:
        payload = {**device, "user_id": user_id, "last_seen_at": _utc_now_iso(), "revoked_at": None}
        res = httpx.post(
            f"{self.base_url}/rest/v1/devices",
            headers=self._headers(token, "resolution=merge-duplicates,return=representation"),
            json=payload,
            timeout=10.0,
        )
        res.raise_for_status()
        rows = res.json()
        return rows[0] if rows else payload

    def list_devices(self, user_id: str, token: str) -> List[Dict[str, Any]]:
        res = httpx.get(
            f"{self.base_url}/rest/v1/devices?user_id=eq.{user_id}&order=created_at.desc",
            headers=self._headers(token),
            timeout=10.0,
        )
        res.raise_for_status()
        return res.json()

    def revoke_device(self, user_id: str, token: str, device_id: str) -> bool:
        res = httpx.patch(
            f"{self.base_url}/rest/v1/devices?id=eq.{device_id}&user_id=eq.{user_id}",
            headers=self._headers(token, "return=representation"),
            json={"revoked_at": _utc_now_iso()},
            timeout=10.0,
        )
        res.raise_for_status()
        return len(res.json()) > 0

    def upsert_session(self, user_id: str, token: str, session: Dict[str, Any]) -> str:
        existing = httpx.get(
            f"{self.base_url}/rest/v1/cloud_sessions?id=eq.{session['id']}&select=client_updated_at",
            headers=self._headers(token),
            timeout=10.0,
        )
        existing.raise_for_status()
        rows = existing.json()
        if rows and rows[0]["client_updated_at"] > session["client_updated_at"]:
            return "skipped_stale"

        payload = {**session, "user_id": user_id, "synced_at": _utc_now_iso()}
        res = httpx.post(
            f"{self.base_url}/rest/v1/cloud_sessions",
            headers=self._headers(token, "resolution=merge-duplicates"),
            json=payload,
            timeout=10.0,
        )
        res.raise_for_status()
        return "upserted"

    def list_sessions(self, user_id: str, token: str, limit: int = 50) -> List[Dict[str, Any]]:
        res = httpx.get(
            f"{self.base_url}/rest/v1/cloud_sessions?user_id=eq.{user_id}&order=started_at.desc&limit={limit}",
            headers=self._headers(token),
            timeout=10.0,
        )
        res.raise_for_status()
        return res.json()

    def upsert_daily_report(self, user_id: str, token: str, report: Dict[str, Any]) -> str:
        payload = {**report, "user_id": user_id, "updated_at": _utc_now_iso()}
        res = httpx.post(
            f"{self.base_url}/rest/v1/daily_reports",
            headers=self._headers(token, "resolution=merge-duplicates"),
            json=payload,
            timeout=10.0,
        )
        res.raise_for_status()
        return "upserted"

    def list_daily_reports(self, user_id: str, token: str, limit: int = 30) -> List[Dict[str, Any]]:
        res = httpx.get(
            f"{self.base_url}/rest/v1/daily_reports?user_id=eq.{user_id}&order=report_date.desc&limit={limit}",
            headers=self._headers(token),
            timeout=10.0,
        )
        res.raise_for_status()
        return res.json()

    def export_user_data(self, user_id: str, token: str) -> Dict[str, Any]:
        return {
            "user_id": user_id,
            "exported_at": _utc_now_iso(),
            "devices": self.list_devices(user_id, token),
            "sessions": self.list_sessions(user_id, token, limit=10000),
            "daily_reports": self.list_daily_reports(user_id, token, limit=10000),
        }

    def delete_user_data(self, user_id: str, token: str) -> Dict[str, int]:
        for table in ("daily_reports", "cloud_sessions", "devices"):
            res = httpx.delete(
                f"{self.base_url}/rest/v1/{table}?user_id=eq.{user_id}",
                headers=self._headers(token),
                timeout=10.0,
            )
            res.raise_for_status()
        return {"deleted": 1}
