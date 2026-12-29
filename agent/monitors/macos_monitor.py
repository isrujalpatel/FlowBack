"""Development-only macOS monitor adapter.

NOTE: This adapter exists solely so the FlowBack agent loop, privacy filters,
and storage pipeline can be smoke-tested on macOS during development. It is NOT
a substitute for verifying real Windows pywin32 capture on Windows 10/11.
"""

from __future__ import annotations

import logging
import subprocess
from typing import List, Optional

from agent.monitors.base import ForegroundWindowInfo, PlatformMonitor

logger = logging.getLogger(__name__)


class MacOSDevMonitor(PlatformMonitor):
    """Captures active macOS app name/title via AppleScript for dev testing."""

    platform_name = "darwin"
    source_mode = "macos_dev_osascript"

    def get_foreground_window(self) -> Optional[ForegroundWindowInfo]:
        script = (
            'tell application "System Events"\n'
            '  set frontApp to first application process whose frontmost is true\n'
            '  set appName to name of frontApp\n'
            '  set appPid to unix id of frontApp\n'
            '  set winTitle to ""\n'
            '  try\n'
            '    set winTitle to name of front window of frontApp\n'
            '  end try\n'
            '  return appName & "\t" & appPid & "\t" & winTitle\n'
            'end tell'
        )
        try:
            proc = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return None
            parts = proc.stdout.strip().split("\t", 2)
            app_name = parts[0] if len(parts) > 0 else "unknown"
            pid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
            title = parts[2] if len(parts) > 2 else ""
            return ForegroundWindowInfo(
                app_name=app_name,
                exe_name=app_name,
                window_title=title,
                pid=pid,
                platform=self.platform_name,
                source_mode=self.source_mode,
            )
        except Exception as exc:
            logger.debug("macOS dev monitor failed to read foreground window: %s", exc)
            return None

    def get_idle_seconds(self) -> float:
        try:
            proc = subprocess.run(
                ["ioreg", "-c", "IOHIDSystem"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            for line in proc.stdout.splitlines():
                if "HIDIdleTime" in line and "=" in line:
                    raw = line.split("=")[-1].strip()
                    return max(0.0, int(raw) / 1_000_000_000.0)
        except Exception as exc:
            logger.debug("macOS dev monitor could not read idle time: %s", exc)
        return 0.0

    def get_running_processes(self, limit: int = 25) -> List[str]:
        try:
            proc = subprocess.run(
                ["ps", "-axo", "comm="],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            seen = set()
            names: List[str] = []
            for line in proc.stdout.splitlines():
                name = line.strip().split("/")[-1]
                if name and name not in seen:
                    seen.add(name)
                    names.append(name)
                    if len(names) >= limit:
                        break
            return sorted(names)
        except Exception as exc:
            logger.debug("macOS dev monitor could not list processes: %s", exc)
            return []
