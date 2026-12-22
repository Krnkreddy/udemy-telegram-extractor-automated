"""
udemy_link_manager/config.py — Configuration for Udemy Link Manager
===================================================================

Defines resolved application/data/portable paths, database locations,
default batch parameters, and UI defaults without depending on CWD.
"""

from __future__ import annotations

from pathlib import Path

from udemy_common.paths import RuntimePaths, resolve_runtime_paths

# Unified runtime paths (distinguishes install/source root, writable user data root,
# and optional portable marker mode). Does not create directories at import time.
RUNTIME_PATHS: RuntimePaths = resolve_runtime_paths()

APP_ROOT: Path = RUNTIME_PATHS.app_root
BUNDLE_ROOT: Path = RUNTIME_PATHS.bundle_root
USER_DATA_ROOT: Path = RUNTIME_PATHS.user_data_root
PORTABLE_ROOT: Path = RUNTIME_PATHS.portable_root
DATA_ROOT: Path = RUNTIME_PATHS.data_root
RUNTIME_MODE: str = RUNTIME_PATHS.mode
ENV_FILE: Path = RUNTIME_PATHS.env_file
CREDENTIALS_FILE: Path = RUNTIME_PATHS.credentials_file

# Backward-compatible alias for the read-only application/source root.
PROJECT_ROOT: Path = APP_ROOT

# Writable data directories and runtime state files
DATA_DIR: Path = RUNTIME_PATHS.data_dir
URLS_DIR: Path = RUNTIME_PATHS.urls_dir
CHECKPOINTS_DIR: Path = RUNTIME_PATHS.checkpoints_dir
STATE_DIR: Path = RUNTIME_PATHS.state_dir
BACKUPS_DIR: Path = RUNTIME_PATHS.db_backups_dir
SCRAPER_BACKUPS_DIR: Path = RUNTIME_PATHS.scraper_backups_dir
LOGS_DIR: Path = RUNTIME_PATHS.logs_dir
SESSIONS_DIR: Path = RUNTIME_PATHS.sessions_dir

PERMANENT_ARCHIVE_FILE: Path = RUNTIME_PATHS.permanent_archive_file
LATEST_RUN_FILE: Path = RUNTIME_PATHS.latest_run_file
CHECKPOINT_FILE: Path = RUNTIME_PATHS.seen_file

# Persistent tracking database and lock files
TRACKING_DB_FILE: Path = RUNTIME_PATHS.tracking_db_file
INSTANCE_LOCK_FILE: Path = RUNTIME_PATHS.instance_lock_file
SCRAPER_LOCK_FILE: Path = RUNTIME_PATHS.scraper_lock_file
LINK_MANAGER_LOG_FILE: Path = RUNTIME_PATHS.link_manager_log_file

# Batch opening tuning defaults
DEFAULT_BATCH_SIZE: int = 10
BATCH_SIZE_OPTIONS: tuple[int, ...] = (10, 20, 30, 50, 100)

DEFAULT_DELAY_SECONDS: float = 1.0
DELAY_OPTIONS: tuple[float, ...] = (0.5, 1.0, 2.0, 3.0)

# Window and UI defaults
APP_NAME: str = "Udemy Link Manager"
APP_VERSION: str = "1.0.0"
ORGANIZATION_NAME: str = "UdemyScraper"

DEFAULT_WINDOW_WIDTH: int = 1200
DEFAULT_WINDOW_HEIGHT: int = 800

# Allowed domains for Udemy links
APPROVED_UDEMY_DOMAINS: tuple[str, ...] = (
    "udemy.com",
    "www.udemy.com",
)
