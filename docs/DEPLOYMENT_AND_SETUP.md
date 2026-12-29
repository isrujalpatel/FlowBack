# FlowBack — Setup, Testing, Cloud Deployment & Installer Guide

## 1. Local Development Setup

### Windows 10/11 (Target Platform)
```powershell
python --version  # Python 3.12+
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-phase1.txt fastapi uvicorn pydantic httpx scikit-learn pandas numpy joblib
```
Verify real Windows `pywin32` foreground capture:
```powershell
python -m agent.main --consent --interval 2 --duration 15
python -m agent.main --show-summary
```

### Run Local API + React Dashboard
```bash
# Terminal 1: Local FastAPI (127.0.0.1:8000, prints ephemeral token)
python3 -m backend.main

# Terminal 2: React Dashboard (requires Node.js LTS)
cd frontend
npm install
npm run dev
```

### Run Automated Test Suite
```bash
python3 -m unittest discover -s tests -v
```

---

## 2. Cloud Deployment (Supabase + Render + Vercel)

1. **Supabase (Auth + PostgreSQL RLS):**
   - Create a Supabase project.
   - Run [cloud/supabase_schema.sql](../cloud/supabase_schema.sql) in the SQL Editor.
   - Enable Email/OAuth in Authentication.
2. **Render (Cloud FastAPI API):**
   - Connect your GitHub repo and deploy [cloud/render.yaml](../cloud/render.yaml).
   - Set environment variables in Render: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `ALLOWED_ORIGINS`.
3. **Vercel (Web Dashboard):**
   - Import the repo with **Root Directory** set to `frontend`.
   - Set environment variables: `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_CLOUD_API_URL`.

---

## 3. Windows Packaging (PyInstaller + Tauri + Inno Setup)

Run on a **Windows 10/11** build machine with Python 3.12+, Node.js LTS, Rust/Cargo, and Inno Setup 6:

```powershell
# 1. Build standalone Python agent/API binary
pyinstaller installer\flowback_agent.spec

# 2. Place sidecar for Tauri (Windows target triple)
copy installer\dist\flowback-service.exe desktop\src-tauri\binaries\flowback-service-x86_64-pc-windows-msvc.exe

# 3. Build Tauri desktop shell
cd desktop
npm install @tauri-apps/cli
npx tauri build

# 4. Build Windows installer with Inno Setup
iscc ..\installer\FlowBackSetup.iss
```
Output installer: `installer/output/FlowBackSetup.exe`.
