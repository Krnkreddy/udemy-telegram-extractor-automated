"""
udemy_scraper/config.py — Configuration re-exporter
===================================================

Re-exports application settings from `config.settings` for package-internal use.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure config package can be imported even if not installed in editable mode
_root = Path(__file__).resolve().parent.parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from config.settings import (
    API_CREDENTIALS_SOURCE,
    API_HASH,
    API_HASH_ERROR,
    API_ID,
    API_ID_ERROR,
    APP_ROOT,
    BUNDLE_ROOT,
    CHANNEL,
    CLUSTER_GAP_THRESHOLD,
    CONNECT_RETRIES,
    CONNECT_RETRY_BASE,
    CREDENTIALS_FILE,
    CREDENTIAL_STORE_ERROR,
    CREDENTIAL_STORE_STATUS,
    DATA_ROOT,
    ENROLL_LABELS,
    ENV_FILE,
    LATEST_RUN_OUTPUT_FILE,
    LOCK_FILE,
    LOG_FILE,
    MAX_RESOLVE_RETRIES,
    MAX_SAVE_RETRIES,
    NAV_TIMEOUT_MS,
    OUTPUT_FILE,
    PORTABLE_ROOT,
    PROJECT_ROOT,
    RUNTIME_MODE,
    RUNTIME_PATHS,
    SAVE_INTERVAL,
    SAVE_RETRY_BASE_DELAY,
    SCRAPER_BACKUPS_DIR,
    SEEN_FILE,
    SESSION_NAME,
    S_DUPLICATE,
    S_ERROR,
    S_INDIRECT,
    S_NO_LINK,
    S_SAVED,
    S_UNRESOLVED,
    TelegramConfigurationError,
    USER_DATA_ROOT,
    validate_telegram_credentials,
)

__all__ = [
    "API_CREDENTIALS_SOURCE",
    "API_HASH",
    "API_HASH_ERROR",
    "API_ID",
    "API_ID_ERROR",
    "APP_ROOT",
    "BUNDLE_ROOT",
    "CHANNEL",
    "CLUSTER_GAP_THRESHOLD",
    "CONNECT_RETRIES",
    "CONNECT_RETRY_BASE",
    "CREDENTIALS_FILE",
    "CREDENTIAL_STORE_ERROR",
    "CREDENTIAL_STORE_STATUS",
    "DATA_ROOT",
    "ENROLL_LABELS",
    "ENV_FILE",
    "LATEST_RUN_OUTPUT_FILE",
    "LOCK_FILE",
    "LOG_FILE",
    "MAX_RESOLVE_RETRIES",
    "MAX_SAVE_RETRIES",
    "NAV_TIMEOUT_MS",
    "OUTPUT_FILE",
    "PORTABLE_ROOT",
    "PROJECT_ROOT",
    "RUNTIME_MODE",
    "RUNTIME_PATHS",
    "SAVE_INTERVAL",
    "SAVE_RETRY_BASE_DELAY",
    "SCRAPER_BACKUPS_DIR",
    "SEEN_FILE",
    "SESSION_NAME",
    "S_DUPLICATE",
    "S_ERROR",
    "S_INDIRECT",
    "S_NO_LINK",
    "S_SAVED",
    "S_UNRESOLVED",
    "TelegramConfigurationError",
    "USER_DATA_ROOT",
    "validate_telegram_credentials",
]
