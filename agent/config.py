"""Configuration for the FlowBack Phase 1 desktop monitoring agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List


DEFAULT_APP_CATEGORIES: Dict[str, str] = {
    "code": "development",
    "code.exe": "development",
    "pycharm64.exe": "development",
    "windowsterminal.exe": "development",
    "powershell.exe": "development",
    "cmd.exe": "development",
    "terminal": "development",
    "iterm2": "development",
    "chrome.exe": "browser",
    "msedge.exe": "browser",
    "firefox.exe": "browser",
    "google chrome": "browser",
    "safari": "browser",
    "explorer.exe": "files",
    "finder": "files",
    "slack.exe": "communication",
    "teams.exe": "communication",
    "discord.exe": "communication",
    "steam.exe": "gaming",
    "epicgameslauncher.exe": "gaming",
    "valorant.exe": "gaming",
    "valorant-win64-shipping.exe": "gaming",
    "minecraft.exe": "gaming",
    "robloxplayerbeta.exe": "gaming",
    "cs2.exe": "gaming",
}


DEFAULT_EXCLUDED_APPS: List[str] = [
    "1password.exe",
    "bitwarden.exe",
    "keepass.exe",
    "keychain access",
    "credentialuibroker.exe",
]


@dataclass
class AgentConfig:
    """User-configurable settings for local monitoring."""

    consent_given: bool = False
    paused: bool = False
    capture_interval_seconds: float = 2.0
    idle_threshold_seconds: float = 120.0
    session_gap_seconds: float = 300.0
    device_id: str = "local-device"
    output_path: Path = field(default_factory=lambda: Path.home() / ".flowback" / "phase1_activity.jsonl")
    db_path: Path = field(default_factory=lambda: Path.home() / ".flowback" / "flowback.db")
    excluded_apps: List[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDED_APPS))
    app_categories: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_APP_CATEGORIES))
    collect_running_processes: bool = True

    def validate(self) -> None:
        if self.capture_interval_seconds < 0.5:
            raise ValueError("capture_interval_seconds must be >= 0.5")
        if self.idle_threshold_seconds < 5.0:
            raise ValueError("idle_threshold_seconds must be >= 5.0")
        if self.session_gap_seconds < 10.0:
            raise ValueError("session_gap_seconds must be >= 10.0")
