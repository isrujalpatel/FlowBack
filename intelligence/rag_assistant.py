"""FlowBack AI Workspace Assistant & Hybrid SQL + RAG Engine (Phase 9).

- Exact numerical questions -> deterministic SQLite SQL queries.
- Semantic historical questions -> session summary indexing + metadata filtering
  + Sentence Transformers / TF-IDF embeddings + FAISS / NumPy cosine retrieval.
- Optional local Ollama synthesis (never required; grounded citations always returned).
- Explicitly reports insufficient evidence when history has no matching support.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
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
        f"- Session {s['session_id']} ({s['started_at']}): {s['snippet']}"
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
    ) -> Dict[str, Any]:
        clean_q = query.strip()
        if not clean_q:
            return {
                "mode": "none",
                "status": "insufficient_evidence",
                "answer": "Please provide a question.",
                "sources": [],
            }

        if _NUMERICAL_QUERY_RE.search(clean_q):
            return self._answer_numerical_sql(
                store,
                clean_q,
                start_date=start_date,
                end_date=end_date,
                project=project,
            )

        docs = self.build_session_docs(
            store,
            start_date=start_date,
            end_date=end_date,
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
