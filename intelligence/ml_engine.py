"""FlowBack Machine Learning Engine (Phase 8).

Uses scikit-learn (RandomForestClassifier, RandomForestRegressor, IsolationForest)
with chronological train/test splits, model versioning in SQLite, prediction
confidence, and an explicit data-insufficient state when real history is too small.
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import accuracy_score, mean_absolute_error
from sklearn.preprocessing import OrdinalEncoder

from agent.sqlite_store import SQLiteActivityStore

MIN_TRAINING_EVENTS = 30
MIN_DISTINCT_APPS = 2


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_feature_dataframe(store: SQLiteActivityStore) -> pd.DataFrame:
    """Load real, measured activity events chronologically and engineer ML features."""
    rows = store._conn.execute(
        """
        SELECT e.app_name, e.project_path, e.started_at, e.duration_seconds,
               e.idle_seconds, e.is_active
        FROM activity_events e
        LEFT JOIN sessions s ON e.session_id = s.id
        WHERE e.is_measured = 1 AND COALESCE(s.is_synthetic, 0) = 0
        ORDER BY e.started_at ASC
        """
    ).fetchall()

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame([dict(r) for r in rows])
    ts = pd.to_datetime(df["started_at"], utc=True, errors="coerce")
    df = df.assign(
        hour=ts.dt.hour.fillna(0).astype(int),
        weekday=ts.dt.weekday.fillna(0).astype(int),
        project_ctx=df["project_path"].fillna("Unassigned").astype(str),
        prev_app=df["app_name"].shift(1).fillna("__start__").astype(str),
        next_app=df["app_name"].shift(-1),
        duration_seconds=df["duration_seconds"].astype(float),
        idle_seconds=df["idle_seconds"].astype(float),
    )
    # Drop last row for next_app supervised target, keeping chronological order
    df = df.dropna(subset=["next_app"]).reset_index(drop=True)
    return df


class MLEngine:
    """Trains, versions, evaluates, and runs local scikit-learn models."""

    def __init__(self, models_dir: Optional[Path] = None) -> None:
        self.models_dir = Path(models_dir) if models_dir else (Path.home() / ".flowback" / "models")

    def check_data_readiness(self, store: SQLiteActivityStore) -> Dict[str, Any]:
        df = build_feature_dataframe(store)
        event_count = int(len(df))
        distinct_apps = int(df["app_name"].nunique()) if not df.empty else 0
        ready = event_count >= MIN_TRAINING_EVENTS and distinct_apps >= MIN_DISTINCT_APPS
        return {
            "ready": ready,
            "status": "ready" if ready else "data_insufficient",
            "available_events": event_count,
            "required_events": MIN_TRAINING_EVENTS,
            "distinct_apps": distinct_apps,
            "required_distinct_apps": MIN_DISTINCT_APPS,
        }

    def train(self, store: SQLiteActivityStore, min_events: int = MIN_TRAINING_EVENTS) -> Dict[str, Any]:
        df = build_feature_dataframe(store)
        distinct_apps = int(df["app_name"].nunique()) if not df.empty else 0
        if len(df) < min_events or distinct_apps < MIN_DISTINCT_APPS:
            return {
                "status": "data_insufficient",
                "trained": False,
                "available_events": int(len(df)),
                "required_events": min_events,
                "distinct_apps": distinct_apps,
                "required_distinct_apps": MIN_DISTINCT_APPS,
                "message": "Not enough real measured activity records to train models without fabrication.",
            }

        cat_cols = ["prev_app", "project_ctx", "app_name"]
        encoder = OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)
        encoded_cats = encoder.fit_transform(df[cat_cols])

        X = np.column_stack(
            [
                df["hour"].to_numpy(),
                df["weekday"].to_numpy(),
                df["idle_seconds"].to_numpy(),
                encoded_cats,
            ]
        )
        y_next_app = df["next_app"].to_numpy()
        y_duration = df["duration_seconds"].to_numpy()

        # Chronological 80/20 split (no future leakage)
        split_idx = max(1, int(len(df) * 0.8))
        if split_idx >= len(df):
            split_idx = len(df) - 1

        X_train, X_test = X[:split_idx], X[split_idx:]
        y_app_train, y_app_test = y_next_app[:split_idx], y_next_app[split_idx:]
        y_dur_train, y_dur_test = y_duration[:split_idx], y_duration[split_idx:]

        clf = RandomForestClassifier(n_estimators=50, random_state=42)
        clf.fit(X_train, y_app_train)
        app_preds = clf.predict(X_test)
        next_app_acc = float(accuracy_score(y_app_test, app_preds))

        reg = RandomForestRegressor(n_estimators=50, random_state=42)
        reg.fit(X_train, y_dur_train)
        dur_preds = reg.predict(X_test)
        duration_mae = float(mean_absolute_error(y_dur_test, dur_preds))

        iso = IsolationForest(contamination=0.05, random_state=42)
        iso.fit(X_train)
        anomaly_flags = iso.predict(X_test)
        anomaly_rate = float(np.mean(anomaly_flags == -1))

        version = datetime.now(timezone.utc).strftime("v%Y%m%d%H%M%S")
        self.models_dir.mkdir(parents=True, exist_ok=True)
        artifact_path = self.models_dir / f"flowback_ml_{version}.joblib"

        metrics = {
            "split_strategy": "chronological_80_20",
            "train_rows": int(len(X_train)),
            "test_rows": int(len(X_test)),
            "next_app_accuracy": round(next_app_acc, 4),
            "duration_mae_seconds": round(duration_mae, 4),
            "test_anomaly_rate": round(anomaly_rate, 4),
        }

        bundle = {
            "version": version,
            "encoder": encoder,
            "next_app_clf": clf,
            "duration_reg": reg,
            "anomaly_iso": iso,
            "metrics": metrics,
        }
        joblib.dump(bundle, artifact_path)

        model_id = str(uuid.uuid4())
        store._conn.execute("UPDATE ml_models SET is_active = 0")
        store._conn.execute(
            """
            INSERT INTO ml_models (
                id, model_name, version, trained_at, train_rows, metrics_json, artifact_path, is_active
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                model_id,
                "flowback_rf_iso_bundle",
                version,
                _utc_now_iso(),
                int(len(df)),
                json.dumps(metrics),
                str(artifact_path),
            ),
        )
        store._conn.commit()

        return {
            "status": "trained",
            "trained": True,
            "model_id": model_id,
            "version": version,
            "artifact_path": str(artifact_path),
            "metrics": metrics,
        }

    def _load_active_bundle(self, store: SQLiteActivityStore) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        row = store._conn.execute(
            "SELECT * FROM ml_models WHERE is_active = 1 ORDER BY trained_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        artifact = Path(row["artifact_path"])
        if not artifact.exists():
            return None
        return dict(row), joblib.load(artifact)

    def predict(
        self,
        store: SQLiteActivityStore,
        *,
        hour: int,
        weekday: int,
        current_app: str,
        prev_app: str = "__start__",
        project_ctx: str = "Unassigned",
        idle_seconds: float = 0.0,
    ) -> Dict[str, Any]:
        loaded = self._load_active_bundle(store)
        if loaded is None:
            readiness = self.check_data_readiness(store)
            return {
                "status": "data_insufficient",
                "message": "No trained model available yet. Collect more real activity and run training.",
                "readiness": readiness,
            }

        meta, bundle = loaded
        encoder: OrdinalEncoder = bundle["encoder"]
        clf: RandomForestClassifier = bundle["next_app_clf"]
        reg: RandomForestRegressor = bundle["duration_reg"]
        iso: IsolationForest = bundle["anomaly_iso"]

        cats = encoder.transform([[prev_app, project_ctx, current_app]])
        features = np.column_stack([[hour], [weekday], [idle_seconds], cats])

        probs = clf.predict_proba(features)[0]
        best_idx = int(np.argmax(probs))
        predicted_app = str(clf.classes_[best_idx])
        app_confidence = round(float(probs[best_idx]), 4)

        predicted_duration = max(0.0, round(float(reg.predict(features)[0]), 2))
        tree_preds = np.array([tree.predict(features)[0] for tree in reg.estimators_])
        duration_std = float(np.std(tree_preds))
        duration_confidence = round(1.0 / (1.0 + duration_std / max(1.0, predicted_duration)), 4)

        is_anomaly = bool(iso.predict(features)[0] == -1)
        anomaly_score = round(float(iso.decision_function(features)[0]), 4)

        # Recommend a previously captured workspace snapshot matching project context
        rec_row = store._conn.execute(
            """
            SELECT id, label, captured_at, payload_json
            FROM workspace_snapshots
            WHERE payload_json LIKE ?
            ORDER BY captured_at DESC
            LIMIT 1
            """,
            (f"%{project_ctx}%",),
        ).fetchone()
        recommended_workspace = (
            {
                "snapshot_id": rec_row["id"],
                "label": rec_row["label"],
                "captured_at": rec_row["captured_at"],
            }
            if rec_row is not None
            else None
        )

        return {
            "status": "ok",
            "model_version": meta["version"],
            "next_app": {
                "app_name": predicted_app,
                "confidence": app_confidence,
            },
            "duration_forecast": {
                "estimated_seconds": predicted_duration,
                "confidence": duration_confidence,
                "is_estimate": True,
            },
            "anomaly_detection": {
                "is_unusual": is_anomaly,
                "decision_score": anomaly_score,
            },
            "recommended_workspace": recommended_workspace,
        }

    @staticmethod
    def get_behavior_insights(
        store: SQLiteActivityStore,
        *,
        gaming_warning_hours: float = 4.0,
        daily_app_warning_hours: float = 6.0,
    ) -> Dict[str, Any]:
        """Compute measured time-distribution insights, where user left off, and overuse alerts."""
        rows = store._conn.execute(
            """
            SELECT e.app_name,
                   COALESCE(a.category, 'uncategorized') AS category,
                   e.project_path,
                   e.window_title,
                   e.started_at,
                   e.duration_seconds,
                   e.is_active
            FROM activity_events e
            LEFT JOIN apps a ON e.app_id = a.id
            LEFT JOIN sessions s ON e.session_id = s.id
            WHERE e.is_measured = 1 AND COALESCE(s.is_synthetic, 0) = 0
            ORDER BY e.started_at ASC
            """
        ).fetchall()

        last_session = store._conn.execute(
            """
            SELECT id, started_at, ended_at, active_seconds, idle_seconds, primary_project
            FROM sessions
            WHERE COALESCE(is_synthetic, 0) = 0
            ORDER BY started_at DESC
            LIMIT 1
            """
        ).fetchone()

        recent_tabs = store.list_browser_tabs()[:8]

        if not rows:
            return {
                "status": "data_insufficient",
                "is_measured": True,
                "message": "No measured activity recorded yet.",
                "where_you_left_off": {
                    "last_session": dict(last_session) if last_session else None,
                    "recent_tabs": recent_tabs,
                },
                "top_categories": [],
                "top_apps": [],
                "usage_alerts": [],
            }

        df = pd.DataFrame([dict(r) for r in rows])
        df["date"] = pd.to_datetime(df["started_at"], utc=True, errors="coerce").dt.strftime("%Y-%m-%d")
        df["hour"] = pd.to_datetime(df["started_at"], utc=True, errors="coerce").dt.hour

        cat_totals = (
            df.groupby("category")["duration_seconds"]
            .sum()
            .sort_values(ascending=False)
        )
        total_sec = float(df["duration_seconds"].sum()) or 1.0
        top_categories = [
            {
                "category": str(cat),
                "total_seconds": round(float(sec), 2),
                "hours": round(float(sec) / 3600.0, 2),
                "share_pct": round(float(sec) / total_sec * 100.0, 1),
            }
            for cat, sec in cat_totals.items()
        ]

        app_totals = (
            df.groupby(["app_name", "category"])["duration_seconds"]
            .sum()
            .sort_values(ascending=False)
            .head(8)
        )
        top_apps = [
            {
                "app_name": str(app),
                "category": str(cat),
                "total_seconds": round(float(sec), 2),
                "hours": round(float(sec) / 3600.0, 2),
            }
            for (app, cat), sec in app_totals.items()
        ]

        peak_hour = int(df.groupby("hour")["duration_seconds"].sum().idxmax())

        alerts: List[Dict[str, Any]] = []
        # Check daily gaming overuse (e.g. 6-10 hours gaming)
        gaming_df = df[df["category"] == "gaming"]
        if not gaming_df.empty:
            for day, sec in gaming_df.groupby("date")["duration_seconds"].sum().items():
                hrs = float(sec) / 3600.0
                if hrs >= gaming_warning_hours:
                    alerts.append(
                        {
                            "severity": "high" if hrs >= 6.0 else "warning",
                            "type": "excessive_gaming",
                            "date": str(day),
                            "hours": round(hrs, 2),
                            "message": (
                                f"High gaming time detected on {day}: {round(hrs, 2)} hours "
                                f"(threshold: {gaming_warning_hours}h). Consider taking a break or balancing focus work."
                            ),
                        }
                    )

        # Check single-app excessive daily duration
        for (day, app, cat), sec in (
            df.groupby(["date", "app_name", "category"])["duration_seconds"].sum().items()
        ):
            hrs = float(sec) / 3600.0
            if cat != "development" and hrs >= daily_app_warning_hours:
                alerts.append(
                    {
                        "severity": "warning",
                        "type": "high_single_app_usage",
                        "date": str(day),
                        "app_name": str(app),
                        "hours": round(hrs, 2),
                        "message": f"Heavy usage of {app} on {day}: {round(hrs, 2)} hours.",
                    }
                )

        last_ev = rows[-1]
        return {
            "status": "ok",
            "is_measured": True,
            "dominant_category": top_categories[0]["category"] if top_categories else None,
            "peak_active_hour": peak_hour,
            "top_categories": top_categories,
            "top_apps": top_apps,
            "usage_alerts": alerts,
            "where_you_left_off": {
                "last_session": dict(last_session) if last_session else None,
                "last_app": last_ev["app_name"],
                "last_window_title": last_ev["window_title"],
                "last_project": last_ev["project_path"],
                "last_seen_at": last_ev["started_at"],
                "recent_tabs": recent_tabs,
            },
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Train FlowBack local ML models from SQLite.")
    parser.add_argument("--db", type=Path, default=Path.home() / ".flowback" / "flowback.db")
    parser.add_argument("--models-dir", type=Path, default=Path.home() / ".flowback" / "models")
    args = parser.parse_args()

    with SQLiteActivityStore(args.db) as store:
        engine = MLEngine(models_dir=args.models_dir)
        result = engine.train(store)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
