"""Abstract interfaces and data models for platform activity monitors."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class ForegroundWindowInfo:
    """Measured foreground application metadata (never keystrokes or screenshots)."""

    app_name: str
    exe_name: str
    window_title: str
    pid: Optional[int]
    platform: str
    source_mode: str


@dataclass
class ActivitySample:
    """Single timestamped activity sample persisted locally."""

    timestamp: str
    platform: str
    source_mode: str
    app_name: str
    exe_name: str
    window_title: str
    category: str
    pid: Optional[int]
    idle_seconds: float
    is_active: bool
    is_measured: bool = True
    is_redacted: bool = False
    transition_from: Optional[str] = None
    running_process_count: int = 0
    running_process_sample: List[str] = field(default_factory=list)


class PlatformMonitor(ABC):
    """Interface implemented by OS-specific monitoring adapters."""

    platform_name: str
    source_mode: str

    @abstractmethod
    def get_foreground_window(self) -> Optional[ForegroundWindowInfo]:
        """Return metadata for the current foreground window, or None if unavailable."""

    @abstractmethod
    def get_idle_seconds(self) -> float:
        """Return seconds since the last user input event (time only, never input content)."""

    @abstractmethod
    def get_running_processes(self, limit: int = 25) -> List[str]:
        """Return a deduplicated sample of running process names."""
