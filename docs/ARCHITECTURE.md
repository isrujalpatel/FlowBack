# FlowBack — Architecture, Tech Stack, Deployment & Schema

> **Environment notice:** This workspace was initialized on **macOS 15.7.7 (x86_64)** with **Python 3.9.6** (Node.js, Rust/Cargo, Homebrew, `psutil`, and `pywin32` are not installed on this machine). Production target is **Windows 10/11** with **Python 3.12+**.

---

## 1. High-Level Architecture

```mermaid
flowchart TB
    subgraph WIN["Windows User Device (Local-First / Offline-Capable)"]
        EXT["Chrome / Edge MV3 Extension<br/>(active tab URL/title, non-incognito)"]
        AGENT["Python Desktop Agent<br/>(psutil + pywin32 foreground, idle,<br/>projects, VS Code, Explorer, terminals)"]
        DB_LOCAL[("SQLite Local DB<br/>(Primary Activity Store)")]
        ML["ML Engine (Local)<br/>(scikit-learn: Random Forest,<br/>Isolation Forest)"]
        RAG["AI Workspace Assistant / RAG<br/>(Sentence Transformers + FAISS/ChromaDB<br/>+ SQL Router)"]
        OLLAMA["Ollama (Optional Local LLM)"]
        LOCAL_API["FastAPI Local API<br/>(127.0.0.1 only, auth token + strict CORS)"]
        TAURI["Tauri Desktop Shell + System Tray<br/>(React + TypeScript + Vite + Tailwind)"]
        SYNC["Offline-First Sync Queue<br/>(retries, dedup, timestamps, conflicts)"]

        EXT -->|"localhost token auth"| LOCAL_API
        AGENT --> DB_LOCAL
        AGENT -->|"workspace snapshots"| DB_LOCAL
        LOCAL_API <--> DB_LOCAL
        ML <--> DB_LOCAL
        RAG <--> DB_LOCAL
        RAG -.->|"optional"| OLLAMA
        TAURI <-->|"localhost"| LOCAL_API
        SYNC <--> DB_LOCAL
    end

    subgraph CLOUD["Cloud Infrastructure (HTTPS Only)"]
        SUPA_AUTH["Supabase Auth<br/>(Email/OAuth, JWT)"]
        SUPA_PG[("Supabase PostgreSQL<br/>(Strict Row Level Security)")]
        CLOUD_API["FastAPI Cloud Service<br/>(Hosted on Render)"]
        WEB["React Web Dashboard<br/>(Hosted on Vercel)"]
        LLM_API["Optional Cloud LLM API<br/>(Fallback for RAG)"]
    end

    SYNC -->|"HTTPS + Bearer JWT<br/>(metadata & reports only)"| CLOUD_API
    TAURI -.->|"sign-in / session"| SUPA_AUTH
    WEB -->|"auth"| SUPA_AUTH
    WEB -->|"HTTPS"| CLOUD_API
    CLOUD_API -->|"JWT verify"| SUPA_AUTH
    CLOUD_API --> SUPA_PG
    RAG -.->|"optional, explicit consent"| LLM_API
```

**Security boundaries:**
- The local Windows agent and Local FastAPI server **never** bind to `0.0.0.0` or accept public internet traffic.
- All cloud sync is outbound-only HTTPS with JWT auth and strict Supabase RLS (`auth.uid() = user_id`).
- No keystrokes, passwords, tokens, private/incognito browsing, or continuous screenshots are ever captured.
- Arbitrary terminal commands are **never** automatically rerun during workspace recovery.

---

## 2. Technology Stack & Where Each Component Deploys

| Component | Technologies | Where It Runs / Deploys |
| :--- | :--- | :--- |
| **Windows Desktop Agent** | Python 3.12+, `psutil`, `pywin32`, `pydantic` | **User's Windows PC** (packaged with **PyInstaller**, installed via **Inno Setup**) |
| **Local API Server** | FastAPI, Uvicorn, Pydantic | **User's Windows PC** (`127.0.0.1` only, token-authenticated) |
| **Primary Database (Offline-First)** | SQLite (WAL mode) | **User's Windows PC** (`%LOCALAPPDATA%\FlowBack\flowback.db`) |
| **Desktop Shell & System Tray** | Tauri (Rust), React, TypeScript, Vite, Tailwind CSS, Lucide icons | **User's Windows PC** (bundled as Windows desktop installer) |
| **Browser Extension** | Chrome / Edge Manifest V3 (JS/TS) | **User's Chrome / Edge browser** (local install / Chrome Web Store / Edge Add-ons) |
| **ML Engine** | scikit-learn (Random Forest, Isolation Forest), Pandas, NumPy | **User's Windows PC** (local training & inference; versioned model artifacts on disk) |
| **AI Assistant & RAG** | Sentence Transformers, FAISS or ChromaDB, SQLite SQL router | **User's Windows PC** (local embeddings & vector index); optional **Ollama** (local) or Cloud LLM API |
| **Cloud Backend API** | FastAPI, Pydantic, httpx | **Render** (managed web service, HTTPS, env vars for secrets) |
| **Auth & Cloud Database** | Supabase Auth + PostgreSQL with RLS | **Supabase** (managed cloud Postgres + Auth) |
| **Web Dashboard** | React, TypeScript, Vite, Tailwind CSS, Lucide icons (shared UI) | **Vercel** (static/edge deployment, HTTPS) |
| **Secrets & Config** | `.env` files (local), Render/Vercel/Supabase env dashboards | Never hardcoded in source code |

