"""
udemy_common — Shared runtime path, configuration, and logging utilities
========================================================================

Provides dependency-free (no GUI, no Telethon) foundational helpers shared
between ``udemy_scraper``, ``config``, and ``udemy_link_manager``.
"""

from __future__ import annotations

from udemy_common.env_config import (
    TelegramConfigurationError,
    load_env_explicit,
    parse_telegram_api_hash,
    parse_telegram_api_id,
    validate_telegram_credentials,
)
from udemy_common.logging_utils import (
    DEFAULT_LOG_BACKUP_COUNT,
    DEFAULT_LOG_FORMAT,
    DEFAULT_LOG_MAX_BYTES,
    LazyRotatingFileHandler,
    RedactingFormatter,
    SecretRedactingFilter,
    configure_rotating_logger,
    redact_sensitive_text,
    reset_managed_logger,
)
from udemy_common.paths import (
    APP_DIR_NAME,
    APP_MODE_ENV_VAR,
    DATA_DIR_ENV_VAR,
    ENV_FILE_ENV_VAR,
    PORTABLE_MARKER_FILENAME,
    CopiedFileVerification,
    DataMigrationError,
    DataMigrationReport,
    PathConfigurationError,
    RuntimePaths,
    copy_data_root_non_destructive,
    get_user_data_root,
    resolve_runtime_paths,
)

__all__ = [
    "APP_DIR_NAME",
    "APP_MODE_ENV_VAR",
    "CopiedFileVerification",
    "DATA_DIR_ENV_VAR",
    "DEFAULT_LOG_BACKUP_COUNT",
    "DEFAULT_LOG_FORMAT",
    "DEFAULT_LOG_MAX_BYTES",
    "DataMigrationError",
    "DataMigrationReport",
    "ENV_FILE_ENV_VAR",
    "LazyRotatingFileHandler",
    "PORTABLE_MARKER_FILENAME",
    "PathConfigurationError",
    "RedactingFormatter",
    "RuntimePaths",
    "SecretRedactingFilter",
    "TelegramConfigurationError",
    "configure_rotating_logger",
    "copy_data_root_non_destructive",
    "get_user_data_root",
    "load_env_explicit",
    "parse_telegram_api_hash",
    "parse_telegram_api_id",
    "redact_sensitive_text",
    "reset_managed_logger",
    "resolve_runtime_paths",
    "validate_telegram_credentials",
]
