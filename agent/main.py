"""CLI entry point for FlowBack Phase 1 desktop monitoring agent."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Optional, Sequence

from agent.config import AgentConfig
from agent.monitors.factory import create_monitor
from agent.sqlite_store import SQLiteActivityStore
from agent.storage import JsonlActivityStore
from agent.tracker import ActivityTracker


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flowback-agent",
        description="FlowBack local-first foreground-activity monitor (explicit consent required).",
    )
    parser.add_argument(
        "--consent",
        action="store_true",
        help="Confirm explicit user consent to capture active window metadata locally.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Polling interval in seconds (default: 2.0, minimum: 0.5).",
    )
    parser.add_argument(
        "--idle-threshold",
        type=float,
        default=120.0,
        help="Seconds of inactivity before marking user idle (default: 120.0).",
    )
    parser.add_argument(
        "--session-gap",
        type=float,
        default=300.0,
        help="Seconds of idle/gap before splitting into a new session (default: 300.0).",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=None,
        help="Optional duration in seconds before stopping automatically.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path.home() / ".flowback" / "flowback.db",
        help="Primary local SQLite database path.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional legacy JSONL export path (in addition to SQLite).",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Additional application/executable name to exclude (repeatable).",
    )
    parser.add_argument(
        "--show-summary",
        action="store_true",
        help="Print measured summary counts from the local SQLite database and exit.",
    )
    parser.add_argument(
        "--delete-history",
        action="store_true",
        help="Delete local activity history from SQLite (and JSONL if --output given) and exit.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    sqlite_store = SQLiteActivityStore(args.db)
    jsonl_store = JsonlActivityStore(args.output) if args.output is not None else None

    try:
        if args.delete_history:
            sqlite_store.delete_history()
            if jsonl_store is not None:
                jsonl_store.delete_history()
            print("History deleted.")
            return 0

        if args.show_summary:
            print(json.dumps(sqlite_store.get_summary(), indent=2))
            return 0

        if not args.consent:
            parser.error("Explicit consent is required. Re-run with --consent to start monitoring.")

        config = AgentConfig(
            consent_given=True,
            capture_interval_seconds=args.interval,
            idle_threshold_seconds=args.idle_threshold,
            session_gap_seconds=args.session_gap,
            db_path=args.db,
            output_path=args.output or (Path.home() / ".flowback" / "phase1_activity.jsonl"),
        )
        if args.exclude:
            config.excluded_apps.extend(args.exclude)

        monitor = create_monitor()
        tracker = ActivityTracker(
            config=config,
            monitor=monitor,
            store=jsonl_store,
            sqlite_store=sqlite_store,
        )
        count = tracker.run(duration_seconds=args.duration)
        print(f"Captured {count} samples to SQLite DB {args.db}")
        return 0
    finally:
        sqlite_store.close()


if __name__ == "__main__":
    raise SystemExit(main())
