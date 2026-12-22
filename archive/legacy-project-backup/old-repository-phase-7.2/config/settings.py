"""
config/settings.py — Application configuration and environment settings
=======================================================================

**What this module does:**
    Centralises all application settings, file paths, tuning parameters,
    and Telegram API configuration.

**Why it exists:**
    Having a dedicated configuration package prevents hardcoding settings
    across different parts of the project, allows easy tuning, and ensures
    sensitive credentials remain in environment variables or a local `.env` file.

**Who uses it:**
    Used throughout the scraper modules (`src/udemy_scraper/`), CLI scripts,
    maintenance utilities, and tests.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Ensure src/ is importable when config.settings is imported directly.
_APP_ROOT_HINT = Path(__file__).resolve().parent.parent
_SRC_HINT = _APP_ROOT_HINT / "src"
if _SRC_HINT.is_dir() and str(_SRC_HINT) not in sys.path:
    sys.path.insert(0, str(_SRC_HINT))

from udemy_common.env_config import (
    TelegramConfigurationError,
    load_env_explicit,
    parse_telegram_api_hash,
    parse_telegram_api_id,
    validate_telegram_credentials,
)
from udemy_common.paths import RuntimePaths, resolve_runtime_paths

# ═══════════════════════════════════════════════════════════════════════════
# RESOLVED RUNTIME PATHS (APP ROOT VS WRITABLE DATA ROOT VS PORTABLE ROOT)
# ═══════════════════════════════════════════════════════════════════════════
RUNTIME_PATHS: RuntimePaths = resolve_runtime_paths()

APP_ROOT: Path = RUNTIME_PATHS.app_root
BUNDLE_ROOT: Path = RUNTIME_PATHS.bundle_root
USER_DATA_ROOT: Path = RUNTIME_PATHS.user_data_root
PORTABLE_ROOT: Path = RUNTIME_PATHS.portable_root
DATA_ROOT: Path = RUNTIME_PATHS.data_root
RUNTIME_MODE: str = RUNTIME_PATHS.mode
ENV_FILE: Path = RUNTIME_PATHS.env_file

# Backward-compatible alias for read-only application/source root.
PROJECT_ROOT: Path = APP_ROOT

# Load .env deterministically from the resolved writable/override ENV_FILE
# without relying on CWD. Process environment variables take precedence.
load_env_explicit(ENV_FILE, override=False)

# ═══════════════════════════════════════════════════════════════════════════
# TELEGRAM API CREDENTIALS (SAFE LAZY VALIDATION)
# ═══════════════════════════════════════════════════════════════════════════
# Read from environment variables (TELEGRAM_API_ID, TELEGRAM_API_HASH).
# Placeholders or missing values do not crash module import; validate at use.
API_ID: int
API_ID_ERROR: str | None
API_ID, API_ID_ERROR = parse_telegram_api_id(os.getenv("TELEGRAM_API_ID"))

API_HASH: str
API_HASH_ERROR: str | None
API_HASH, API_HASH_ERROR = parse_telegram_api_hash(os.getenv("TELEGRAM_API_HASH"))

# ═══════════════════════════════════════════════════════════════════════════
# TARGET TELEGRAM CHANNEL & SESSIONS
# ═══════════════════════════════════════════════════════════════════════════
CHANNEL: str = os.getenv("TELEGRAM_CHANNEL", "udemyzap").strip() or "udemyzap"
SESSION_NAME: str = str(RUNTIME_PATHS.session_file_stem)

# ═══════════════════════════════════════════════════════════════════════════
# DATA FILE PATHS (WRITABLE DATA ROOT — NEVER DIRTY INSTALL DIR)
# ═══════════════════════════════════════════════════════════════════════════
SEEN_FILE: Path = RUNTIME_PATHS.seen_file
OUTPUT_FILE: Path = RUNTIME_PATHS.permanent_archive_file
LATEST_RUN_OUTPUT_FILE: Path = RUNTIME_PATHS.latest_run_file
LOG_FILE: Path = RUNTIME_PATHS.log_file
LOCK_FILE: Path = RUNTIME_PATHS.scraper_lock_file
SCRAPER_BACKUPS_DIR: Path = RUNTIME_PATHS.scraper_backups_dir

# ═══════════════════════════════════════════════════════════════════════════
# PERSISTENCE & RETRY TUNING
# ═══════════════════════════════════════════════════════════════════════════
# Checkpoint write frequency (messages between disk saves)
SAVE_INTERVAL: int = 50

# Atomic save retry attempts and exponential backoff base delay (seconds)
MAX_SAVE_RETRIES: int = 5
SAVE_RETRY_BASE_DELAY: float = 0.3

# ═══════════════════════════════════════════════════════════════════════════
# PLAYWRIGHT RESOLVER SETTINGS (INDIRECT ENROLLMENT URLS)
# ═══════════════════════════════════════════════════════════════════════════
ENROLL_LABELS: tuple[str, ...] = ("enroll", "free", "coupon", "claim", "get course")
MAX_RESOLVE_RETRIES: int = 3
NAV_TIMEOUT_MS: int = 20_000

# ═══════════════════════════════════════════════════════════════════════════
# TELEGRAM CONNECTION RETRY SETTINGS
# ═══════════════════════════════════════════════════════════════════════════
CONNECT_RETRIES: int = 5
CONNECT_RETRY_BASE: float = 2.0

# ═══════════════════════════════════════════════════════════════════════════
# GAP DETECTION CLUSTERING
# ═══════════════════════════════════════════════════════════════════════════
# Threshold to separate contiguous scanned blocks from deleted-message gaps.
CLUSTER_GAP_THRESHOLD: int = 500

# ═══════════════════════════════════════════════════════════════════════════
# MESSAGE PROCESSING STATUS STRINGS
# ═══════════════════════════════════════════════════════════════════════════
S_SAVED: str = "saved"
S_DUPLICATE: str = "duplicate"
S_INDIRECT: str = "queued_for_resolution"
S_UNRESOLVED: str = "unresolved"
S_NO_LINK: str = "no_link"
S_ERROR: str = "error"
