# Phase 1 Verification on Windows

Because this repository was initialized on macOS, real Windows `pywin32` foreground-window capture must be verified on a Windows 10/11 machine before moving to Phase 2.

## Prerequisites on Windows
- Windows 10 or 11
- Python **3.12+** installed (`python --version`)

## Steps
```powershell
cd FlowBack
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-phase1.txt

# 1. Run unit tests
python -m unittest discover -s tests -v

# 2. Run a 15-second live foreground capture test (explicit consent required)
python -m agent.main --consent --interval 2 --duration 15 --output .data\phase1_windows.jsonl

# 3. Inspect captured records
type .data\phase1_windows.jsonl
```

## Expected Output
Each line in `.data\phase1_windows.jsonl` should be a JSON object with:
- `"platform": "win32"`
- `"source_mode": "windows_pywin32"`
- Non-empty `"app_name"`, `"exe_name"`, `"pid"`, `"window_title"` (unless excluded/private)
- `"idle_seconds"` and `"is_active"`
- Zero keystrokes, passwords, tokens, or screenshot fields
