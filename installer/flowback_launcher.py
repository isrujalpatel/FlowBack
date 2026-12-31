"""Unified FlowBack local service launcher for PyInstaller & Tauri sidecar."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path

import uvicorn

from agent.config import AgentConfig, DEFAULT_EXCLUDED_APPS
from agent.monitors.factory import create_monitor
from agent.snapshots import SnapshotManager
from agent.sqlite_store import SQLiteActivityStore
from agent.tracker import ActivityTracker
from backend.app import create_app
from backend.config import LocalAPIConfig

logger = logging.getLogger(__name__)


def _configure_stdio_and_logging(log_dir: Path):
    """Prevent PyInstaller console=False crashes where sys.stdout/stderr are None."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "service.log"
    fh = open(log_file, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = fh
    if sys.stderr is None:
        sys.stderr = fh
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8")],
        force=True,
    )
    return fh


def _run_agent_loop(db_path: Path) -> None:
    """Poll SQLite consent/pause settings and capture activity once consent is granted."""
    monitor = None
    tracker = None
    last_snapshot_ts = time.monotonic()

    with SQLiteActivityStore(db_path) as store:
        if os.getenv("FLOWBACK_CONSENT", "false").lower() == "true":
            store.set_setting("monitoring_consent", True)

        while True:
            consent = bool(store.get_setting("monitoring_consent", False))
            paused = bool(store.get_setting("monitoring_paused", False))
            interval = float(store.get_setting("capture_interval_seconds", 2.0))
            excluded = store.get_setting("excluded_apps", list(DEFAULT_EXCLUDED_APPS))

            if not consent or paused:
                if tracker is not None:
                    tracker.close_current_session()
                time.sleep(1.5)
                continue

            if monitor is None:
                try:
                    monitor = create_monitor()
                except Exception as exc:
                    logger.warning("Could not initialize monitor: %s", exc)
                    time.sleep(5.0)
                    continue

            cfg = AgentConfig(
                consent_given=True,
                paused=False,
                capture_interval_seconds=max(0.5, interval),
                db_path=db_path,
                excluded_apps=list(excluded),
            )
            if tracker is None:
                tracker = ActivityTracker(config=cfg, monitor=monitor, sqlite_store=store)
            else:
                tracker.config = cfg

            try:
                tracker.collect_once()
                if (time.monotonic() - last_snapshot_ts) >= 900.0:
                    SnapshotManager.capture_from_session(store, trigger_type="periodic")
                    last_snapshot_ts = time.monotonic()
            except Exception as exc:
                logger.debug("Agent capture iteration error: %s", exc)

            time.sleep(cfg.capture_interval_seconds)


def main() -> None:
    data_dir = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / ".flowback"
    db_path = Path(os.getenv("FLOWBACK_DB_PATH", str(data_dir / "flowback.db")))
    _configure_stdio_and_logging(db_path.parent)
    port = int(os.getenv("FLOWBACK_LOCAL_PORT", "8000"))

    api_cfg = LocalAPIConfig(host="127.0.0.1", port=port, db_path=db_path)
    app = create_app(api_cfg)

    agent_thread = threading.Thread(target=_run_agent_loop, args=(db_path,), daemon=True)
    agent_thread.start()

    uvicorn.run(app, host=api_cfg.host, port=api_cfg.port, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
