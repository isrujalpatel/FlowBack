"""Unified FlowBack local service launcher for PyInstaller & Tauri sidecar."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import uvicorn

from agent.config import AgentConfig
from agent.monitors.factory import create_monitor
from agent.sqlite_store import SQLiteActivityStore
from agent.tracker import ActivityTracker
from backend.app import create_app
from backend.config import LocalAPIConfig


def _run_agent_loop(db_path: Path) -> None:
    if os.getenv("FLOWBACK_CONSENT", "false").lower() != "true":
        return
    cfg = AgentConfig(consent_given=True, db_path=db_path)
    monitor = create_monitor()
    with SQLiteActivityStore(db_path) as store:
        tracker = ActivityTracker(config=cfg, monitor=monitor, sqlite_store=store)
        tracker.run()


def main() -> None:
    data_dir = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / ".flowback"
    db_path = Path(os.getenv("FLOWBACK_DB_PATH", str(data_dir / "flowback.db")))
    port = int(os.getenv("FLOWBACK_LOCAL_PORT", "8000"))

    api_cfg = LocalAPIConfig(host="127.0.0.1", port=port, db_path=db_path)
    app = create_app(api_cfg)

    agent_thread = threading.Thread(target=_run_agent_loop, args=(db_path,), daemon=True)
    agent_thread.start()

    uvicorn.run(app, host=api_cfg.host, port=api_cfg.port, log_level="info")


if __name__ == "__main__":
    main()
