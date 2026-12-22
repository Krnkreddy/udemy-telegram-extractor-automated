"""
logger.py — Lazy, rotating, secret-redacting logging configuration
==================================================================

**What this module does:**
    Provides the shared ``"udemy-extractor"`` logger with:
    - Lazy initialization (never creates directories or opens files at import time).
    - Bounded rotating log files (default: 5 MiB x 5 backups) under the resolved
      writable data root (``LOG_FILE``).
    - Idempotent handler registration (repeated setup calls never duplicate handlers).
    - Automatic redaction of credentials, tokens, phone numbers, and auth secrets.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from udemy_common.logging_utils import (
    DEFAULT_LOG_BACKUP_COUNT,
    DEFAULT_LOG_FORMAT,
    DEFAULT_LOG_MAX_BYTES,
    configure_rotating_logger,
    reset_managed_logger,
)
from udemy_scraper.config import LOG_FILE

LOGGER_NAME: str = "udemy-extractor"
_initialized: bool = False


def is_logging_initialized() -> bool:
    """Return True if ``setup_logging()`` has configured handlers in this session."""
    return _initialized


def reset_logging() -> None:
    """Close and detach managed handlers and reset lazy initialization state."""
    global _initialized
    reset_managed_logger(LOGGER_NAME)
    _initialized = False


def setup_logging(
    log_file: Optional[Path] = None,
    *,
    level: int = logging.INFO,
    max_bytes: int = DEFAULT_LOG_MAX_BYTES,
    backup_count: int = DEFAULT_LOG_BACKUP_COUNT,
    attach_console: bool = True,
    attach_file: bool = True,
) -> logging.Logger:
    """
    Create or refresh the ``"udemy-extractor"`` logger without duplicating handlers.

    Log directories and files are created lazily on first actual emit so module
    imports and read-only operations never require write access to disk.
    """
    global _initialized
    target_log = Path(log_file) if log_file is not None else LOG_FILE
    logger = configure_rotating_logger(
        LOGGER_NAME,
        target_log if attach_file else None,
        level=level,
        log_format=DEFAULT_LOG_FORMAT,
        max_bytes=max_bytes,
        backup_count=backup_count,
        attach_console=attach_console,
        attach_file=attach_file,
        propagate=True,
    )
    _initialized = True
    return logger


class _LazyLoggerProxy:
    """
    Proxy around ``logging.getLogger("udemy-extractor")`` that defers handler setup
    until either ``setup_logging()`` is called or a log message is emitted.
    """

    _EMIT_METHODS: frozenset[str] = frozenset(
        {"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "log"}
    )

    def _logger(self) -> logging.Logger:
        if not _initialized:
            return setup_logging()
        return logging.getLogger(LOGGER_NAME)

    def __getattr__(self, name: str) -> Any:
        if name in self._EMIT_METHODS:
            return getattr(self._logger(), name)
        target = logging.getLogger(LOGGER_NAME)
        return getattr(target, name)


# Lazy shared logger proxy — safe to import without creating logs/ directories.
log = _LazyLoggerProxy()
