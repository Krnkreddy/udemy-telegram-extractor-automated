"""
utils.py — Common helper utilities for formatting, file checks, and strings
===========================================================================

**What this module does:**
    Provides shared utility functions used across multiple modules:
    - URL parsing, sanitisation, and domain checks (re-exported for convenience).
    - Human-readable number and duration formatting.
    - Safe JSON reading and writing helpers.
    - Statistics formatting for CLI summaries.

**Why it exists:**
    Consolidates miscellaneous utility functions in one place to avoid
    code duplication across scraper modules.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from udemy_scraper.url_utils import clean_url, is_http_url, is_udemy_url, label_is_enroll


def format_count(number: int) -> str:
    """
    Format an integer with commas for readability (e.g. 10000 -> '10,000').
    """
    return f"{number:,}"


def safe_json_load(filepath: Path) -> Optional[Any]:
    """
    Safely read and parse a JSON file without raising exceptions on errors.

    Args:
        filepath: Path to the JSON file.

    Returns:
        Parsed JSON content (dict, list, etc.) or None if reading/parsing fails.
    """
    try:
        if not filepath.exists():
            return None
        return json.loads(filepath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def safe_json_dump(data: Any, filepath: Path, indent: int = 2) -> bool:
    """
    Safely serialize and write data to a JSON file.

    Args:
        data: Python object to serialize.
        filepath: Destination file path.
        indent: Indentation level.

    Returns:
        True if successful, False otherwise.
    """
    try:
        filepath.parent.mkdir(parents=True, exist_ok=True)
        filepath.write_text(json.dumps(data, indent=indent, default=str), encoding="utf-8")
        return True
    except OSError:
        return False


def format_stats_table(stats: Dict[str, int]) -> str:
    """
    Generate an ASCII table summarizing extraction statistics.

    Args:
        stats: Dictionary of status counts (visited, saved, duplicate, etc.).

    Returns:
        Formatted multi-line string.
    """
    lines = [
        "┌─────────────────────────────┬──────────┐",
        "│ Metric                      │ Count    │",
        "├─────────────────────────────┼──────────┤",
    ]
    for key, value in stats.items():
        label = key.replace("_", " ").title()
        lines.append(f"│ {label:<27} │ {value:>8,} │")
    lines.append("└─────────────────────────────┴──────────┘")
    return "\n".join(lines)


__all__ = [
    "clean_url",
    "is_http_url",
    "is_udemy_url",
    "label_is_enroll",
    "format_count",
    "safe_json_load",
    "safe_json_dump",
    "format_stats_table",
]
