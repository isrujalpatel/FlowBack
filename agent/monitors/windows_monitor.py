"""Production Windows monitor using psutil and pywin32 (win32gui/win32process/win32api)."""

from __future__ import annotations

import logging
from typing import Any, List, Optional

from agent.monitors.base import ForegroundWindowInfo, PlatformMonitor

logger = logging.getLogger(__name__)


class WindowsMonitor(PlatformMonitor):
    """Captures foreground window, process list, and idle time on Windows."""

    platform_name = "win32"
    source_mode = "windows_pywin32"

    def __init__(
        self,
        win32gui_mod: Optional[Any] = None,
        win32process_mod: Optional[Any] = None,
        win32api_mod: Optional[Any] = None,
        psutil_mod: Optional[Any] = None,
    ) -> None:
        if win32gui_mod is None or win32process_mod is None or win32api_mod is None:
            try:
                import win32api  # type: ignore
                import win32gui  # type: ignore
                import win32process  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "pywin32 is required on Windows. Install requirements-phase1.txt."
                ) from exc
            win32gui_mod = win32gui_mod or win32gui
            win32process_mod = win32process_mod or win32process
            win32api_mod = win32api_mod or win32api

        if psutil_mod is None:
            try:
                import psutil  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "psutil is required for process detection. Install requirements-phase1.txt."
                ) from exc
            psutil_mod = psutil

        self._win32gui = win32gui_mod
        self._win32process = win32process_mod
        self._win32api = win32api_mod
        self._psutil = psutil_mod

    def get_foreground_window(self) -> Optional[ForegroundWindowInfo]:
        hwnd = self._win32gui.GetForegroundWindow()
        if not hwnd:
            return None

        title = self._win32gui.GetWindowText(hwnd) or ""
        _, pid = self._win32process.GetWindowThreadProcessId(hwnd)
        exe_name = ""
        app_name = "unknown"

        if pid and pid > 0:
            try:
                proc = self._psutil.Process(pid)
                exe_name = proc.name()
                app_name = exe_name
            except Exception as exc:
                logger.debug("Could not resolve process metadata for pid=%s: %s", pid, exc)

        return ForegroundWindowInfo(
            app_name=app_name,
            exe_name=exe_name,
            window_title=title,
            pid=pid if pid and pid > 0 else None,
            platform=self.platform_name,
            source_mode=self.source_mode,
        )

    def get_idle_seconds(self) -> float:
        """Use Windows GetLastInputInfo to measure idle duration without capturing input."""
        try:
            last_input_ms = self._win32api.GetLastInputInfo()
            tick_count_ms = self._win32api.GetTickCount()
            elapsed_ms = (tick_count_ms - last_input_ms) & 0xFFFFFFFF
            return max(0.0, elapsed_ms / 1000.0)
        except Exception as exc:
            logger.debug("Could not read idle seconds on Windows: %s", exc)
            return 0.0

    def get_running_processes(self, limit: int = 25) -> List[str]:
        seen = set()
        names: List[str] = []
        for proc in self._psutil.process_iter(["name"]):
            try:
                name = (proc.info.get("name") or "").strip()
            except Exception:
                continue
            if name and name not in seen:
                seen.add(name)
                names.append(name)
                if len(names) >= limit:
                    break
        return sorted(names)
