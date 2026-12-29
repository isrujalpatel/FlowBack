"""Entry point for running the local FlowBack FastAPI server on 127.0.0.1."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn

from backend.app import create_app
from backend.config import LocalAPIConfig


def main() -> None:
    db_path = Path(os.getenv("FLOWBACK_DB_PATH", str(Path.home() / ".flowback" / "flowback.db")))
    port = int(os.getenv("FLOWBACK_LOCAL_PORT", "8000"))
    cfg = LocalAPIConfig(host="127.0.0.1", port=port, db_path=db_path)
    app = create_app(cfg)
    if not os.getenv("FLOWBACK_LOCAL_TOKEN"):
        print(f"[FlowBack Local API] Ephemeral session token: {cfg.api_token}")
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")


if __name__ == "__main__":
    main()