---

## 3. Repository Folder Structure

```text
FlowBack/
├── agent/                      # Python desktop monitoring & capture agent
│   ├── __init__.py
│   ├── config.py               # Settings, intervals, consent, exclusions
│   ├── privacy.py              # Sensitive-window filtering & redaction
│   ├── storage.py              # Phase 1 JSONL sink (SQLite in Phase 2)
│   ├── tracker.py              # Polling loop, transitions, session hooks
│   ├── main.py                 # CLI entry point for the background agent
│   └── monitors/
│       ├── __init__.py
│       ├── base.py             # Abstract monitor interface & dataclasses
│       ├── windows_monitor.py  # Production psutil + pywin32 adapter
│       ├── macos_monitor.py    # Dev-only macOS adapter (NOT Windows proof)
│       └── factory.py          # Runtime OS adapter selection
├── backend/                    # Phase 3: Local FastAPI server (127.0.0.1)
├── cloud/                      # Phase 6: Cloud FastAPI service (Render) + SQL migrations
├── frontend/                   # Phase 3/7/8/9: Shared React + TS + Vite + Tailwind app (Vercel)
├── desktop/                    # Phase 10: Tauri shell & Windows system tray
├── extension/                  # Phase 5: Chrome / Edge Manifest V3 extension
├── intelligence/               # Phase 8 & 9: ML engine + RAG assistant
├── installer/                  # Phase 10: PyInstaller spec & Inno Setup script
├── docs/                       # Architecture, setup, Windows verification, deployment
├── tests/                      # Automated unit & integration tests
├── requirements-phase1.txt     # Minimal Phase 1 dependencies
└── pyproject.toml              # Project metadata & tooling config
```

---

## 4. Database Schema Design

### A. Local SQLite Schema (Primary Store — Phase 2+)

