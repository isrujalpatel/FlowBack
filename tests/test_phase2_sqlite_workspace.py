"""Unit and integration tests for FlowBack Phase 2 (SQLite, sessions, workspace capture)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import List, Optional

from agent.config import AgentConfig
from agent.monitors.base import ForegroundWindowInfo, PlatformMonitor
from agent.sqlite_store import SQLiteActivityStore
from agent.tracker import ActivityTracker
from agent.workspace_capture import (
    capture_terminal_cwd,
    capture_workspace_context,
    parse_explorer_path,
    parse_vscode_title,
)


class _SequenceMonitor(PlatformMonitor):
    platform_name = "win32"
    source_mode = "windows_pywin32"

    def __init__(self, items: List[tuple]) -> None:
        self._items = list(items)
        self._last_idle = 0.0

    def get_foreground_window(self) -> Optional[ForegroundWindowInfo]:
        if not self._items:
            return None
        fg, idle = self._items.pop(0)
        self._last_idle = idle
        return fg

    def get_idle_seconds(self) -> float:
        return self._last_idle

    def get_running_processes(self, limit: int = 25) -> List[str]:
        return ["Code.exe", "windowsterminal.exe"][:limit]


class TestWorkspaceCapture(unittest.TestCase):
    def test_parse_vscode_title_with_file_and_project(self) -> None:
        ctx = parse_vscode_title("● tracker.py - FlowBack - Visual Studio Code")
        self.assertEqual(ctx.app_type, "vscode")
        self.assertEqual(ctx.open_file_hint, "tracker.py")
        self.assertEqual(ctx.project_name, "FlowBack")
        self.assertEqual(ctx.source, "window_title")

    def test_parse_explorer_windows_path(self) -> None:
        ctx = parse_explorer_path(r"C:\Users\dev\Projects\FlowBack - File Explorer")
        self.assertEqual(ctx.app_type, "explorer")
        self.assertEqual(ctx.project_path, r"C:\Users\dev\Projects\FlowBack")
        self.assertEqual(ctx.source, "window_title")

    def test_capture_terminal_cwd_mocked_psutil(self) -> None:
        class _FakeProc:
            def __init__(self, pid: int) -> None:
                self.pid = pid

            def cwd(self) -> str:
                return r"C:\Users\dev\FlowBack"

        fake_psutil = SimpleNamespace(Process=_FakeProc)
        ctx = capture_terminal_cwd(pid=999, psutil_mod=fake_psutil)
        self.assertEqual(ctx.app_type, "terminal")
        self.assertEqual(ctx.terminal_cwd, r"C:\Users\dev\FlowBack")
        self.assertEqual(ctx.source, "psutil_cwd")

    def test_capture_workspace_context_dispatches(self) -> None:
        ctx = capture_workspace_context(
            "Code.exe",
            "Code.exe",
            "main.py - FlowBack - Visual Studio Code",
            pid=123,
        )
        self.assertEqual(ctx.app_type, "vscode")
        self.assertEqual(ctx.project_name, "FlowBack")


class TestSQLiteStoreAndSessions(unittest.TestCase):
    def test_schema_settings_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "flowback.db"
            with SQLiteActivityStore(db_path) as store:
                store.initialize_schema()  # idempotent
                store.set_setting("capture_interval", 2.0)
                self.assertEqual(store.get_setting("capture_interval"), 2.0)
                self.assertEqual(store.get_setting("missing", "fallback"), "fallback")

    def test_tracker_persists_sessions_events_transitions_and_splits_on_idle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "flowback.db"
            monitor = _SequenceMonitor(
                [
                    (
                        ForegroundWindowInfo(
                            "Code.exe",
                            "Code.exe",
                            "sqlite_store.py - FlowBack - Visual Studio Code",
                            101,
                            "win32",
                            "windows_pywin32",
                        ),
                        2.0,
                    ),
                    (
                        ForegroundWindowInfo(
                            "chrome.exe",
                            "chrome.exe",
                            "FastAPI Docs - Google Chrome",
                            202,
                            "win32",
                            "windows_pywin32",
                        ),
                        5.0,
                    ),
                    # Long idle triggers a new session boundary
                    (
                        ForegroundWindowInfo(
                            "Code.exe",
                            "Code.exe",
                            "tracker.py - FlowBack - Visual Studio Code",
                            101,
                            "win32",
                            "windows_pywin32",
                        ),
                        600.0,
                    ),
                ]
            )
            config = AgentConfig(
                consent_given=True,
                capture_interval_seconds=2.0,
                idle_threshold_seconds=120.0,
                session_gap_seconds=300.0,
                db_path=db_path,
            )
            with SQLiteActivityStore(db_path) as store:
                tracker = ActivityTracker(config=config, monitor=monitor, sqlite_store=store)
                tracker.collect_once()
                tracker.collect_once()
                tracker.collect_once()
                tracker.close_current_session()

                summary = store.get_summary()
                self.assertEqual(summary["sessions"], 2)
                self.assertEqual(summary["activity_events"], 3)
                self.assertEqual(summary["app_transitions"], 1)
                self.assertEqual(summary["active_seconds"], 4)
                self.assertEqual(summary["idle_seconds"], 2)

                sessions = store.list_sessions()
                self.assertTrue(any(s["primary_project"] == "FlowBack" for s in sessions))

                transitions = store.list_transitions()
                self.assertEqual(transitions[0]["from_app"], "Code.exe")
                self.assertEqual(transitions[0]["to_app"], "chrome.exe")

                store.delete_history()
                empty_summary = store.get_summary()
                self.assertEqual(empty_summary["sessions"], 0)
                self.assertEqual(empty_summary["activity_events"], 0)


if __name__ == "__main__":
    unittest.main()
