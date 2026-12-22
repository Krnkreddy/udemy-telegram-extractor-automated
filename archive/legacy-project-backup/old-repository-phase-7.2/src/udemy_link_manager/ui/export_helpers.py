"""
udemy_link_manager/ui/export_helpers.py — Shared Qt export/save dialog helpers
==============================================================================

Resolves default save-dialog locations using ``QStandardPaths.DocumentsLocation``
instead of relying on current working directory (``CWD``).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths


def get_default_export_directory() -> Path:
    """
    Return the user's Documents directory resolved via Qt ``QStandardPaths``.

    Falls back to ``HomeLocation`` or ``Path.home()`` if ``DocumentsLocation`` is
    unavailable/empty, never falling back to ``Path.cwd()``.
    """
    docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    if docs and docs.strip():
        return Path(docs.strip())

    home = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.HomeLocation)
    if home and home.strip():
        return Path(home.strip())

    return Path.home()


def default_export_file_path(default_filename: str) -> Path:
    """Return ``get_default_export_directory() / default_filename`` cleanly."""
    clean_name = Path(default_filename).name
    return get_default_export_directory() / clean_name
