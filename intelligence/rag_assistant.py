"""FlowBack AI Workspace Assistant & Hybrid SQL + RAG Engine (Phase 9).

- Exact numerical questions -> deterministic SQLite SQL queries.
- Semantic historical questions -> session summary indexing + metadata filtering
  + Sentence Transformers / TF-IDF embeddings + FAISS / NumPy cosine retrieval.
- Optional local Ollama synthesis (never required; grounded citations always returned).
- Explicitly reports insufficient evidence when history has no matching support.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

import httpx
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from agent.sqlite_store import SQLiteActivityStore

LLMSynthesizer = Callable[[str, List[Dict[str, Any]]], str]

_NUMERICAL_QUERY_RE = re.compile(
    r"\b(how many|how much|total|count|sum|hours|minutes|seconds|top apps|most used)\b",
    re.IGNORECASE,
)
_OPEN_COUNT_RE = re.compile(
    r"\bhow many times?\b.*?\b(?:open(?:ed)?|visit(?:ed)?|use[d]?)\s+(?:the\s+)?([a-zA-Z0-9._ -]+?)(?:\s+on\b|\s+in\b|\s+today|\s+yesterday|\?|$)",
    re.IGNORECASE,
)

_APP_ALIASES: Dict[str, List[str]] = {
    "google chrome": ["chrome"],
    "chrome": ["chrome"],
    "microsoft edge": ["msedge", "edge"],
    "edge": ["msedge", "edge"],
    "vs code": ["code.exe", "visual studio code", "code"],
    "vscode": ["code.exe", "visual studio code", "code"],
    "visual studio code": ["code.exe", "visual studio code"],
    "file explorer": ["explorer.exe", "file explorer"],
    "explorer": ["explorer.exe", "file explorer"],
    "windows terminal": ["windowsterminal", "powershell", "cmd.exe"],
    "youtube": ["youtube"],
}


def _resolve_target_terms(raw_target: str) -> List[str]:
    key = raw_target.strip().lower().rstrip("?.!,")
    if key in _APP_ALIASES:
        return _APP_ALIASES[key]
    return [key]
_DATE_ACTIVITY_RE = re.compile(
    r"\b(what did i do|summary|work|activity|sessions?)\b",
    re.IGNORECASE,
)
_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def extract_date_from_query(query: str, reference_now: Optional[datetime] = None) -> Optional[str]:
    """Parse YYYY-MM-DD, '30 December', 'December 30', 'today', or 'yesterday'."""
    now = reference_now or datetime.now(timezone.utc)
    q = query.strip()

    if re.search(r"\btoday\b", q, re.IGNORECASE):
        return now.strftime("%Y-%m-%d")
    if re.search(r"\byesterday\b", q, re.IGNORECASE):
        return (now - timedelta(days=1)).strftime("%Y-%m-%d")

    iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", q)
    if iso:
        return iso.group(1)

    # e.g. "30 December" or "30 Dec 2026"
    m1 = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)(?:\s+(\d{4}))?\b",
        q,
        re.IGNORECASE,
    )
    if m1 and m1.group(2).lower() in _MONTHS:
        day = int(m1.group(1))
        month = _MONTHS[m1.group(2).lower()]
        year = int(m1.group(3)) if m1.group(3) else now.year
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            pass

    # e.g. "December 30" or "Dec 30 2026"
    m2 = re.search(
        r"\b([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b",
        q,
        re.IGNORECASE,
    )
    if m2 and m2.group(1).lower() in _MONTHS:
        month = _MONTHS[m2.group(1).lower()]
        day = int(m2.group(2))
        year = int(m2.group(3)) if m2.group(3) else now.year
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            pass

    return None


@dataclass
class SessionDoc:
    session_id: str
    started_at: str
    ended_at: Optional[str]
    primary_project: str
    active_seconds: int
    idle_seconds: int
    apps: List[str]
    text: str


class _EmbeddingBackend:
    def fit_transform(self, texts: List[str]) -> np.ndarray:
        raise NotImplementedError

    def transform_query(self, query: str) -> np.ndarray:
        raise NotImplementedError


class SentenceTransformerBackend(_EmbeddingBackend):
    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        from sentence_transformers import SentenceTransformer  # type: ignore

        self._model = SentenceTransformer(model_name)

    def fit_transform(self, texts: List[str]) -> np.ndarray:
        vecs = self._model.encode(texts, normalize_embeddings=True)
        return np.asarray(vecs, dtype="float32")

    def transform_query(self, query: str) -> np.ndarray:
        vec = self._model.encode([query], normalize_embeddings=True)
        return np.asarray(vec[0], dtype="float32")


class TfidfEmbeddingBackend(_EmbeddingBackend):
    """Lightweight local fallback when sentence-transformers is not installed."""

    def __init__(self) -> None:
        self._vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))

    def fit_transform(self, texts: List[str]) -> np.ndarray:
        mat = self._vectorizer.fit_transform(texts).toarray().astype("float32")
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return mat / norms

    def transform_query(self, query: str) -> np.ndarray:
        vec = self._vectorizer.transform([query]).toarray().astype("float32")[0]
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 0 else vec


def _default_embedder() -> _EmbeddingBackend:
    try:
        return SentenceTransformerBackend()
    except Exception:
        return TfidfEmbeddingBackend()


def _vector_search(matrix: np.ndarray, query_vec: np.ndarray, top_k: int) -> List[tuple]:
    """Use FAISS IndexFlatIP when available, otherwise NumPy cosine similarity."""
    if matrix.shape[0] == 0:
        return []
    k = min(top_k, matrix.shape[0])
    try:
        import faiss  # type: ignore

        index = faiss.IndexFlatIP(matrix.shape[1])
        index.add(matrix)
        scores, indices = index.search(query_vec.reshape(1, -1), k)
        return [(int(idx), float(score)) for idx, score in zip(indices[0], scores[0]) if idx >= 0]
    except Exception:
        scores = matrix @ query_vec
        ranked = np.argsort(scores)[::-1][:k]
        return [(int(idx), float(scores[idx])) for idx in ranked]


def ollama_synthesize(
    query: str,
    sources: List[Dict[str, Any]],
    model: str = "llama3.2",
    base_url: str = "http://127.0.0.1:11434",
) -> Optional[str]:
    """Optional local Ollama synthesis grounded strictly in retrieved session snippets."""
    context_lines = [
        f"- Session {s['session_id']} ({s['started_at']}): {s.get('snippet', '')}"
        for s in sources
    ]
    prompt = (
        "Answer the user's question using ONLY the session records below. "
        "If the records do not support an answer, say there is insufficient evidence.\n\n"
        f"Records:\n{chr(10).join(context_lines)}\n\nQuestion: {query}\nAnswer:"
    )
    try:
        res = httpx.post(
            f"{base_url.rstrip('/')}/api/generate",
            json={"model": model, "prompt": prompt, "stream": False},
            timeout=20.0,
        )
        res.raise_for_status()
        return (res.json().get("response") or "").strip() or None
    except Exception:
        return None


def gemini_extract_intent(
    query: str,
    api_key: str,
    model: str = "gemini-2.0-flash",
    today_iso: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Use Gemini REST API to convert natural language into structured SQLite filters."""
    ref = today_iso or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = (
        f"Today is {ref}. Convert the user's PC-activity question into strict JSON with keys:\n"
        '  "intent": one of "count_app_or_site", "date_summary", "numerical_total", "semantic_search"\n'
        '  "target": app or website name if mentioned (e.g. "chrome", "edge", "youtube", "vscode"), else null\n'
        '  "date": "YYYY-MM-DD" if a specific date/today/yesterday is mentioned, else null\n'
        "Return ONLY valid JSON, no markdown.\n\n"
        f"Question: {query}"
    )
    try:
        res = httpx.post(
            url,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=12.0,
        )
        res.raise_for_status()
        text = res.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def gemini_synthesize(
    query: str,
    base_result: Dict[str, Any],
    api_key: str,
    model: str = "gemini-2.0-flash",
) -> Optional[str]:
    """Ask Gemini to phrase a clear answer strictly grounded in retrieved SQLite data."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    evidence = json.dumps(
        {
            "metrics": base_result.get("metrics"),
            "date": base_result.get("date"),
            "websites": base_result.get("websites"),
            "baseline_answer": base_result.get("answer"),
            "details": (base_result.get("details") or [])[:12],
            "sources": (base_result.get("sources") or [])[:8],
        },
        ensure_ascii=False,
    )
    prompt = (
        "You are FlowBack AI Assistant. Answer the user's question concisely using ONLY the "
        "measured SQLite evidence below. Never invent numbers, dates, apps, or URLs. "
        "If status is insufficient_evidence, clearly say there is no recorded data.\n\n"
        f"Evidence JSON:\n{evidence}\n\nUser Question: {query}\nAnswer:"
    )
    try:
        res = httpx.post(
            url,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=15.0,
        )
        res.raise_for_status()
        text = res.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        return text or None
    except Exception:
        return None


def cloud_proxy_extract_intent(
    query: str,
    cloud_api_url: str,
    access_token: str = "",
    today_iso: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Call Render Cloud API /api/v1/ai/parse-intent so no Gemini key lives on client PCs."""
    ref = today_iso or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    try:
        res = httpx.post(
            f"{cloud_api_url.rstrip('/')}/api/v1/ai/parse-intent",
            headers=headers,
            json={"query": query, "today": ref},
            timeout=12.0,
        )
        res.raise_for_status()
        parsed = res.json().get("parsed")
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def cloud_proxy_synthesize(
    query: str,
    base_result: Dict[str, Any],
    cloud_api_url: str,
    access_token: str = "",
) -> Optional[str]:
    """Call Render Cloud API /api/v1/ai/synthesize grounded in retrieved SQLite evidence."""
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    evidence = {
        "metrics": base_result.get("metrics"),
        "date": base_result.get("date"),
        "websites": base_result.get("websites"),
        "baseline_answer": base_result.get("answer"),
        "details": (base_result.get("details") or [])[:12],
        "sources": (base_result.get("sources") or [])[:8],
    }
    try:
        res = httpx.post(
            f"{cloud_api_url.rstrip('/')}/api/v1/ai/synthesize",
            headers=headers,
            json={"query": query, "evidence": evidence},
            timeout=15.0,
        )
        res.raise_for_status()
        ans = (res.json().get("answer") or "").strip()
        return ans or None
    except Exception:
        return None


