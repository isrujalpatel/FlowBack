"""Unit tests for FlowBack Phase 1 desktop monitoring agent."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import List, Optional

from agent.config import AgentConfig
from agent.monitors.base import ForegroundWindowInfo, PlatformMonitor
from agent.monitors.windows_monitor import WindowsMonitor
from agent.privacy import REDACTED_TITLE, is_excluded_app, sanitize_window_title
from agent.storage import JsonlActivityStore
from agent.tracker import ActivityTracker


class _FakeMonitor(PlatformMonitor):
    platform_name = "win32"
    source_mode = "windows_pywin32"

    def __init__(self, windows: List[Optional[ForegroundWindowInfo]], idle: float = 5.0) -> None:
        self._windows = list(windows)
        self._idle = idle

    def get_foreground_window(self) -> Optional[ForegroundWindowInfo]:
        if not self._windows:
            return None
        return self._windows.pop(0)

    def get_idle_seconds(self) -> float:
        return self._idle

    def get_running_processes(self, limit: int = 25) -> List[str]:
        return ["Code.exe", "explorer.exe"][:limit]


class TestPhase1PrivacyAndConfig(unittest.TestCase):
    def test_excluded_app_matching_case_insensitive(self) -> None:
        self.assertTrue(is_excluded_app("1Password", "1password.exe", ["1Password.exe"]))
        self.assertFalse(is_excluded_app("VS Code", "Code.exe", ["1Password.exe"]))

    def test_sensitive_titles_are_redacted(self) -> None:
        title, redacted = sanitize_window_title("Banking - Incognito - Google Chrome")
        self.assertTrue(redacted)
        self.assertEqual(title, REDACTED_TITLE)

        title2, redacted2 = sanitize_window_title("Enter your password - Sign In")
        self.assertTrue(redacted2)
        self.assertEqual(title2, REDACTED_TITLE)

    def test_normal_title_preserved(self) -> None:
        title, redacted = sanitize_window_title("tracker.py - FlowBack - Visual Studio Code")
        self.assertFalse(redacted)
        self.assertEqual(title, "tracker.py - FlowBack - Visual Studio Code")

    def test_config_validation_rejects_bad_interval(self) -> None:
        with self.assertRaises(ValueError):
            AgentConfig(capture_interval_seconds=0.1).validate()


class TestWindowsMonitorMocked(unittest.TestCase):
    def test_windows_monitor_extracts_foreground_and_idle(self) -> None:
        fake_win32gui = SimpleNamespace(
            GetForegroundWindow=lambda: 12345,
            GetWindowText=lambda hwnd: "main.py - FlowBack - Visual Studio Code" if hwnd == 12345 else "",
        )
        fake_win32process = SimpleNamespace(
            GetWindowThreadProcessId=lambda hwnd: (1, 4242),
        )
        fake_win32api = SimpleNamespace(
            GetLastInputInfo=lambda: 1000,
            GetTickCount=lambda: 11500,
        )

        class _FakeProc:
            def __init__(self, pid: int) -> None:
                self.pid = pid

            def name(self) -> str:
                return "Code.exe"

        fake_psutil = SimpleNamespace(
            Process=_FakeProc,
            process_iter=lambda attrs: [
                SimpleNamespace(info={"name": "explorer.exe"}),
                SimpleNamespace(info={"name": "Code.exe"}),
                SimpleNamespace(info={"name": "Code.exe"}),
            ],
        )

        mon = WindowsMonitor(
            win32gui_mod=fake_win32gui,
            win32process_mod=fake_win32process,
            win32api_mod=fake_win32api,
            psutil_mod=fake_psutil,
        )
        fg = mon.get_foreground_window()
        self.assertIsNotNone(fg)
        assert fg is not None
        self.assertEqual(fg.app_name, "Code.exe")
        self.assertEqual(fg.pid, 4242)
        self.assertEqual(fg.platform, "win32")
        self.assertEqual(fg.source_mode, "windows_pywin32")
        self.assertAlmostEqual(mon.get_idle_seconds(), 10.5)
        self.assertEqual(mon.get_running_processes(), ["Code.exe", "explorer.exe"])


class TestTrackerAndStorage(unittest.TestCase):
    def test_requires_consent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = JsonlActivityStore(Path(tmp) / "out.jsonl")
            tracker = ActivityTracker(AgentConfig(consent_given=False), _FakeMonitor([]), store)
            with self.assertRaises(PermissionError):
                tracker.collect_once()

    def test_transitions_privacy_and_delete_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "activity.jsonl"
            store = JsonlActivityStore(path)
            monitor = _FakeMonitor(
                [
                    ForegroundWindowInfo("Code.exe", "Code.exe", "app.py - VS Code", 100, "win32", "windows_pywin32"),
                    ForegroundWindowInfo("1password.exe", "1password.exe", "Vault", 200, "win32", "windows_pywin32"),
                    ForegroundWindowInfo("chrome.exe", "chrome.exe", "Docs - Incognito", 300, "win32", "windows_pywin32"),
                ],
                idle=12.34,
            )
            config = AgentConfig(consent_given=True, output_path=path)
            tracker = ActivityTracker(config=config, monitor=monitor, store=store)

            s1 = tracker.collect_once()
            s2 = tracker.collect_once()  # excluded
            s3 = tracker.collect_once()  # redacted title + transition

            self.assertIsNotNone(s1)
            self.assertIsNone(s2)
            self.assertIsNotNone(s3)
            assert s3 is not None
            self.assertEqual(s3.transition_from, "Code.exe")
            self.assertTrue(s3.is_redacted)
            self.assertEqual(s3.window_title, REDACTED_TITLE)

            rows = store.read_all()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["category"], "development")
            self.assertEqual(rows[1]["category"], "browser")
            self.assertTrue(store.delete_history())
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