```sql
-- User preferences, consent, capture interval, exclusions
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Monitored application catalog & categorization
CREATE TABLE apps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exe_name TEXT UNIQUE NOT NULL,
    display_name TEXT,
    category TEXT NOT NULL DEFAULT 'uncategorized',
    is_excluded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

-- Logical work sessions (separated by idle threshold or shutdown)
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,                -- UUID
    device_id TEXT NOT NULL,
    started_at TEXT NOT NULL,           -- ISO-8601 UTC
    ended_at TEXT,
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    active_seconds INTEGER NOT NULL DEFAULT 0,
    idle_seconds INTEGER NOT NULL DEFAULT 0,
    primary_project TEXT,
    summary TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

-- Individual foreground activity records (measured)
CREATE TABLE activity_events (
    id TEXT PRIMARY KEY,                -- UUID
    session_id TEXT REFERENCES sessions(id),
    app_id INTEGER REFERENCES apps(id),
    app_name TEXT NOT NULL,
    exe_name TEXT,
    window_title TEXT,                  -- Redacted for excluded/private windows
    project_path TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    duration_seconds REAL NOT NULL,
    idle_seconds REAL NOT NULL,
    is_active INTEGER NOT NULL,
    is_measured INTEGER NOT NULL DEFAULT 1,
    platform TEXT NOT NULL,
    source_mode TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

-- App-to-app transition log (feeds Analytics & ML next-app model)
CREATE TABLE app_transitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    from_app TEXT NOT NULL,
    to_app TEXT NOT NULL,
    transitioned_at TEXT NOT NULL
);

-- Periodic & event-driven workspace snapshots (Phase 4)
CREATE TABLE workspace_snapshots (
    id TEXT PRIMARY KEY,                -- UUID
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    trigger_type TEXT NOT NULL,         -- 'periodic' | 'manual' | 'event'
    label TEXT,
    captured_at TEXT NOT NULL,
    payload_json TEXT NOT NULL          -- apps, folders, VS Code, terminals, tabs
);

-- Snapshot recovery audit logs (Phase 4)
CREATE TABLE restore_logs (
    id TEXT PRIMARY KEY,
    snapshot_id TEXT NOT NULL REFERENCES workspace_snapshots(id) ON DELETE CASCADE,
    restored_at TEXT NOT NULL,
    status TEXT NOT NULL,               -- 'completed' | 'partial' | 'failed'
    succeeded_json TEXT NOT NULL,
    failed_json TEXT NOT NULL,
    unrestorable_notes_json TEXT NOT NULL
);

-- ML model registry & evaluation metrics (Phase 8)
CREATE TABLE ml_models (
    id TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    version TEXT NOT NULL,
    trained_at TEXT NOT NULL,
    train_rows INTEGER NOT NULL,
    metrics_json TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 0
);

-- Offline-first cloud sync queue (Phase 6)
CREATE TABLE sync_queue (
    id TEXT PRIMARY KEY,                -- idempotency key / dedup UUID
    entity_type TEXT NOT NULL,          -- 'session' | 'daily_report' | 'device'
    entity_id TEXT NOT NULL,
    operation TEXT NOT NULL,            -- 'upsert' | 'delete'
    payload_json TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at TEXT NOT NULL,
    last_error TEXT,
    status TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'synced' | 'failed'
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

### B. Cloud PostgreSQL Schema (Supabase with Strict RLS — Phase 6)

```sql
CREATE TABLE profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    display_name TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE devices (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    device_name TEXT NOT NULL,
    os_version TEXT,
    agent_version TEXT,
    last_seen_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE cloud_sessions (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    device_id UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ,
    active_seconds INTEGER NOT NULL DEFAULT 0,
    idle_seconds INTEGER NOT NULL DEFAULT 0,
    primary_project TEXT,
    summary TEXT,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    client_updated_at TIMESTAMPTZ NOT NULL,
    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE daily_reports (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    device_id UUID REFERENCES devices(id) ON DELETE SET NULL,
    report_date DATE NOT NULL,
    active_seconds INTEGER NOT NULL DEFAULT 0,
    idle_seconds INTEGER NOT NULL DEFAULT 0,
    top_apps_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    project_totals_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, device_id, report_date)
);

-- Strict Row Level Security
ALTER TABLE profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE devices ENABLE ROW LEVEL SECURITY;
ALTER TABLE cloud_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE daily_reports ENABLE ROW LEVEL SECURITY;

CREATE POLICY "profiles_own" ON profiles FOR ALL USING (auth.uid() = id) WITH CHECK (auth.uid() = id);
CREATE POLICY "devices_own" ON devices FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY "sessions_own" ON cloud_sessions FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY "reports_own" ON daily_reports FOR ALL USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
```

---

## 5. Dependency List by Phase

- **Phase 1 (Current):** `psutil` (Windows + dev), `pywin32` (Windows only: `sys_platform == "win32"`), Python stdlib (`unittest`, `json`, `dataclasses`, `pathlib`, `argparse`).
- **Phase 2:** SQLite (`sqlite3` stdlib), `pyyaml` (optional config).
- **Phase 3:** `fastapi`, `uvicorn`, `pydantic`, `python-dotenv`; Frontend: `react`, `react-dom`, `typescript`, `vite`, `tailwindcss`, `lucide-react`, `recharts`.
- **Phase 4:** `subprocess`/`os` safe launchers (no shell interpolation, no arbitrary command rerun).
- **Phase 5:** Chrome/Edge Manifest V3 (`chrome.tabs`, `chrome.storage`, `chrome.alarms`, localhost token auth).
- **Phase 6:** `supabase` / `httpx` / `python-jose` (JWT verification), Render, Vercel, Supabase Postgres.
- **Phase 7:** `pandas` (CSV exports & aggregations), Recharts / dashboard filters.
- **Phase 8:** `scikit-learn`, `pandas`, `numpy`, `joblib`.
- **Phase 9:** `sentence-transformers`, `faiss-cpu` (or `chromadb`), optional `ollama` client / cloud LLM SDK.
- **Phase 10:** Tauri (`@tauri-apps/cli`, Rust/Cargo), `pyinstaller`, Inno Setup.

---

## 6. 10-Phase Implementation Plan

| Phase | Scope | Key Exit Criterion |
| :---: | :--- | :--- |
| **1** | Repo structure, env check, monitoring prototype | Real foreground window & process events captured & saved locally (Windows proof via `pywin32` required on Windows host) |
| **2** | SQLite store, sessions, idle boundaries, workspace capture | Sessions, transitions, VS Code / Explorer / terminal dirs persisted in SQLite |
| **3** | Local FastAPI (`127.0.0.1` + auth) & React dashboard | Live Activity & Overview pages read real local API data |
| **4** | Workspace snapshots & supported recovery | Preview -> confirm -> restore -> progress & report (never reruns arbitrary commands) |
| **5** | Chrome/Edge Manifest V3 extension | Non-incognito tabs synced securely to localhost agent |
| **6** | Supabase Auth, PostgreSQL RLS, Render cloud API, sync queue | Offline-first queue retries/deduplicates and syncs to cloud Postgres |
| **7** | Full Analytics & Reporting | Daily/weekly/monthly views, filters, CSV export, measured vs estimated labels |
| **8** | ML Engine | Time-split dataset, Random Forest + Isolation Forest, versioning, confidence & insufficient-data state |
| **9** | AI Workspace Assistant & RAG | SQL for exact numbers, FAISS/ChromaDB + Sentence Transformers for semantic search, grounded citations |
| **10** | Tauri shell, tray, PyInstaller, Inno Setup, docs | Packaged Windows installer, verified offline/online flows, full docs |
