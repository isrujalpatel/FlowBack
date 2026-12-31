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
            if env_token:
                self.api_token = env_token
            else:
                self.api_token = self._load_or_create_persistent_token()

    def _load_or_create_persistent_token(self) -> str:
        token_file = self.db_path.parent / "local_token.txt"
        try:
            if token_file.exists():
                existing = token_file.read_text(encoding="utf-8").strip()
                if existing:
                    return existing
            token_file.parent.mkdir(parents=True, exist_ok=True)
            generated = secrets.token_urlsafe(32)
            token_file.write_text(generated, encoding="utf-8")
            try:
                os.chmod(token_file, 0o600)
            except OSError:
                pass
            return generated
        except OSError:
            return secrets.token_urlsafe(32)
