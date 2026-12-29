"""Factory selecting the appropriate OS monitoring adapter."""

from __future__ import annotations

import logging
import sys

from agent.monitors.base import PlatformMonitor

logger = logging.getLogger(__name__)


def create_monitor() -> PlatformMonitor:
    if sys.platform == "win32":
        from agent.monitors.windows_monitor import WindowsMonitor

        return WindowsMonitor()

    if sys.platform == "darwin":
        from agent.monitors.macos_monitor import MacOSDevMonitor

        logger.warning(
            "Running macOS development monitor adapter (%s). "
            "Real Windows pywin32 verification still requires Windows 10/11.",
            MacOSDevMonitor.source_mode,
        )
        return MacOSDevMonitor()

    raise NotImplementedError(
        f"Unsupported platform '{sys.platform}'. FlowBack targets Windows (win32); "
        "macOS (darwin) is supported for development smoke tests only."
    )
