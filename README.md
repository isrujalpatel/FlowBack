# FlowBack — Intelligent Workspace Memory, Analytics and Recovery Platform

Local-first Windows desktop application with an online cloud dashboard and genuine ML/RAG capabilities.

> **Current Status: Phase 1 (Repository structure, architecture docs, and monitoring prototype).**
> See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full architecture diagram, tech stack, deployment map, and database schema.
> See [docs/WINDOWS_PHASE1_VERIFICATION.md](docs/WINDOWS_PHASE1_VERIFICATION.md) to verify real Windows `pywin32` foreground tracking on Windows 10/11.

## Quick Start (Phase 1)

```bash
python -m unittest discover -s tests -v
python -m agent.main --consent --interval 2 --duration 10 --output .data/phase1_activity.jsonl
```
