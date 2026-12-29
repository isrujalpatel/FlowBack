"""Privacy filtering, exclusion matching, and sensitive-title redaction."""

from __future__ import annotations

import re
from typing import Iterable, Tuple

PRIVATE_WINDOW_PATTERNS = (
    re.compile(r"\bincognito\b", re.IGNORECASE),
    re.compile(r"\binprivate\b", re.IGNORECASE),
    re.compile(r"\bprivate browsing\b", re.IGNORECASE),
    re.compile(r"\bpassword\b", re.IGNORECASE),
    re.compile(r"\bpasscode\b", re.IGNORECASE),
    re.compile(r"\bsign in\b", re.IGNORECASE),
    re.compile(r"\blogin\b", re.IGNORECASE),
    re.compile(r"\btoken\b", re.IGNORECASE),
)

REDACTED_TITLE = "[REDACTED: private or sensitive window]"


def is_excluded_app(app_name: str, exe_name: str, excluded_apps: Iterable[str]) -> bool:
    """Return True if the application matches a user-defined exclusion."""
    excluded_lower = {entry.strip().lower() for entry in excluded_apps if entry.strip()}
    candidates = {app_name.strip().lower(), exe_name.strip().lower()}
    return any(candidate in excluded_lower for candidate in candidates if candidate)


def sanitize_window_title(window_title: str) -> Tuple[str, bool]:
    """Redact titles that look like private browsing or credential prompts.

    Returns (sanitized_title, was_redacted).
    """
    if not window_title:
        return "", False
    for pattern in PRIVATE_WINDOW_PATTERNS:
        if pattern.search(window_title):
            return REDACTED_TITLE, True
    return window_title, False
