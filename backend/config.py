"""Configuration and token management for the local FlowBack API."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import List


DEFAULT_ALLOWED_ORIGINS: List[str] = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "tauri://localhost",
    "http://tauri.localhost",
]


@dataclass
class LocalAPIConfig:
    host: str = "127.0.0.1"
    port: int = 8000
    db_path: Path = field(default_factory=lambda: Path.home() / ".flowback" / "flowback.db")
    api_token: str = ""
    allowed_origins: List[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_ORIGINS))

    def __post_init__(self) -> None:
        if self.host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(
                f"Refusing to bind local FlowBack API to non-loopback host '{self.host}'. "
                "The local agent must never be exposed directly to the public internet."
            )
        if not self.api_token:
            env_token = os.getenv("FLOWBACK_LOCAL_TOKEN", "").strip()
            self.api_token = env_token or secrets.token_urlsafe(32)
