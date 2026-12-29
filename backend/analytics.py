"""Analytics, filtering, time-bucketed reports, and CSV export (Phase 7)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from agent.sqlite_store import SQLiteActivityStore


@dataclass
class AnalyticsFilter:
    start_date: Optional[str] = None  # YYYY-MM-DD or ISO-8601
    end_date: Optional[str] = None    # YYYY-MM-DD or ISO-8601
    app_name: Optional[str] = None
    project: Optional[str] = None
    category: Optional[str] = None


def _build_where_clause(flt: Optional[AnalyticsFilter]) -> Tuple[str, List[Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if flt is None:
        return "", params

    if flt.start_date:
        clauses.append("e.started_at >= ?")
        params.append(flt.start_date)
    if flt.end_date:
        end_val = flt.end_date if "T" in flt.end_date else f"{flt.end_date}T23:59:59.999999+00:00"
        clauses.append("e.started_at <= ?")
        params.append(end_val)
    if flt.app_name:
        clauses.append("LOWER(e.app_name) = LOWER(?)")
        params.append(flt.app_name.strip())
    if flt.project:
        clauses.append("LOWER(COALESCE(e.project_path, '')) LIKE LOWER(?)")
        params.append(f"%{flt.project.strip()}%")
    if flt.category:
        clauses.append("LOWER(COALESCE(a.category, 'uncategorized')) = LOWER(?)")
        params.append(flt.category.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params


def _bucket_key(iso_ts: str, granularity: str) -> str:
    dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    if granularity == "daily":
        return dt.strftime("%Y-%m-%d")
    if granularity == "weekly":
        iso_year, iso_week, _ = dt.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    if granularity == "monthly":
        return dt.strftime("%Y-%m")
    raise ValueError("granularity must be 'daily', 'weekly', or 'monthly'")


class AnalyticsService:
    """Computes measured vs. estimated reports from local SQLite activity_events."""

    @staticmethod
    def _fetch_events(store: SQLiteActivityStore, flt: Optional[AnalyticsFilter]) -> List[Dict[str, Any]]:
        where_sql, params = _build_where_clause(flt)
        rows = store._conn.execute(
            f"""
            SELECT e.id, e.session_id, e.app_name, e.exe_name, e.window_title,
                   e.project_path, e.started_at, e.ended_at, e.duration_seconds,
                   e.idle_seconds, e.is_active, e.is_measured, e.is_redacted,
                   COALESCE(a.category, 'uncategorized') AS category
            FROM activity_events e
            LEFT JOIN apps a ON e.app_id = a.id
            {where_sql}
            ORDER BY e.started_at ASC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def get_report(
        store: SQLiteActivityStore,
        granularity: str = "daily",
        flt: Optional[AnalyticsFilter] = None,
    ) -> Dict[str, Any]:
        if granularity not in {"daily", "weekly", "monthly"}:
            raise ValueError("granularity must be 'daily', 'weekly', or 'monthly'")

        events = AnalyticsService._fetch_events(store, flt)
        buckets: Dict[str, Dict[str, Any]] = {}
        total_measured = 0.0
        total_estimated = 0.0

        for ev in events:
            period = _bucket_key(ev["started_at"], granularity)
            b = buckets.setdefault(
                period,
                {
                    "period": period,
                    "active_seconds": 0.0,
                    "idle_seconds": 0.0,
                    "measured_seconds": 0.0,
                    "estimated_seconds": 0.0,
                    "events": 0,
                    "_apps": set(),
                    "_projects": set(),
                },
            )
            dur = float(ev["duration_seconds"])
            if ev["is_active"]:
                b["active_seconds"] += dur
            else:
                b["idle_seconds"] += dur

            if ev["is_measured"]:
                b["measured_seconds"] += dur
                total_measured += dur
            else:
                b["estimated_seconds"] += dur
                total_estimated += dur

            b["events"] += 1
            b["_apps"].add(ev["app_name"])
            if ev["project_path"]:
                b["_projects"].add(ev["project_path"])

        series: List[Dict[str, Any]] = []
        for period in sorted(buckets.keys()):
            b = buckets[period]
            series.append(
                {
                    "period": b["period"],
                    "active_seconds": round(b["active_seconds"], 2),
                    "idle_seconds": round(b["idle_seconds"], 2),
                    "measured_seconds": round(b["measured_seconds"], 2),
                    "estimated_seconds": round(b["estimated_seconds"], 2),
                    "events": b["events"],
                    "distinct_apps": len(b["_apps"]),
                    "distinct_projects": len(b["_projects"]),
                }
            )

        return {
            "granularity": granularity,
            "is_synthetic": False,
            "measurement_breakdown": {
                "measured_seconds": round(total_measured, 2),
                "estimated_seconds": round(total_estimated, 2),
            },
            "series": series,
        }

    @staticmethod
    def get_app_breakdown(
        store: SQLiteActivityStore,
        flt: Optional[AnalyticsFilter] = None,
    ) -> List[Dict[str, Any]]:
        where_sql, params = _build_where_clause(flt)
        rows = store._conn.execute(
            f"""
            SELECT e.app_name,
                   COALESCE(a.category, 'uncategorized') AS category,
                   COUNT(*) AS event_count,
                   ROUND(SUM(CASE WHEN e.is_active = 1 THEN e.duration_seconds ELSE 0 END), 2) AS active_seconds,
                   ROUND(SUM(CASE WHEN e.is_active = 0 THEN e.duration_seconds ELSE 0 END), 2) AS idle_seconds,
                   ROUND(SUM(CASE WHEN e.is_measured = 1 THEN e.duration_seconds ELSE 0 END), 2) AS measured_seconds,
                   ROUND(SUM(CASE WHEN e.is_measured = 0 THEN e.duration_seconds ELSE 0 END), 2) AS estimated_seconds
            FROM activity_events e
            LEFT JOIN apps a ON e.app_id = a.id
            {where_sql}
            GROUP BY e.app_name, COALESCE(a.category, 'uncategorized')
            ORDER BY (active_seconds + idle_seconds) DESC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def get_project_breakdown(
        store: SQLiteActivityStore,
        flt: Optional[AnalyticsFilter] = None,
    ) -> List[Dict[str, Any]]:
        where_sql, params = _build_where_clause(flt)
        rows = store._conn.execute(
            f"""
            SELECT COALESCE(e.project_path, 'Unassigned') AS project_path,
                   COUNT(*) AS event_count,
                   ROUND(SUM(CASE WHEN e.is_active = 1 THEN e.duration_seconds ELSE 0 END), 2) AS active_seconds,
                   ROUND(SUM(CASE WHEN e.is_measured = 1 THEN e.duration_seconds ELSE 0 END), 2) AS measured_seconds,
                   ROUND(SUM(CASE WHEN e.is_measured = 0 THEN e.duration_seconds ELSE 0 END), 2) AS estimated_seconds
            FROM activity_events e
            LEFT JOIN apps a ON e.app_id = a.id
            {where_sql}
            GROUP BY COALESCE(e.project_path, 'Unassigned')
            ORDER BY active_seconds DESC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def get_timeline(
        store: SQLiteActivityStore,
        flt: Optional[AnalyticsFilter] = None,
        limit: int = 100,
    ) -> Dict[str, Any]:
        events = AnalyticsService._fetch_events(store, flt)
        transitions = store.list_transitions(limit=limit)
        return {
            "events": events[-limit:],
            "transitions": transitions,
        }

    @staticmethod
    def export_csv(
        store: SQLiteActivityStore,
        granularity: str = "daily",
        flt: Optional[AnalyticsFilter] = None,
    ) -> str:
        report = AnalyticsService.get_report(store, granularity=granularity, flt=flt)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "period",
                "active_seconds",
                "idle_seconds",
                "measured_seconds",
                "estimated_seconds",
                "events",
                "distinct_apps",
                "distinct_projects",
            ]
        )
        for row in report["series"]:
            writer.writerow(
                [
                    row["period"],
                    row["active_seconds"],
                    row["idle_seconds"],
                    row["measured_seconds"],
                    row["estimated_seconds"],
                    row["events"],
                    row["distinct_apps"],
                    row["distinct_projects"],
                ]
            )
        return buf.getvalue()
