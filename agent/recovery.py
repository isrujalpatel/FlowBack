"""Safe workspace recovery preview, confirmation gate, and audit logging (Phase 4)."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

from agent.sqlite_store import SQLiteActivityStore

LauncherFn = Callable[[str, str], None]


def _is_safe_http_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _default_launcher(resource_type: str, target: str) -> None:
    """Safely launch supported resources without shell interpolation or arbitrary commands."""
    if resource_type == "browser_tab":
        if not _is_safe_http_url(target):
            raise ValueError(f"Refusing unsafe URL scheme for '{target}'.")
        webbrowser.open_new_tab(target)
        return

    if resource_type == "vscode":
        subprocess.Popen(["code", target], shell=False)
        return

    if resource_type == "folder":
        if sys.platform == "win32":
            subprocess.Popen(["explorer.exe", target], shell=False)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target], shell=False)
        else:
            subprocess.Popen(["xdg-open", target], shell=False)
        return

    if resource_type == "terminal":
        # Open terminal at working directory ONLY — never rerun arbitrary commands.
        if sys.platform == "win32":
            subprocess.Popen(["wt.exe", "-d", target], shell=False)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-a", "Terminal", target], shell=False)
        else:
            subprocess.Popen(["xdg-open", target], shell=False)
        return

    raise ValueError(f"Unsupported resource_type '{resource_type}'.")


class RecoveryManager:
    """Builds restore previews and executes user-confirmed workspace recovery."""

    @staticmethod
    def build_preview(snapshot: Dict[str, Any]) -> Dict[str, Any]:
        payload = snapshot.get("payload") or {}
        items: List[Dict[str, Any]] = []

        for proj in payload.get("vscode_projects", []):
            target = proj.get("project_path") or proj.get("project_name") or ""
            has_local_path = bool(proj.get("project_path"))
            exists = Path(target).exists() if has_local_path else False
            restorable = has_local_path and exists
            reason = (
                "VS Code workspace path exists on disk."
                if restorable
                else "Only window title was captured (no verified local folder path)."
            )
            items.append(
                {
                    "index": len(items),
                    "resource_type": "vscode",
                    "label": proj.get("project_name") or target,
                    "target": target,
                    "restorable": restorable,
                    "reason": reason,
                }
            )

        for folder in payload.get("folders", []):
            exists = Path(folder).exists()
            items.append(
                {
                    "index": len(items),
                    "resource_type": "folder",
                    "label": Path(folder).name or folder,
                    "target": folder,
                    "restorable": exists,
                    "reason": "Folder exists on disk." if exists else "Folder path not found on disk.",
                }
            )

        for term in payload.get("terminals", []):
            cwd = term.get("cwd") or ""
            exists = bool(cwd) and Path(cwd).exists()
            items.append(
                {
                    "index": len(items),
                    "resource_type": "terminal",
                    "label": f"Terminal ({Path(cwd).name or cwd})",
                    "target": cwd,
                    "restorable": exists,
                    "reason": (
                        "Opens terminal at saved working directory (commands are never rerun)."
                        if exists
                        else "Saved terminal directory not found on disk."
                    ),
                }
            )

        for tab in payload.get("browser_tabs", []):
            url = tab.get("url") or ""
            safe = _is_safe_http_url(url)
            items.append(
                {
                    "index": len(items),
                    "resource_type": "browser_tab",
                    "label": tab.get("title") or url,
                    "target": url,
                    "restorable": safe,
                    "reason": "Safe http/https tab." if safe else "Blocked unsafe or invalid URL scheme.",
                }
            )

        unrestorable_notes = list(payload.get("unrestorable_notes", []))
        if payload.get("apps"):
            app_names = ", ".join(a.get("app_name", "") for a in payload["apps"] if a.get("app_name"))
            unrestorable_notes.append(
                f"Detected apps ({app_names}): internal app state/tabs not covered above cannot be restored."
            )

        return {
            "snapshot_id": snapshot["id"],
            "requires_confirmation": True,
            "items": items,
            "restorable_count": sum(1 for i in items if i["restorable"]),
            "unrestorable_count": sum(1 for i in items if not i["restorable"]),
            "unrestorable_notes": unrestorable_notes,
        }

    @staticmethod
    def execute_restore(
        store: SQLiteActivityStore,
        snapshot: Dict[str, Any],
        *,
        confirmed: bool,
        selected_indices: Optional[List[int]] = None,
        launcher: Optional[LauncherFn] = None,
    ) -> Dict[str, Any]:
        if not confirmed:
            raise PermissionError("Explicit user confirmation is required before restoring a workspace.")

        preview = RecoveryManager.build_preview(snapshot)
        launch = launcher or _default_launcher
        selected = set(selected_indices) if selected_indices is not None else None

        succeeded: List[Dict[str, Any]] = []
        failed: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []

        candidates = [
            item
            for item in preview["items"]
            if selected is None or item["index"] in selected
        ]

        for item in candidates:
            if not item["restorable"]:
                skipped.append(item)
                continue
            try:
                launch(item["resource_type"], item["target"])
                succeeded.append(item)
            except Exception as exc:
                failed.append({**item, "error": str(exc)})

        if failed and succeeded:
            status = "partial"
        elif failed and not succeeded:
            status = "failed"
        else:
            status = "completed"

        restore_id = str(uuid.uuid4())
        restored_at = datetime.now(timezone.utc).isoformat()
        store._conn.execute(
            """
            INSERT INTO restore_logs (
                id, snapshot_id, restored_at, status,
                succeeded_json, failed_json, unrestorable_notes_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                restore_id,
                snapshot["id"],
                restored_at,
                status,
                json.dumps(succeeded, ensure_ascii=False),
                json.dumps(failed, ensure_ascii=False),
                json.dumps(preview["unrestorable_notes"], ensure_ascii=False),
            ),
        )
        store._conn.commit()

        return {
            "restore_id": restore_id,
            "snapshot_id": snapshot["id"],
            "restored_at": restored_at,
            "status": status,
            "progress_pct": 100,
            "succeeded": succeeded,
            "failed": failed,
            "unrestorable": skipped,
            "unrestorable_notes": preview["unrestorable_notes"],
        }

    @staticmethod
    def list_restore_logs(store: SQLiteActivityStore, limit: int = 25) -> List[Dict[str, Any]]:
        rows = store._conn.execute(
            """
            SELECT id, snapshot_id, restored_at, status,
                   succeeded_json, failed_json, unrestorable_notes_json
            FROM restore_logs
            ORDER BY restored_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "snapshot_id": r["snapshot_id"],
                "restored_at": r["restored_at"],
                "status": r["status"],
                "succeeded": json.loads(r["succeeded_json"]),
                "failed": json.loads(r["failed_json"]),
                "unrestorable_notes": json.loads(r["unrestorable_notes_json"]),
            }
            for r in rows
        ]