class WorkspaceRAGAssistant:
    """Hybrid SQL + semantic RAG assistant over FlowBack's local SQLite history."""

    def __init__(
        self,
        embedder: Optional[_EmbeddingBackend] = None,
        synthesizer: Optional[LLMSynthesizer] = None,
    ) -> None:
        self._embedder = embedder or _default_embedder()
        self._synthesizer = synthesizer

    @staticmethod
    def build_session_docs(
        store: SQLiteActivityStore,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        project: Optional[str] = None,
    ) -> List[SessionDoc]:
        clauses = ["COALESCE(s.is_synthetic, 0) = 0"]
        params: List[Any] = []
        if start_date:
            clauses.append("s.started_at >= ?")
            params.append(start_date)
        if end_date:
            end_val = end_date if "T" in end_date else f"{end_date}T23:59:59.999999+00:00"
            clauses.append("s.started_at <= ?")
            params.append(end_val)
        if project:
            clauses.append("LOWER(COALESCE(s.primary_project, '')) LIKE LOWER(?)")
            params.append(f"%{project.strip()}%")

        where_sql = "WHERE " + " AND ".join(clauses)
        sessions = store._conn.execute(
            f"""
            SELECT s.id, s.started_at, s.ended_at, s.primary_project,
                   s.active_seconds, s.idle_seconds
            FROM sessions s
            {where_sql}
            ORDER BY s.started_at DESC
            """,
            params,
        ).fetchall()

        docs: List[SessionDoc] = []
        for s in sessions:
            ev_rows = store._conn.execute(
                """
                SELECT DISTINCT app_name, window_title, project_path
                FROM activity_events
                WHERE session_id = ? AND is_redacted = 0
                """,
                (s["id"],),
            ).fetchall()
            apps = sorted({r["app_name"] for r in ev_rows if r["app_name"]})
            titles = [r["window_title"] for r in ev_rows if r["window_title"]][:8]
            proj = s["primary_project"] or "Unassigned"
            summary_text = (
                f"Project: {proj}. Apps: {', '.join(apps) or 'none'}. "
                f"Active: {s['active_seconds']}s, Idle: {s['idle_seconds']}s. "
                f"Windows: {' | '.join(titles)}"
            )
            store._conn.execute(
                "UPDATE sessions SET summary = ? WHERE id = ?",
                (summary_text, s["id"]),
            )
            docs.append(
                SessionDoc(
                    session_id=s["id"],
                    started_at=s["started_at"],
                    ended_at=s["ended_at"],
                    primary_project=proj,
                    active_seconds=int(s["active_seconds"]),
                    idle_seconds=int(s["idle_seconds"]),
                    apps=apps,
                    text=summary_text,
                )
            )
        store._conn.commit()
        return docs

    @staticmethod
    def _answer_numerical_sql(
        store: SQLiteActivityStore,
        query: str,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        project: Optional[str] = None,
    ) -> Dict[str, Any]:
        clauses = ["COALESCE(s.is_synthetic, 0) = 0"]
        params: List[Any] = []
        if start_date:
            clauses.append("s.started_at >= ?")
            params.append(start_date)
        if end_date:
            end_val = end_date if "T" in end_date else f"{end_date}T23:59:59.999999+00:00"
            clauses.append("s.started_at <= ?")
            params.append(end_val)
        if project:
            clauses.append("LOWER(COALESCE(s.primary_project, '')) LIKE LOWER(?)")
            params.append(f"%{project.strip()}%")
        where_sql = "WHERE " + " AND ".join(clauses)

        agg = store._conn.execute(
            f"""
            SELECT COUNT(*) AS session_count,
                   COALESCE(SUM(s.active_seconds), 0) AS active_seconds,
                   COALESCE(SUM(s.idle_seconds), 0) AS idle_seconds
            FROM sessions s
            {where_sql}
            """,
            params,
        ).fetchone()

        sess_rows = store._conn.execute(
            f"SELECT s.id, s.started_at, s.primary_project FROM sessions s {where_sql} ORDER BY s.started_at DESC LIMIT 5",
            params,
        ).fetchall()

        if int(agg["session_count"]) == 0:
            return {
                "mode": "sql",
                "status": "insufficient_evidence",
                "answer": "Insufficient evidence: no recorded sessions match your filters.",
                "sources": [],
            }

        active_s = int(agg["active_seconds"])
        idle_s = int(agg["idle_seconds"])
        count = int(agg["session_count"])
        sources = [
            {
                "session_id": r["id"],
                "started_at": r["started_at"],
                "primary_project": r["primary_project"] or "Unassigned",
                "link": f"/sessions/{r['id']}",
            }
            for r in sess_rows
        ]
        return {
            "mode": "sql",
            "status": "ok",
            "answer": (
                f"Measured SQL result across {count} session(s): "
                f"{active_s}s active ({round(active_s / 3600.0, 2)}h) and {idle_s}s idle."
            ),
            "metrics": {
                "sessions": count,
                "active_seconds": active_s,
                "idle_seconds": idle_s,
            },
            "sources": sources,
        }

    @staticmethod
    def _answer_open_count_sql(
        store: SQLiteActivityStore,
        target: str,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        terms = _resolve_target_terms(target)
        bv_term_clauses = ["(LOWER(domain) LIKE ? OR LOWER(title) LIKE ? OR LOWER(url) LIKE ?)" for _ in terms]
        bv_clauses = [f"({' OR '.join(bv_term_clauses)})"]
        bv_params: List[Any] = []
        for t in terms:
            lp = f"%{t}%"
            bv_params.extend([lp, lp, lp])
        if start_date:
            bv_clauses.append("visited_at >= ?")
            bv_params.append(start_date)
        if end_date:
            bv_clauses.append("visited_at <= ?")
            bv_params.append(end_date if "T" in end_date else f"{end_date}T23:59:59.999999+00:00")

        bv_rows = store._conn.execute(
            f"SELECT session_id, domain, title, url, visited_at FROM browser_visits WHERE {' AND '.join(bv_clauses)} ORDER BY visited_at DESC",
            bv_params,
        ).fetchall()

        ev_term_clauses = ["(LOWER(e.app_name) LIKE ? OR LOWER(COALESCE(e.exe_name, '')) LIKE ? OR LOWER(COALESCE(e.window_title, '')) LIKE ?)" for _ in terms]
        ev_clauses = [f"({' OR '.join(ev_term_clauses)})"]
        ev_params: List[Any] = []
        for t in terms:
            lp = f"%{t}%"
            ev_params.extend([lp, lp, lp])
        if start_date:
            ev_clauses.append("e.started_at >= ?")
            ev_params.append(start_date)
        if end_date:
            ev_clauses.append("e.started_at <= ?")
            ev_params.append(end_date if "T" in end_date else f"{end_date}T23:59:59.999999+00:00")

        ev_rows = store._conn.execute(
            f"""
            SELECT e.session_id, e.app_name, e.window_title, e.project_path,
                   e.started_at, e.duration_seconds
            FROM activity_events e
            WHERE {' AND '.join(ev_clauses)}
            ORDER BY e.started_at DESC
            """,
            ev_params,
        ).fetchall()

        # Count distinct opens (transitions/events separated by >60s or unique rows)
        distinct_app_opens = len(ev_rows)
        total_duration_s = round(sum(float(r["duration_seconds"] or 0.0) for r in ev_rows), 2)
        total_hits = len(bv_rows) + distinct_app_opens
        date_label = f" on {start_date}" if start_date and start_date == end_date else ""

        if total_hits == 0:
            return {
                "mode": "sql",
                "status": "insufficient_evidence",
                "answer": f"No recorded opens or visits matching '{target}'{date_label}.",
                "metrics": {
                    "target": target,
                    "date": start_date if start_date == end_date else None,
                    "browser_visits": 0,
                    "activity_events": 0,
                    "total_duration_seconds": 0.0,
                },
                "details": [],
                "sources": [],
            }

        visit_details = [
            {
                "type": "website",
                "label": f"{r['domain']} — {r['title']}",
                "url": r["url"],
                "timestamp": r["visited_at"],
                "session_id": r["session_id"],
            }
            for r in bv_rows[:30]
        ]
        event_details = [
            {
                "type": "app",
                "app_name": r["app_name"],
                "label": r["window_title"] or r["app_name"],
                "path": r["project_path"],
                "duration_seconds": float(r["duration_seconds"] or 0.0),
                "timestamp": r["started_at"],
                "session_id": r["session_id"],
            }
            for r in ev_rows[:30]
        ]

        sources = [
            {
                "session_id": r["session_id"] or "unassigned",
                "started_at": r["visited_at"],
                "snippet": f"{r['domain']} — {r['title']}",
                "url": r["url"],
                "link": f"/sessions/{r['session_id']}" if r["session_id"] else "/live",
            }
            for r in bv_rows[:10]
        ] + [
            {
                "session_id": r["session_id"] or "unassigned",
                "started_at": r["started_at"],
                "snippet": f"{r['app_name']} — {r['window_title'] or ''}",
                "path": r["project_path"],
                "link": f"/sessions/{r['session_id']}" if r["session_id"] else "/live",
            }
            for r in ev_rows[:10]
        ]
        return {
            "mode": "sql",
            "status": "ok",
            "answer": (
                f"Filtered details for '{target}'{date_label}: "
                f"{distinct_app_opens} app window event(s) ({round(total_duration_s / 60.0, 1)} min total) "
                f"and {len(bv_rows)} recorded browser visit(s)."
            ),
            "metrics": {
                "target": target,
                "date": start_date if start_date == end_date else None,
                "browser_visits": len(bv_rows),
                "activity_events": distinct_app_opens,
                "total_duration_seconds": total_duration_s,
            },
            "details": visit_details + event_details,
            "sources": sources,
        }

    @staticmethod
    def _answer_date_summary(
        store: SQLiteActivityStore,
        *,
        target_date: str,
        project: Optional[str] = None,
    ) -> Dict[str, Any]:
        docs = WorkspaceRAGAssistant.build_session_docs(
            store,
            start_date=target_date,
            end_date=target_date,
            project=project,
        )
        visits = store._conn.execute(
            """
            SELECT domain, title, visited_at
            FROM browser_visits
            WHERE visited_at >= ? AND visited_at <= ?
            ORDER BY visited_at ASC
            """,
            (target_date, f"{target_date}T23:59:59.999999+00:00"),
        ).fetchall()

        if not docs and not visits:
            return {
                "mode": "rag",
                "status": "insufficient_evidence",
                "answer": f"Insufficient evidence: no activity or browser visits were recorded on {target_date}.",
                "sources": [],
            }

        domains = sorted({v["domain"] for v in visits if v["domain"]})
        total_active = sum(d.active_seconds for d in docs)
        projects = sorted({d.primary_project for d in docs})
        apps = sorted({app for d in docs for app in d.apps})

        answer = (
            f"On {target_date}, FlowBack recorded {len(docs)} session(s) totaling "
            f"{round(total_active / 60.0, 1)} active minute(s). "
            f"Projects: {', '.join(projects) or 'none'}. "
            f"Apps: {', '.join(apps) or 'none'}. "
            f"Websites visited: {', '.join(domains) or 'none'}."
        )
        sources = [
            {
                "session_id": d.session_id,
                "started_at": d.started_at,
                "primary_project": d.primary_project,
                "snippet": d.text,
                "link": f"/sessions/{d.session_id}",
            }
            for d in docs
        ]
        return {
            "mode": "rag",
            "status": "ok",
            "answer": answer,
            "date": target_date,
            "websites": domains,
            "sources": sources,
        }

    def ask(
        self,
        store: SQLiteActivityStore,
        query: str,
        *,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        project: Optional[str] = None,
        top_k: int = 3,
        use_ollama: bool = False,
        ollama_model: str = "llama3.2",
        gemini_api_key: Optional[str] = None,
        gemini_model: str = "gemini-2.0-flash",
        cloud_api_url: Optional[str] = None,
        cloud_access_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_q = query.strip()
        if not clean_q:
            return {
                "mode": "none",
                "status": "insufficient_evidence",
                "answer": "Please provide a question.",
                "sources": [],
            }

        eff_cloud_url = (
            cloud_api_url
            or store.get_setting("cloud_api_url", "")
            or os.getenv("FLOWBACK_CLOUD_API_URL", "")
        ).strip()
        eff_cloud_tok = (
            cloud_access_token
            or store.get_setting("cloud_access_token", "")
        ).strip()
        eff_gemini_key = (
            gemini_api_key
            or store.get_setting("gemini_api_key", "")
            or os.getenv("GEMINI_API_KEY", "")
        ).strip()

        intent_info = None
        engine_used = "local_sql_rag"
        if eff_cloud_url:
            intent_info = cloud_proxy_extract_intent(clean_q, eff_cloud_url, eff_cloud_tok)
            if intent_info is not None:
                engine_used = "hybrid_gemini_cloud"
        if intent_info is None and eff_gemini_key:
            intent_info = gemini_extract_intent(clean_q, eff_gemini_key, model=gemini_model)
            if intent_info is not None:
                engine_used = "hybrid_gemini"

        parsed_date = (intent_info or {}).get("date") or extract_date_from_query(clean_q)
        eff_start = start_date or parsed_date
        eff_end = end_date or parsed_date

        def _finalize(result: Dict[str, Any]) -> Dict[str, Any]:
            result["engine"] = engine_used
            if result.get("status") == "ok":
                if eff_cloud_url and engine_used == "hybrid_gemini_cloud":
                    phrased = cloud_proxy_synthesize(clean_q, result, eff_cloud_url, eff_cloud_tok)
                    if phrased:
                        result["answer"] = phrased
                elif eff_gemini_key:
                    phrased = gemini_synthesize(clean_q, result, eff_gemini_key, model=gemini_model)
                    if phrased:
                        result["answer"] = phrased
                        result["engine"] = "hybrid_gemini"
            return result

        # 1. Specific app/website open count (Gemini intent OR regex)
        gemini_intent = (intent_info or {}).get("intent")
        gemini_target = (intent_info or {}).get("target")
        open_match = _OPEN_COUNT_RE.search(clean_q)

        if gemini_intent == "count_app_or_site" and gemini_target:
            return _finalize(
                self._answer_open_count_sql(
                    store,
                    str(gemini_target).strip().lower(),
                    start_date=eff_start,
                    end_date=eff_end,
                )
            )
        if open_match:
            target = open_match.group(1).strip().lower()
            return _finalize(
                self._answer_open_count_sql(
                    store,
                    target,
                    start_date=eff_start,
                    end_date=eff_end,
                )
            )

        # 2. Specific date activity brief ("what did I do on 30 December?")
        if parsed_date and (gemini_intent == "date_summary" or _DATE_ACTIVITY_RE.search(clean_q)):
            return _finalize(
                self._answer_date_summary(
                    store,
                    target_date=parsed_date,
                    project=project,
                )
            )

        if gemini_intent == "numerical_total" or _NUMERICAL_QUERY_RE.search(clean_q):
            return _finalize(
                self._answer_numerical_sql(
                    store,
                    clean_q,
                    start_date=eff_start,
                    end_date=eff_end,
                    project=project,
                )
            )

        docs = self.build_session_docs(
            store,
            start_date=eff_start,
            end_date=eff_end,
            project=project,
        )
        if not docs:
            return {
                "mode": "rag",
                "status": "insufficient_evidence",
                "answer": "Insufficient evidence: no recorded historical sessions match your filters.",
                "sources": [],
            }

        matrix = self._embedder.fit_transform([d.text for d in docs])
        q_vec = self._embedder.transform_query(clean_q)
        hits = _vector_search(matrix, q_vec, top_k=top_k)

        relevant: List[Dict[str, Any]] = []
        for idx, score in hits:
            if score <= 0.05:
                continue
            d = docs[idx]
            relevant.append(
                {
                    "session_id": d.session_id,
                    "started_at": d.started_at,
                    "primary_project": d.primary_project,
                    "score": round(score, 4),
                    "snippet": d.text,
                    "link": f"/sessions/{d.session_id}",
                }
            )

        if not relevant:
            return {
                "mode": "rag",
                "status": "insufficient_evidence",
                "answer": "Insufficient evidence: your recorded history does not contain relevant matching sessions.",
                "sources": [],
            }

        synthesized = None
        if self._synthesizer is not None:
            synthesized = self._synthesizer(clean_q, relevant)
        elif use_ollama:
            synthesized = ollama_synthesize(clean_q, relevant, model=ollama_model)

        answer = synthesized or (
            f"Found {len(relevant)} matching historical session(s). "
            f"Top match ({relevant[0]['started_at']}): {relevant[0]['snippet']}"
        )
        return {
            "mode": "rag",
            "status": "ok",
            "answer": answer,
            "sources": relevant,
        }
