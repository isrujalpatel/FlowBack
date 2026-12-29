"""Read-only workspace metadata capture (Phase 2).

Extracts supported context without reading keystrokes, passwords, tokens,
private browsing state, or executing arbitrary commands:
- VS Code project/file hints from window title
- File Explorer (Windows) / Finder (macOS dev) paths when visible in title
- Terminal working directory via psutil (when available and permitted)
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_WINDOWS_PATH_RE = re.compile(r"([A-Za-z]:\\(?:[^\\/:*?\"<>|\r\n]+\\?)*)")
_VSCODE_APPS = {"code", "code.exe", "visual studio code", "code - insiders", "code - insiders.exe"}
_EXPLORER_APPS = {"explorer.exe", "file explorer", "finder"}
_TERMINAL_APPS = {
    "windowsterminal.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "terminal",
    "iterm2",
}


@dataclass
class WorkspaceContext:
    """Measured or title-parsed workspace metadata for a single window."""

    app_type: str  # 'vscode' | 'explorer' | 'terminal' | 'other'
    project_name: Optional[str] = None
    project_path: Optional[str] = None
    open_file_hint: Optional[str] = None
    terminal_cwd: Optional[str] = None
    source: str = "none"  # 'window_title' | 'psutil_cwd' | 'none'

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def parse_vscode_title(window_title: str) -> WorkspaceContext:
    """Parse common VS Code window titles like 'file.py - Project - Visual Studio Code'."""
    if not window_title or "visual studio code" not in window_title.lower():
        return WorkspaceContext(app_type="vscode")

    parts = [p.strip() for p in re.split(r"\s+[—-]\s+", window_title) if p.strip()]
    # Drop trailing "Visual Studio Code" / "Visual Studio Code - Insiders"
    if parts and "visual studio code" in parts[-1].lower():
        parts = parts[:-1]
    if parts and parts[-1].lower() == "insiders":
        parts = parts[:-1]

    if not parts:
        return WorkspaceContext(app_type="vscode")

    if len(parts) == 1:
        return WorkspaceContext(
            app_type="vscode",
            project_name=parts[0],
            source="window_title",
        )

    open_file = parts[0].lstrip("●• ").strip()
    project_name = parts[-1]
    return WorkspaceContext(
        app_type="vscode",
        project_name=project_name,
        open_file_hint=open_file,
        source="window_title",
    )


def parse_explorer_path(window_title: str) -> WorkspaceContext:
    """Extract a Windows absolute directory path when present in an Explorer title."""
    if not window_title:
        return WorkspaceContext(app_type="explorer")
    cleaned = re.sub(r"\s+[—-]\s+File Explorer\s*$", "", window_title, flags=re.IGNORECASE).strip()
    match = _WINDOWS_PATH_RE.search(cleaned)
    if match:
        candidate = match.group(1).strip()
        return WorkspaceContext(
            app_type="explorer",
            project_path=candidate,
            project_name=Path(candidate).name or candidate,
            source="window_title",
        )
    return WorkspaceContext(
        app_type="explorer",
        project_name=cleaned or None,
        source="window_title" if cleaned else "none",
    )


def capture_terminal_cwd(pid: Optional[int], psutil_mod: Optional[Any] = None) -> WorkspaceContext:
    """Safely read a terminal process working directory via psutil.cwd()."""
    if not pid or pid <= 0:
        return WorkspaceContext(app_type="terminal")

    if psutil_mod is None:
        try:
            import psutil  # type: ignore

            psutil_mod = psutil
        except ImportError:
            return WorkspaceContext(app_type="terminal")

    try:
        proc = psutil_mod.Process(pid)
        cwd = proc.cwd()
        if cwd:
            return WorkspaceContext(
                app_type="terminal",
                terminal_cwd=cwd,
                project_path=cwd,
                project_name=Path(cwd).name or cwd,
                source="psutil_cwd",
            )
    except Exception as exc:
        logger.debug("Could not inspect terminal cwd for pid=%s: %s", pid, exc)

    return WorkspaceContext(app_type="terminal")


def capture_workspace_context(
    app_name: str,
    exe_name: str,
    window_title: str,
    pid: Optional[int] = None,
    psutil_mod: Optional[Any] = None,
) -> WorkspaceContext:
    """Select the appropriate read-only workspace metadata extractor for an app."""
    candidates = {app_name.strip().lower(), exe_name.strip().lower()}
    if candidates & _VSCODE_APPS or "visual studio code" in window_title.lower():
        return parse_vscode_title(window_title)
    if candidates & _EXPLORER_APPS:
        return parse_explorer_path(window_title)
    if candidates & _TERMINAL_APPS:
        return capture_terminal_cwd(pid=pid, psutil_mod=psutil_mod)
    return WorkspaceContext(app_type="other")
