"""Core Phase 1 tracking loop with consent, pause, privacy, and transitions."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Optional

from agent.config import AgentConfig
from agent.monitors.base import ActivitySample, PlatformMonitor
from agent.privacy import is_excluded_app, sanitize_window_title
from agent.sqlite_store import SQLiteActivityStore
from agent.storage import JsonlActivityStore
from agent.workspace_capture import capture_workspace_context

logger = logging.getLogger(__name__)


class ActivityTracker:
    """Polls a PlatformMonitor and writes privacy-filtered samples to SQLite and/or JSONL."""

    def __init__(
        self,
        config: AgentConfig,
        monitor: PlatformMonitor,
        store: Optional[JsonlActivityStore] = None,
        sqlite_store: Optional[SQLiteActivityStore] = None,
    ) -> None:
        config.validate()
        self.config = config
        self.monitor = monitor
        self.store = store
        self.sqlite_store = sqlite_store
        self._last_app: Optional[str] = None
        self._current_session_id: Optional[str] = None
        self._last_event_ts: Optional[datetime] = None

    def _categorize(self, app_name: str, exe_name: str) -> str:
        for candidate in (exe_name.lower(), app_name.lower()):
            if candidate in self.config.app_categories:
                return self.config.app_categories[candidate]
        return "uncategorized"

    def _ensure_session(self, now_dt: datetime, idle_seconds: float, project_hint: Optional[str]) -> Optional[str]:
        if self.sqlite_store is None:
            return None

        should_split = False
        if self._current_session_id is not None:
            if idle_seconds >= self.config.session_gap_seconds:
                should_split = True
            elif self._last_event_ts is not None:
                gap = (now_dt - self._last_event_ts).total_seconds()
                if gap >= self.config.session_gap_seconds:
                    should_split = True

        if should_split and self._current_session_id is not None:
            self.sqlite_store.close_session(self._current_session_id, ended_at=self._last_event_ts.isoformat() if self._last_event_ts else now_dt.isoformat())
            self._current_session_id = None
            self._last_app = None

        if self._current_session_id is None:
            self._current_session_id = self.sqlite_store.start_session(
                device_id=self.config.device_id,
                started_at=now_dt.isoformat(),
                primary_project=project_hint,
            )
        return self._current_session_id

    def close_current_session(self) -> None:
        if self.sqlite_store is not None and self._current_session_id is not None:
            ended = self._last_event_ts.isoformat() if self._last_event_ts else datetime.now(timezone.utc).isoformat()
            self.sqlite_store.close_session(self._current_session_id, ended_at=ended)
            self._current_session_id = None

    def collect_once(self) -> Optional[ActivitySample]:
        """Collect and persist a single sample if consent is granted and not paused."""
        if not self.config.consent_given:
            raise PermissionError("Explicit user consent is required before monitoring.")
        if self.config.paused:
            logger.info("Monitoring is paused; skipping sample.")
            return None

        fg = self.monitor.get_foreground_window()
        if fg is None:
            return None

        if is_excluded_app(fg.app_name, fg.exe_name, self.config.excluded_apps):
            logger.info("Skipping excluded application: %s", fg.app_name)
            return None

        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        title, was_redacted = sanitize_window_title(fg.window_title)
        idle_seconds = round(self.monitor.get_idle_seconds(), 2)
        is_active = idle_seconds < self.config.idle_threshold_seconds
        category = self._categorize(fg.app_name, fg.exe_name)

        ws_ctx = (
            capture_workspace_context(fg.app_name, fg.exe_name, title, pid=fg.pid)
            if not was_redacted
            else None
        )
        project_hint = (ws_ctx.project_path or ws_ctx.project_name) if ws_ctx is not None else None

        session_id = self._ensure_session(now_dt=now_dt, idle_seconds=idle_seconds, project_hint=project_hint)

        transition_from = None
        if self._last_app is not None and self._last_app != fg.app_name:
            transition_from = self._last_app
        self._last_app = fg.app_name

        procs = (
            self.monitor.get_running_processes(limit=25)
            if self.config.collect_running_processes
            else []
        )

        sample = ActivitySample(
            timestamp=now_iso,
            platform=fg.platform,
            source_mode=fg.source_mode,
            app_name=fg.app_name,
            exe_name=fg.exe_name,
            window_title=title,
            category=category,
            pid=fg.pid,
            idle_seconds=idle_seconds,
            is_active=is_active,
            is_measured=True,
            is_redacted=was_redacted,
            transition_from=transition_from,
            running_process_count=len(procs),
            running_process_sample=procs[:10],
        )

        if self.store is not None:
            self.store.append(sample)

        if self.sqlite_store is not None and session_id is not None:
            app_id = self.sqlite_store.upsert_app(
                exe_name=fg.exe_name or fg.app_name,
                display_name=fg.app_name,
                category=category,
                is_excluded=False,
            )
            duration_s = self.config.capture_interval_seconds
            self.sqlite_store.record_activity_event(
                session_id=session_id,
                app_id=app_id,
                app_name=fg.app_name,
                exe_name=fg.exe_name,
                window_title=title,
                project_path=project_hint,
                started_at=now_iso,
                ended_at=now_iso,
                duration_seconds=duration_s,
                idle_seconds=idle_seconds,
                is_active=is_active,
                platform=fg.platform,
                source_mode=fg.source_mode,
                is_measured=True,
                is_redacted=was_redacted,
            )
            self.sqlite_store.update_session_progress(
                session_id=session_id,
                ended_at=now_iso,
                add_active_seconds=duration_s if is_active else 0.0,
                add_idle_seconds=0.0 if is_active else duration_s,
                primary_project=project_hint,
            )
            if transition_from is not None:
                self.sqlite_store.record_transition(
                    session_id=session_id,
                    from_app=transition_from,
                    to_app=fg.app_name,
                    transitioned_at=now_iso,
                )

        self._last_event_ts = now_dt
        return sample

    def run(self, duration_seconds: Optional[float] = None) -> int:
        """Continuously poll until interrupted or duration_seconds elapses."""
        if not self.config.consent_given:
            raise PermissionError("Explicit user consent is required before monitoring.")

        started = time.monotonic()
        collected = 0
        try:
            while True:
                sample = self.collect_once()
                if sample is not None:
                    collected += 1
                    logger.info(
                        "[%s] app=%s category=%s idle=%.1fs active=%s redacted=%s",
                        sample.source_mode,
                        sample.app_name,
                        sample.category,
                        sample.idle_seconds,
                        sample.is_active,
                        sample.is_redacted,
                    )
                if duration_seconds is not None and (time.monotonic() - started) >= duration_seconds:
                    break
                time.sleep(self.config.capture_interval_seconds)
        except KeyboardInterrupt:
            logger.info("Monitoring stopped by user.")
        finally:
            self.close_current_session()
        return collected
