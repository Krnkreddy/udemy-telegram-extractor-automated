"""
udemy_link_manager/database/tracking_db.py — Persistent tracking database
=========================================================================

Manages the SQLite database that persists opened link records, opening sessions,
granular URL opening events, collections, and user preferences across application restarts.
Fully WAL-safe with transactional schema migrations, backup/restore, and crash recovery.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import platform
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Generator, Iterable, List, Optional, Tuple

from udemy_link_manager.config import (
    BACKUPS_DIR,
    INSTANCE_LOCK_FILE,
    TRACKING_DB_FILE,
)
from udemy_link_manager.models import (
    BatchSession,
    CourseCollection,
    EventType,
    UrlOpeningEvent,
)
from udemy_link_manager.services.tag_service import (
    format_tags,
    merge_tags,
    parse_tags,
    remove_tags_from_string,
)

CURRENT_SCHEMA_VERSION = 2
_DEFAULT_BACKUPS_DIR = BACKUPS_DIR
_DEFAULT_TRACKING_DB_FILE = TRACKING_DB_FILE


class DatabaseMigrationError(Exception):
    """Raised when database schema migration or validation fails."""


class DatabaseSchemaDowngradeError(DatabaseMigrationError):
    """Raised when attempting to open a database whose schema version is newer than supported."""

    def __init__(
        self,
        detected_version: int,
        supported_version: int,
        db_path: Optional[Path] = None,
        message: Optional[str] = None,
    ) -> None:
        self.detected_version = detected_version
        self.supported_version = supported_version
        self.db_path = db_path
        target = f" '{db_path}'" if db_path is not None else ""
        detail = message or (
            f"Database{target} uses schema version {detected_version}, which is newer than "
            f"this application's supported version {supported_version}. Opening or migrating "
            "it with an older application version is blocked to prevent data loss. "
            "Upgrade Udemy Link Manager before accessing this database."
        )
        super().__init__(detail)


class DatabaseIntegrityError(Exception):
    """Raised when database integrity check fails."""


class DatabaseBackupError(Exception):
    """Raised when database backup or restore fails."""


class SingleInstanceError(Exception):
    """Raised when another Link Manager instance is already active."""


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


def get_date_range_bounds(
    range_type: str,
    custom_start: Optional[str] = None,
    custom_end: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Calculate ISO UTC [start, end] boundary strings for filtering.

    Supported range_type:
    - 'today': start of today (00:00:00 UTC) to current time.
    - 'yesterday': start of yesterday (00:00:00 UTC) to end of yesterday (23:59:59 UTC).
    - 'last_7_days': exactly 7 days prior to current time.
    - 'custom': explicitly supplied custom_start and custom_end strings.
    """
    now = datetime.now(timezone.utc)
    rtype = (range_type or "today").strip().lower()

    if rtype == "today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        end = now.isoformat()
        return start, end
    elif rtype == "yesterday":
        yesterday = now - timedelta(days=1)
        start = yesterday.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        end = yesterday.replace(hour=23, minute=59, second=59, microsecond=999999).isoformat()
        return start, end
    elif rtype in ("last_7_days", "week", "7_days"):
        start = (now - timedelta(days=7)).isoformat()
        end = now.isoformat()
        return start, end
    elif rtype == "custom":
        start = custom_start or (now - timedelta(days=30)).isoformat()
        end = custom_end or now.isoformat()
        return start, end
    else:
        start = (now - timedelta(days=30)).isoformat()
        end = now.isoformat()
        return start, end


def is_pid_alive(pid: int) -> bool:
    """Check whether a process with the given PID is currently active."""
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid
        )
        if not handle:
            err = ctypes.windll.kernel32.GetLastError()
            ERROR_ACCESS_DENIED = 5
            # Inconclusive / access denied must fail safely by treating process as alive
            if err == ERROR_ACCESS_DENIED:
                return True
            return False
        exit_code = ctypes.c_ulong()
        try:
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                STILL_ACTIVE = 259
                return exit_code.value == STILL_ACTIVE
            err = ctypes.windll.kernel32.GetLastError()
            if err == ERROR_ACCESS_DENIED:
                return True
            return False
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
            return True
        except PermissionError:
            # Process exists, lacking permission to signal -> alive
            return True
        except (OSError, ProcessLookupError):
            return False


class InstanceLock:
    """
    Guarantees exclusive single-instance protection for the Link Manager database.

    Uses an atomic OS-level kernel file lock (.oslock) backed by an open file descriptor
    (msvcrt.locking on Windows, fcntl on POSIX), paired with structured JSON metadata
    (.lock) for diagnostics and UI warning dialogs.

    Guarantees:
    - Kernel-enforced exclusive mutual exclusion across all processes.
    - Zero TOCTOU / check-then-act races during concurrent acquisition attempts.
    - Automatic kernel-level release upon process termination or crash.
    - Safe non-owner release rejection.
    - Resilient handling of malformed metadata records.
    """

    def __init__(self, lock_file: Optional[Path] = None):
        self.lock_file = (lock_file or INSTANCE_LOCK_FILE).resolve()
        self.oslock_file = self.lock_file.with_suffix(".oslock")
        self._acquired = False
        self._fd: Optional[int] = None
        self._owner_pid: Optional[int] = None

    def acquire(self) -> bool:
        """
        Acquire the instance lock exclusively.
        Returns True if acquired, False if held by another living process.
        """
        if self._acquired:
            return True

        self.lock_file.parent.mkdir(parents=True, exist_ok=True)

        try:
            fd = os.open(str(self.oslock_file), os.O_CREAT | os.O_RDWR, 0o666)
        except OSError:
            return False

        # Attempt atomic non-blocking exclusive kernel lock
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, IOError):
            os.close(fd)
            return False

        # Exclusive kernel lock secured. Write JSON metadata to companion lock file
        try:
            payload = {
                "pid": os.getpid(),
                "hostname": platform.node(),
                "started_at": _utc_now_iso(),
            }
            self.lock_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass

        self._fd = fd
        self._acquired = True
        self._owner_pid = os.getpid()
        return True

    def release(self) -> None:
        """
        Release the instance lock if owned by the current process.
        Non-owners or unacquired instances cannot release or alter the lock.
        """
        if not self._acquired or self._fd is None:
            return

        try:
            # 1. Unlink metadata lock file
            try:
                self.lock_file.unlink(missing_ok=True)
            except Exception:
                pass

            # 2. Unlock kernel byte lock
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(self._fd, 0, os.SEEK_SET)
                    msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._fd, fcntl.LOCK_UN)
            except Exception:
                pass

            # 3. Close file descriptor
            try:
                os.close(self._fd)
            except Exception:
                pass

            # 4. Remove companion oslock file
            try:
                self.oslock_file.unlink(missing_ok=True)
            except Exception:
                pass
        finally:
            self._fd = None
            self._acquired = False
            self._owner_pid = None

    def is_locked(self) -> Tuple[bool, Optional[int]]:
        """
        Return (is_locked, owning_pid).
        Tests kernel lock state and reads companion lock file metadata.
        """
        if self._acquired:
            return True, self._owner_pid or os.getpid()

        if not self.oslock_file.exists():
            return False, None

        try:
            fd = os.open(str(self.oslock_file), os.O_RDWR, 0o666)
        except OSError:
            return True, self._read_pid_from_file()

        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                # Lock succeeded: no active process holds it
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                os.close(fd)
                return False, None
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
                return False, None
        except (OSError, IOError):
            os.close(fd)
            return True, self._read_pid_from_file()

    def _read_pid_from_file(self) -> Optional[int]:
        """Safely read owning PID from metadata file."""
        try:
            content = self.lock_file.read_text(encoding="utf-8")
            data = json.loads(content)
            pid = int(data.get("pid", 0))
            return pid if pid > 0 else None
        except Exception:
            return None


class TrackingDatabase:
    """
    Thread-safe SQLite tracking database manager.

    Maintains tables:
    - schema_meta: Version metadata and migration history.
    - opened_links: Tracks canonical URLs, launch status, open count, favorites, tags, notes.
    - url_opening_events: Granular timestamped event log for every launch attempt.
    - opening_sessions: Logs batch execution metrics and history with PID ownership.
    - collections & collection_items: User-defined categories and smart collections.
    - app_settings: Key-value settings for 'Continue Where I Left Off'.
    """

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or TRACKING_DB_FILE
        self._lock = threading.RLock()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        """Create and configure a SQLite connection with WAL mode enabled."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _parse_schema_version_value(self, raw_value: Any) -> int:
        """Validate and normalize a version value read from schema_meta."""
        if raw_value is None:
            return 1
        if isinstance(raw_value, bool) or not isinstance(raw_value, int):
            if isinstance(raw_value, str) and raw_value.strip().lstrip("+-").isdigit():
                return int(raw_value.strip())
            raise DatabaseMigrationError(
                f"Invalid non-integer schema_meta version {raw_value!r} in '{self.db_path}'."
            )
        return raw_value

    def _inspect_existing_schema_version_ro(self) -> Optional[int]:
        """
        Inspect an existing database file strictly read-only without changing WAL/journal headers.

        Returns None when the database file does not exist or is 0 bytes.
        """
        if not self.db_path.is_file():
            return None
        try:
            if self.db_path.stat().st_size == 0:
                return None
        except OSError:
            return None

        resolved = self.db_path.resolve()
        wal_sidecar = resolved.with_name(resolved.name + "-wal")
        conn: Optional[sqlite3.Connection] = None
        try:
            if not wal_sidecar.exists():
                # Immutable mode reads cleanly without creating empty -wal/-shm sidecars on WAL DBs.
                conn = sqlite3.connect(
                    f"{resolved.as_uri()}?mode=ro&immutable=1", uri=True, timeout=30.0
                )
            else:
                try:
                    conn = sqlite3.connect(
                        f"{resolved.as_uri()}?mode=ro", uri=True, timeout=30.0
                    )
                except sqlite3.OperationalError as exc:
                    if getattr(exc, "sqlite_errorcode", None) == 1294:
                        conn = sqlite3.connect(
                            f"{resolved.as_uri()}?mode=ro&immutable=1", uri=True, timeout=30.0
                        )
                    else:
                        raise
            conn.execute("PRAGMA query_only = ON;")
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table';"
                ).fetchall()
            }
            if "schema_meta" in tables:
                row = conn.execute("SELECT MAX(version) FROM schema_meta;").fetchone()
                return self._parse_schema_version_value(row[0] if row else None)
            if "opened_links" in tables:
                return 1
            return 0
        except sqlite3.DatabaseError:
            return None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _assert_supported_schema_version_ro(self) -> None:
        """Raise DatabaseSchemaDowngradeError before any write if DB version > CURRENT_SCHEMA_VERSION."""
        existing_version = self._inspect_existing_schema_version_ro()
        if existing_version is not None and existing_version > CURRENT_SCHEMA_VERSION:
            raise DatabaseSchemaDowngradeError(
                existing_version,
                CURRENT_SCHEMA_VERSION,
                self.db_path,
            )

    def _init_db(self) -> None:
        """Create tables or migrate existing schema to CURRENT_SCHEMA_VERSION."""
        with self._lock:
            # Read-only pre-check prevents WAL mode transitions or writes on newer-schema DBs.
            self._assert_supported_schema_version_ro()

            # Check if database already exists
            conn = self._get_connection()
            try:
                tables = [
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                ]

                if "schema_meta" in tables:
                    row = conn.execute(
                        "SELECT MAX(version) FROM schema_meta;"
                    ).fetchone()
                    version = self._parse_schema_version_value(row[0] if row else None)
                    if version > CURRENT_SCHEMA_VERSION:
                        raise DatabaseSchemaDowngradeError(
                            version,
                            CURRENT_SCHEMA_VERSION,
                            self.db_path,
                        )
                    if version < CURRENT_SCHEMA_VERSION:
                        conn.close()
                        self.migrate_to_v2()
                        return
                    else:
                        # Ensure session_type column exists
                        session_cols = [
                            r[1]
                            for r in conn.execute("PRAGMA table_info(opening_sessions);").fetchall()
                        ]
                        if "session_type" not in session_cols:
                            conn.execute("ALTER TABLE opening_sessions ADD COLUMN session_type TEXT DEFAULT 'initial_batch';")
                            conn.commit()
                elif "opened_links" in tables:
                    # Legacy v1 database without schema_meta
                    conn.close()
                    self.migrate_to_v2()
                    return
                else:
                    # Fresh database: initialize schema v2 directly
                    conn.executescript("""
                        CREATE TABLE IF NOT EXISTS schema_meta (
                            version INTEGER PRIMARY KEY,
                            applied_at TEXT NOT NULL,
                            description TEXT NOT NULL,
                            backup_file TEXT,
                            backup_sha256 TEXT
                        );

                        CREATE TABLE IF NOT EXISTS opened_links (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            canonical_url TEXT NOT NULL UNIQUE,
                            original_url TEXT NOT NULL,
                            source_file TEXT NOT NULL,
                            first_opened_at TEXT NOT NULL,
                            last_opened_at TEXT NOT NULL,
                            opening_status TEXT NOT NULL,
                            open_count INTEGER NOT NULL DEFAULT 1,
                            last_error TEXT,
                            is_favorite INTEGER NOT NULL DEFAULT 0,
                            tags TEXT NOT NULL DEFAULT '',
                            notes TEXT NOT NULL DEFAULT ''
                        );

                        CREATE UNIQUE INDEX IF NOT EXISTS idx_opened_canonical
                        ON opened_links (canonical_url);

                        CREATE INDEX IF NOT EXISTS idx_opened_status
                        ON opened_links (opening_status);

                        CREATE INDEX IF NOT EXISTS idx_opened_favorite
                        ON opened_links (is_favorite);

                        CREATE TABLE IF NOT EXISTS url_opening_events (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            session_id INTEGER REFERENCES opening_sessions(id) ON DELETE SET NULL,
                            canonical_url TEXT NOT NULL,
                            original_url TEXT NOT NULL,
                            opened_at TEXT NOT NULL,
                            event_type TEXT NOT NULL,
                            status TEXT NOT NULL,
                            error_message TEXT,
                            metadata_json TEXT
                        );

                        CREATE INDEX IF NOT EXISTS idx_events_canonical
                        ON url_opening_events (canonical_url);

                        CREATE INDEX IF NOT EXISTS idx_events_session
                        ON url_opening_events (session_id);

                        CREATE INDEX IF NOT EXISTS idx_events_opened_at
                        ON url_opening_events (opened_at);

                        CREATE INDEX IF NOT EXISTS idx_events_status
                        ON url_opening_events (status);

                        CREATE INDEX IF NOT EXISTS idx_events_type
                        ON url_opening_events (event_type);

                        CREATE TABLE IF NOT EXISTS opening_sessions (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            started_at TEXT NOT NULL,
                            completed_at TEXT,
                            total_requested INTEGER NOT NULL DEFAULT 0,
                            total_launched INTEGER NOT NULL DEFAULT 0,
                            total_failed INTEGER NOT NULL DEFAULT 0,
                            total_skipped INTEGER NOT NULL DEFAULT 0,
                            batch_size INTEGER NOT NULL DEFAULT 10,
                            delay_seconds REAL NOT NULL DEFAULT 1.0,
                            status TEXT NOT NULL,
                            pid INTEGER,
                            hostname TEXT,
                            heartbeat_at TEXT,
                            interrupted_reason TEXT,
                            session_type TEXT DEFAULT 'initial_batch'
                        );

                        CREATE TABLE IF NOT EXISTS collections (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            name TEXT NOT NULL UNIQUE,
                            description TEXT,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL,
                            is_smart INTEGER NOT NULL DEFAULT 0,
                            filter_query_json TEXT
                        );

                        CREATE TABLE IF NOT EXISTS collection_items (
                            collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
                            canonical_url TEXT NOT NULL,
                            added_at TEXT NOT NULL,
                            PRIMARY KEY (collection_id, canonical_url)
                        );

                        CREATE INDEX IF NOT EXISTS idx_coll_items_url
                        ON collection_items (canonical_url);

                        CREATE TABLE IF NOT EXISTS app_settings (
                            key TEXT PRIMARY KEY,
                            value TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        );
                    """)
                    now = _utc_now_iso()
                    conn.execute(
                        """
                        INSERT INTO schema_meta (version, applied_at, description, backup_file, backup_sha256)
                        VALUES (?, ?, 'Initial schema v2 setup', NULL, NULL);
                        """,
                        (CURRENT_SCHEMA_VERSION, now),
                    )
                    conn.commit()
            finally:
                conn.close()

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager providing an exclusive transactional connection."""
        with self._lock:
            conn = self._get_connection()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    # -------------------------------------------------------------------------
    # Connection Lifecycle Note:
    # TrackingDatabase maintains no persistent SQLite connection objects or pools.
    # Every database operation acquires an ephemeral connection inside self.transaction()
    # or an explicit try/finally block, ensuring conn.close() executes unconditionally
    # on block exit. Hence, no persistent handles remain open across calls.
    # -------------------------------------------------------------------------

    # -------------------------------------------------------------------------
    # Schema Versioning & Migration
    # -------------------------------------------------------------------------

    def get_schema_version(self) -> int:
        """Return the current database schema version."""
        with self.transaction() as conn:
            tables = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table';"
                ).fetchall()
            ]
            if "schema_meta" not in tables:
                return 1 if "opened_links" in tables else 0
            row = conn.execute("SELECT MAX(version) FROM schema_meta;").fetchone()
            return int(row[0]) if row and row[0] is not None else 1

    def verify_database_integrity(self) -> Tuple[bool, List[str]]:
        """Run PRAGMA integrity_check on the database. Returns (is_valid, messages)."""
        with self._lock:
            with self.transaction() as conn:
                results = [
                    r[0] for r in conn.execute("PRAGMA integrity_check;").fetchall()
                ]
                return (results == ["ok"]), results

    def backup_database(self, dest_path: Optional[Path] = None) -> Tuple[Path, str]:
        """
        Perform a consistent, WAL-safe online backup using sqlite3.Connection.backup().

        Verifies the created backup using PRAGMA integrity_check.
        Computes and returns (backup_path, sha256_hash).
        Guarantees that an existing backup file is never overwritten.
        """
        with self._lock:
            if dest_path is None:
                use_configured_backups = (
                    BACKUPS_DIR != _DEFAULT_BACKUPS_DIR
                    or self.db_path.resolve() == TRACKING_DB_FILE.resolve()
                )
                target_backups_dir = (
                    BACKUPS_DIR if use_configured_backups else (self.db_path.parent / "backups")
                )
                target_backups_dir.mkdir(parents=True, exist_ok=True)
                timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
                dest_path = target_backups_dir / f"opened_links_backup_{timestamp_str}.sqlite3"
            else:
                dest_path.parent.mkdir(parents=True, exist_ok=True)

            if dest_path.exists():
                raise FileExistsError(
                    f"Backup destination file already exists and will not be overwritten: {dest_path}"
                )

            src_conn = self._get_connection()
            try:
                dest_conn = sqlite3.connect(str(dest_path), timeout=30.0)
                try:
                    src_conn.backup(dest_conn)
                finally:
                    dest_conn.close()
            finally:
                src_conn.close()

            # Verify backup file integrity
            verify_conn = sqlite3.connect(
                f"file:{dest_path.as_posix()}?mode=ro", uri=True
            )
            try:
                results = [
                    r[0]
                    for r in verify_conn.execute("PRAGMA integrity_check;").fetchall()
                ]
                if results != ["ok"]:
                    dest_path.unlink(missing_ok=True)
                    raise DatabaseIntegrityError(
                        f"Created backup failed integrity check: {results}"
                    )
            finally:
                verify_conn.close()

            with open(dest_path, "rb") as f:
                sha256_hash = hashlib.sha256(f.read()).hexdigest()

            return dest_path, sha256_hash

    def restore_database(self, backup_path: Path) -> None:
        """
        Safely restore the active database from a verified backup file.

        Verifies backup integrity prior to restore, copies pages using SQLite backup API,
        and re-verifies target database integrity.
        """
        if not backup_path.exists():
            raise FileNotFoundError(f"Backup file does not exist: {backup_path}")

        # Pre-verify backup integrity
        try:
            verify_conn = sqlite3.connect(
                f"file:{backup_path.as_posix()}?mode=ro", uri=True
            )
            try:
                results = [
                    r[0]
                    for r in verify_conn.execute("PRAGMA integrity_check;").fetchall()
                ]
                if results != ["ok"]:
                    raise DatabaseIntegrityError(
                        f"Cannot restore corrupt backup: {results}"
                    )
                backup_tables = {
                    r[0]
                    for r in verify_conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                if "schema_meta" in backup_tables:
                    ver_row = verify_conn.execute("SELECT MAX(version) FROM schema_meta;").fetchone()
                    backup_ver = self._parse_schema_version_value(ver_row[0] if ver_row else None)
                    if backup_ver > CURRENT_SCHEMA_VERSION:
                        raise DatabaseSchemaDowngradeError(
                            backup_ver,
                            CURRENT_SCHEMA_VERSION,
                            backup_path,
                        )
            finally:
                verify_conn.close()
        except sqlite3.Error as exc:
            raise DatabaseIntegrityError(
                f"Cannot restore corrupt backup (invalid database): {exc}"
            ) from exc

        with self._lock:
            backup_conn = sqlite3.connect(
                f"file:{backup_path.as_posix()}?mode=ro", uri=True
            )
            dest_conn = self._get_connection()
            try:
                backup_conn.backup(dest_conn)
            finally:
                backup_conn.close()
                dest_conn.close()

            is_ok, msgs = self.verify_database_integrity()
            if not is_ok:
                raise DatabaseIntegrityError(
                    f"Target database failed integrity check after restore: {msgs}"
                )

    def migrate_to_v2(self, _simulate_failure_step: Optional[str] = None) -> int:
        """
        Safely and idempotently migrate a Version 1 database to Version 2.

        Steps:
        1. Pre-validates current state and creates a verified WAL backup.
        2. Applies schema additions (columns, new tables, indexes).
        3. Backfills verifiable historical records as 'legacy_summary' events without fabrication.
        4. Validates post-migration counts, constraints, and PRAGMA integrity.
        5. Automatically rolls back and restores from backup on failure.
        """
        with self._lock:
            self._assert_supported_schema_version_ro()
            curr_version = self.get_schema_version()
            if curr_version > CURRENT_SCHEMA_VERSION:
                raise DatabaseSchemaDowngradeError(
                    curr_version,
                    CURRENT_SCHEMA_VERSION,
                    self.db_path,
                )
            if curr_version >= 2:
                return curr_version

            # 1. Capture snapshot of pre-migration state for preservation verification
            pre_opened_rows = []
            pre_session_rows = []
            pre_setting_rows = []

            with self.transaction() as conn:
                pre_opened_rows = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM opened_links ORDER BY id ASC;").fetchall()
                ]
                pre_session_rows = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM opening_sessions ORDER BY id ASC;").fetchall()
                ]
                pre_setting_rows = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM app_settings ORDER BY key ASC;").fetchall()
                ]

            # 2. Create verified pre-migration backup
            backup_path, backup_sha256 = self.backup_database()

            try:
                if _simulate_failure_step == "before_schema":
                    raise RuntimeError("Simulated failure before schema modification")

                with self.transaction() as conn:
                    # 3. Create schema_meta table
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS schema_meta (
                            version INTEGER PRIMARY KEY,
                            applied_at TEXT NOT NULL,
                            description TEXT NOT NULL,
                            backup_file TEXT,
                            backup_sha256 TEXT
                        );
                    """)

                    # 4. Enhance opened_links with is_favorite, tags, notes
                    opened_cols = [
                        r[1]
                        for r in conn.execute("PRAGMA table_info(opened_links);").fetchall()
                    ]
                    if "is_favorite" not in opened_cols:
                        conn.execute(
                            "ALTER TABLE opened_links ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0;"
                        )
                    if "tags" not in opened_cols:
                        conn.execute(
                            "ALTER TABLE opened_links ADD COLUMN tags TEXT NOT NULL DEFAULT '';"
                        )
                    if "notes" not in opened_cols:
                        conn.execute(
                            "ALTER TABLE opened_links ADD COLUMN notes TEXT NOT NULL DEFAULT '';"
                        )

                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_opened_favorite ON opened_links (is_favorite);"
                    )

                    # 5. Create url_opening_events table
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS url_opening_events (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            session_id INTEGER REFERENCES opening_sessions(id) ON DELETE SET NULL,
                            canonical_url TEXT NOT NULL,
                            original_url TEXT NOT NULL,
                            opened_at TEXT NOT NULL,
                            event_type TEXT NOT NULL,
                            status TEXT NOT NULL,
                            error_message TEXT,
                            metadata_json TEXT
                        );
                    """)
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_events_canonical ON url_opening_events (canonical_url);"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_events_session ON url_opening_events (session_id);"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_events_opened_at ON url_opening_events (opened_at);"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_events_status ON url_opening_events (status);"
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_events_type ON url_opening_events (event_type);"
                    )

                    # 6. Enhance opening_sessions with pid, hostname, heartbeat_at, interrupted_reason
                    session_cols = [
                        r[1]
                        for r in conn.execute("PRAGMA table_info(opening_sessions);").fetchall()
                    ]
                    if "pid" not in session_cols:
                        conn.execute("ALTER TABLE opening_sessions ADD COLUMN pid INTEGER;")
                    if "hostname" not in session_cols:
                        conn.execute("ALTER TABLE opening_sessions ADD COLUMN hostname TEXT;")
                    if "heartbeat_at" not in session_cols:
                        conn.execute("ALTER TABLE opening_sessions ADD COLUMN heartbeat_at TEXT;")
                    if "interrupted_reason" not in session_cols:
                        conn.execute(
                            "ALTER TABLE opening_sessions ADD COLUMN interrupted_reason TEXT;"
                        )
                    if "session_type" not in session_cols:
                        conn.execute(
                            "ALTER TABLE opening_sessions ADD COLUMN session_type TEXT DEFAULT 'initial_batch';"
                        )

                    # 7. Create collections and collection_items
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS collections (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            name TEXT NOT NULL UNIQUE,
                            description TEXT,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL,
                            is_smart INTEGER NOT NULL DEFAULT 0,
                            filter_query_json TEXT
                        );
                    """)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS collection_items (
                            collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
                            canonical_url TEXT NOT NULL,
                            added_at TEXT NOT NULL,
                            PRIMARY KEY (collection_id, canonical_url)
                        );
                    """)
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_coll_items_url ON collection_items (canonical_url);"
                    )

                    # 8. Backfill verifiable historical records without fabrication
                    # Check if session 1 matches legacy batch
                    session_1 = conn.execute(
                        "SELECT * FROM opening_sessions WHERE id = 1;"
                    ).fetchone()
                    session_1_range = None
                    if session_1:
                        session_1_range = (
                            session_1["started_at"],
                            session_1["completed_at"] or session_1["started_at"],
                        )

                    for row in pre_opened_rows:
                        canon = row["canonical_url"]
                        orig = row["original_url"]
                        first_time = row["first_opened_at"]
                        last_time = row["last_opened_at"]
                        status = row["opening_status"]
                        open_count = row["open_count"]
                        last_error = row["last_error"]

                        # Determine if this row's opening matches session 1
                        matched_session_id = None
                        if session_1_range and session_1_range[0] <= first_time <= session_1_range[1]:
                            matched_session_id = 1

                        if first_time == last_time:
                            # Single verifiable timestamp
                            meta = {
                                "legacy_classification": "legacy_summary",
                                "open_count": open_count,
                                "first_opened_at": first_time,
                                "last_opened_at": last_time,
                                "intermediate_timestamps_unavailable": False if open_count == 1 else True,
                                "verifiable_point": "single_recorded_open",
                            }
                            conn.execute(
                                """
                                INSERT INTO url_opening_events (
                                    session_id, canonical_url, original_url, opened_at,
                                    event_type, status, error_message, metadata_json
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                                """,
                                (
                                    matched_session_id,
                                    canon,
                                    orig,
                                    first_time,
                                    EventType.LEGACY_SUMMARY.value,
                                    status,
                                    last_error,
                                    json.dumps(meta),
                                ),
                            )
                        else:
                            # Exactly two verifiable timestamps: first and last
                            meta_first = {
                                "legacy_classification": "legacy_summary",
                                "open_count": open_count,
                                "first_opened_at": first_time,
                                "last_opened_at": last_time,
                                "intermediate_timestamps_unavailable": True,
                                "verifiable_point": "first_recorded_open",
                            }
                            conn.execute(
                                """
                                INSERT INTO url_opening_events (
                                    session_id, canonical_url, original_url, opened_at,
                                    event_type, status, error_message, metadata_json
                                ) VALUES (?, ?, ?, ?, ?, 'launch_requested', NULL, ?);
                                """,
                                (
                                    matched_session_id,
                                    canon,
                                    orig,
                                    first_time,
                                    EventType.LEGACY_SUMMARY.value,
                                    json.dumps(meta_first),
                                ),
                            )

                            meta_last = {
                                "legacy_classification": "legacy_summary",
                                "open_count": open_count,
                                "first_opened_at": first_time,
                                "last_opened_at": last_time,
                                "intermediate_timestamps_unavailable": True,
                                "verifiable_point": "last_recorded_open",
                            }
                            conn.execute(
                                """
                                INSERT INTO url_opening_events (
                                    session_id, canonical_url, original_url, opened_at,
                                    event_type, status, error_message, metadata_json
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                                """,
                                (
                                    None,
                                    canon,
                                    orig,
                                    last_time,
                                    EventType.LEGACY_SUMMARY.value,
                                    status,
                                    last_error,
                                    json.dumps(meta_last),
                                ),
                            )

                    if _simulate_failure_step == "before_version_insert":
                        raise RuntimeError("Simulated failure before version record insert")

                    # 9. Record Version 2 in schema_meta
                    now = _utc_now_iso()
                    conn.execute(
                        """
                        INSERT INTO schema_meta (version, applied_at, description, backup_file, backup_sha256)
                        VALUES (2, ?, 'Schema v2: Granular events, collections, favorites/tags, and crash recovery', ?, ?);
                        """,
                        (now, str(backup_path), backup_sha256),
                    )

                # 10. Explicit Post-Migration Verification
                self._validate_v2_migration(
                    pre_opened_rows=pre_opened_rows,
                    pre_session_rows=pre_session_rows,
                    pre_setting_rows=pre_setting_rows,
                )

                if _simulate_failure_step == "during_validation":
                    raise RuntimeError("Simulated failure during validation step")

                return 2

            except Exception as exc:
                # Automatic Rollback and Database Restore
                try:
                    self.restore_database(backup_path)
                except Exception as restore_exc:
                    raise DatabaseMigrationError(
                        f"Migration failed ({exc}) AND restore failed: {restore_exc}"
                    ) from exc
                raise DatabaseMigrationError(
                    f"Migration to v2 failed and database was safely restored from backup: {exc}"
                ) from exc

    def _validate_v2_migration(
        self,
        pre_opened_rows: List[Dict[str, Any]],
        pre_session_rows: List[Dict[str, Any]],
        pre_setting_rows: List[Dict[str, Any]],
    ) -> None:
        """Explicitly validate that all tables, rows, settings, and indexes are intact."""
        with self.transaction() as conn:
            # Check PRAGMA integrity
            results = [
                r[0] for r in conn.execute("PRAGMA integrity_check;").fetchall()
            ]
            if results != ["ok"]:
                raise DatabaseIntegrityError(f"Post-migration integrity check failed: {results}")

            # Verify tables exist
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table';"
                ).fetchall()
            }
            required_tables = {
                "schema_meta",
                "opened_links",
                "url_opening_events",
                "opening_sessions",
                "collections",
                "collection_items",
                "app_settings",
            }
            missing = required_tables - tables
            if missing:
                raise DatabaseMigrationError(f"Missing required tables after migration: {missing}")

            # Verify schema version
            ver_row = conn.execute("SELECT MAX(version) FROM schema_meta;").fetchone()
            if not ver_row or ver_row[0] != 2:
                raise DatabaseMigrationError("schema_meta does not report version 2")

            # Verify opened_links row count and content preservation
            post_opened_count = conn.execute("SELECT count(*) FROM opened_links;").fetchone()[0]
            if post_opened_count != len(pre_opened_rows):
                raise DatabaseMigrationError(
                    f"Row count mismatch in opened_links: pre={len(pre_opened_rows)}, post={post_opened_count}"
                )

            for original in pre_opened_rows:
                canon = original["canonical_url"]
                row = conn.execute(
                    "SELECT * FROM opened_links WHERE canonical_url = ?;", (canon,)
                ).fetchone()
                if not row:
                    raise DatabaseMigrationError(f"Preserved URL missing: {canon}")
                if row["open_count"] != original["open_count"]:
                    raise DatabaseMigrationError(f"open_count altered for: {canon}")
                if row["first_opened_at"] != original["first_opened_at"]:
                    raise DatabaseMigrationError(f"first_opened_at altered for: {canon}")
                if row["last_opened_at"] != original["last_opened_at"]:
                    raise DatabaseMigrationError(f"last_opened_at altered for: {canon}")
                if row["opening_status"] != original["opening_status"]:
                    raise DatabaseMigrationError(f"opening_status altered for: {canon}")

            # Verify sessions preserved
            post_session_count = conn.execute("SELECT count(*) FROM opening_sessions;").fetchone()[0]
            if post_session_count != len(pre_session_rows):
                raise DatabaseMigrationError(
                    f"Session count mismatch: pre={len(pre_session_rows)}, post={post_session_count}"
                )

            # Verify settings preserved
            post_setting_count = conn.execute("SELECT count(*) FROM app_settings;").fetchone()[0]
            if post_setting_count != len(pre_setting_rows):
                raise DatabaseMigrationError(
                    f"Settings count mismatch: pre={len(pre_setting_rows)}, post={post_setting_count}"
                )

            # Verify url_opening_events backfill
            legacy_events_count = conn.execute(
                "SELECT count(*) FROM url_opening_events WHERE event_type = 'legacy_summary';"
            ).fetchone()[0]
            if len(pre_opened_rows) > 0 and legacy_events_count == 0:
                raise DatabaseMigrationError("No legacy_summary events recorded during migration")

    # -------------------------------------------------------------------------
    # Status & Link Operations
    # -------------------------------------------------------------------------

    def get_opened_status(self, canonical_url: str) -> Optional[Dict[str, Any]]:
        """Look up the tracking status of a single canonical URL."""
        if not canonical_url:
            return None
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM opened_links WHERE canonical_url = ? LIMIT 1;",
                (canonical_url,),
            ).fetchone()
            if row:
                return dict(row)
        return None

    def get_all_opened_map(self) -> Dict[str, Dict[str, Any]]:
        """
        Load all tracking records into an in-memory dictionary keyed by canonical_url.

        Enables fast O(1) status classification for thousands of loaded links
        without issuing individual queries.
        """
        result: Dict[str, Dict[str, Any]] = {}
        with self.transaction() as conn:
            cursor = conn.execute(
                "SELECT canonical_url, original_url, source_file, first_opened_at, "
                "last_opened_at, opening_status, open_count, last_error, "
                "is_favorite, tags, notes FROM opened_links;"
            )
            for row in cursor.fetchall():
                result[row["canonical_url"]] = dict(row)
        return result

    def record_launch_success(
        self,
        canonical_url: str,
        original_url: str,
        source_file: str,
        session_id: Optional[int] = None,
        event_type: EventType = EventType.INITIAL_BATCH,
    ) -> None:
        """
        Record that a link was successfully submitted to the browser launcher.

        Updates opened_links master status and open count, and logs a granular event
        in url_opening_events.
        """
        now = _utc_now_iso()
        etype_str = event_type.value if isinstance(event_type, EventType) else str(event_type)

        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO opened_links (
                    canonical_url, original_url, source_file,
                    first_opened_at, last_opened_at, opening_status, open_count, last_error
                ) VALUES (?, ?, ?, ?, ?, 'launch_requested', 1, NULL)
                ON CONFLICT(canonical_url) DO UPDATE SET
                    first_opened_at = CASE WHEN (opened_links.first_opened_at IS NULL OR opened_links.first_opened_at = '') THEN excluded.last_opened_at ELSE opened_links.first_opened_at END,
                    last_opened_at = excluded.last_opened_at,
                    opening_status = 'launch_requested',
                    open_count = opened_links.open_count + 1,
                    last_error = NULL;
                """,
                (canonical_url, original_url, source_file, now, now),
            )
            conn.execute(
                """
                INSERT INTO url_opening_events (
                    session_id, canonical_url, original_url, opened_at,
                    event_type, status, error_message, metadata_json
                ) VALUES (?, ?, ?, ?, ?, 'launch_requested', NULL, NULL);
                """,
                (session_id, canonical_url, original_url, now, etype_str),
            )

    def record_launch_failure(
        self,
        canonical_url: str,
        original_url: str,
        source_file: str,
        error: str,
        session_id: Optional[int] = None,
        event_type: EventType = EventType.INITIAL_BATCH,
    ) -> None:
        """Record that attempting to launch the URL in a browser raised an error."""
        now = _utc_now_iso()
        etype_str = event_type.value if isinstance(event_type, EventType) else str(event_type)

        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO opened_links (
                    canonical_url, original_url, source_file,
                    first_opened_at, last_opened_at, opening_status, open_count, last_error
                ) VALUES (?, ?, ?, ?, ?, 'launch_failed', 0, ?)
                ON CONFLICT(canonical_url) DO UPDATE SET
                    first_opened_at = CASE WHEN (opened_links.first_opened_at IS NULL OR opened_links.first_opened_at = '') THEN excluded.last_opened_at ELSE opened_links.first_opened_at END,
                    last_opened_at = excluded.last_opened_at,
                    opening_status = 'launch_failed',
                    last_error = excluded.last_error;
                """,
                (canonical_url, original_url, source_file, now, now, error),
            )
            conn.execute(
                """
                INSERT INTO url_opening_events (
                    session_id, canonical_url, original_url, opened_at,
                    event_type, status, error_message, metadata_json
                ) VALUES (?, ?, ?, ?, ?, 'launch_failed', ?, NULL);
                """,
                (session_id, canonical_url, original_url, now, etype_str, error),
            )

    def record_skipped(
        self,
        canonical_url: str,
        original_url: str,
        source_file: str,
    ) -> None:
        """Mark a link as intentionally skipped by the user."""
        now = _utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO opened_links (
                    canonical_url, original_url, source_file,
                    first_opened_at, last_opened_at, opening_status, open_count, last_error
                ) VALUES (?, ?, ?, ?, ?, 'skipped', 0, NULL)
                ON CONFLICT(canonical_url) DO UPDATE SET
                    last_opened_at = excluded.last_opened_at,
                    opening_status = 'skipped';
                """,
                (canonical_url, original_url, source_file, now, now),
            )

    @staticmethod
    def _unskip_url_in_conn(conn: sqlite3.Connection, canonical_url: str) -> bool:
        """Revert one skipped URL to unopened or remove its row; return True if updated."""
        # Preserve row as 'unopened' when curation metadata exists; delete only plain skipped rows.
        cursor = conn.execute(
            """
            UPDATE opened_links
            SET opening_status = 'unopened'
            WHERE canonical_url = ? AND opening_status = 'skipped'
              AND (is_favorite = 1 OR (tags IS NOT NULL AND tags != '') OR (notes IS NOT NULL AND notes != ''));
            """,
            (canonical_url,),
        )
        if cursor.rowcount > 0:
            return True
        del_cursor = conn.execute(
            "DELETE FROM opened_links WHERE canonical_url = ? AND opening_status = 'skipped';",
            (canonical_url,),
        )
        return del_cursor.rowcount > 0

    def record_unskipped(self, canonical_url: str) -> None:
        """Remove skipped status so link returns to remaining status."""
        with self.transaction() as conn:
            self._unskip_url_in_conn(conn, canonical_url)

    def record_bulk_unskipped(self, canonical_urls: Iterable[str]) -> int:
        """Atomically remove skipped status for skipped URLs; return modified count."""
        unique_urls = list(dict.fromkeys(u for u in canonical_urls if u))
        if not unique_urls:
            return 0
        updated = 0
        with self.transaction() as conn:
            for canonical_url in unique_urls:
                if self._unskip_url_in_conn(conn, canonical_url):
                    updated += 1
        return updated

    def reset_history(self) -> int:
        """
        Clear all tracking records from opened_links.

        Leaves permanent archive and latest-run text files 100% untouched.
        Returns the number of deleted records.
        """
        with self.transaction() as conn:
            cursor = conn.execute("DELETE FROM opened_links;")
            return cursor.rowcount

    # -------------------------------------------------------------------------
    # Granular Events Querying
    # -------------------------------------------------------------------------

    def get_opening_events(
        self,
        canonical_url: Optional[str] = None,
        session_id: Optional[int] = None,
        event_type: Optional[EventType | str] = None,
        status: Optional[str] = None,
        search_query: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[UrlOpeningEvent]:
        """Fetch chronological URL launch events matching query criteria with pagination."""
        query = "SELECT * FROM url_opening_events"
        params: List[Any] = []
        conditions: List[str] = []

        if canonical_url:
            conditions.append("canonical_url = ?")
            params.append(canonical_url)
        if session_id is not None:
            conditions.append("session_id = ?")
            params.append(session_id)
        if event_type is not None:
            etype_str = event_type.value if isinstance(event_type, EventType) else str(event_type)
            conditions.append("event_type = ?")
            params.append(etype_str)
        if status is not None:
            conditions.append("status = ?")
            params.append(status)
        if search_query:
            conditions.append("(original_url LIKE ? OR canonical_url LIKE ?)")
            wildcard = f"%{search_query.strip()}%"
            params.extend([wildcard, wildcard])

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY id DESC LIMIT ? OFFSET ?;"
        params.extend([limit, offset])

        with self.transaction() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [
                UrlOpeningEvent(
                    id=r["id"],
                    session_id=r["session_id"],
                    canonical_url=r["canonical_url"],
                    original_url=r["original_url"],
                    opened_at=r["opened_at"],
                    event_type=EventType(r["event_type"]) if r["event_type"] in [e.value for e in EventType] else EventType.INITIAL_BATCH,
                    status=r["status"],
                    error_message=r["error_message"],
                    metadata_json=r["metadata_json"],
                )
                for r in rows
            ]

    def get_events_count(
        self,
        canonical_url: Optional[str] = None,
        session_id: Optional[int] = None,
        event_type: Optional[EventType | str] = None,
        status: Optional[str] = None,
        search_query: Optional[str] = None,
    ) -> int:
        """Return total count of recorded opening events matching criteria."""
        query = "SELECT count(*) FROM url_opening_events"
        params: List[Any] = []
        conditions: List[str] = []

        if canonical_url:
            conditions.append("canonical_url = ?")
            params.append(canonical_url)
        if session_id is not None:
            conditions.append("session_id = ?")
            params.append(session_id)
        if event_type is not None:
            etype_str = event_type.value if isinstance(event_type, EventType) else str(event_type)
            conditions.append("event_type = ?")
            params.append(etype_str)
        if status is not None:
            conditions.append("status = ?")
            params.append(status)
        if search_query:
            conditions.append("(original_url LIKE ? OR canonical_url LIKE ?)")
            wildcard = f"%{search_query.strip()}%"
            params.extend([wildcard, wildcard])

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        with self.transaction() as conn:
            return conn.execute(query, tuple(params)).fetchone()[0]

    # -------------------------------------------------------------------------
    # Favorites, Tags, and Notes Schema Support
    # -------------------------------------------------------------------------

    def set_favorite(
        self,
        canonical_url: str,
        is_favorite: bool,
        original_url: Optional[str] = None,
        source_file: Optional[str] = None,
    ) -> None:
        """Toggle favorite status for a canonical URL, inserting an unopened record if not present."""
        if not canonical_url:
            return
        fav_val = 1 if is_favorite else 0
        orig = original_url or canonical_url
        src = source_file or "manual_curation"
        with self.transaction() as conn:
            cursor = conn.execute(
                "UPDATE opened_links SET is_favorite = ? WHERE canonical_url = ?;",
                (fav_val, canonical_url),
            )
            if cursor.rowcount == 0:
                conn.execute(
                    """
                    INSERT INTO opened_links (
                        canonical_url, original_url, source_file,
                        first_opened_at, last_opened_at, opening_status, open_count,
                        is_favorite, tags, notes
                    ) VALUES (?, ?, ?, '', '', 'unopened', 0, ?, '', '');
                    """,
                    (canonical_url, orig, src, fav_val),
                )

    def bulk_set_favorites(
        self,
        canonical_urls: List[str],
        is_favorite: bool,
        url_map: Optional[Dict[str, str]] = None,
        source_file: Optional[str] = None,
    ) -> int:
        """Bulk update favorite status for a list of canonical URLs."""
        if not canonical_urls:
            return 0
        fav_val = 1 if is_favorite else 0
        src = source_file or "bulk_curation"
        count = 0
        with self.transaction() as conn:
            for canon in canonical_urls:
                if not canon:
                    continue
                cursor = conn.execute(
                    "UPDATE opened_links SET is_favorite = ? WHERE canonical_url = ?;",
                    (fav_val, canon),
                )
                if cursor.rowcount == 0:
                    orig = (url_map or {}).get(canon, canon)
                    conn.execute(
                        """
                        INSERT INTO opened_links (
                            canonical_url, original_url, source_file,
                            first_opened_at, last_opened_at, opening_status, open_count,
                            is_favorite, tags, notes
                        ) VALUES (?, ?, ?, '', '', 'unopened', 0, ?, '', '');
                        """,
                        (canon, orig, src, fav_val),
                    )
                count += 1
        return count

    def get_favorites_count(self) -> int:
        """Return the total count of favorite courses."""
        with self.transaction() as conn:
            row = conn.execute("SELECT COUNT(*) FROM opened_links WHERE is_favorite = 1;").fetchone()
            return row[0] if row else 0

    def update_tags(
        self,
        canonical_url: str,
        tags: str,
        original_url: Optional[str] = None,
        source_file: Optional[str] = None,
    ) -> None:
        """Update tags for a course with whitespace normalization and deduplication."""
        if not canonical_url:
            return
        norm_tags = format_tags(parse_tags(tags))
        orig = original_url or canonical_url
        src = source_file or "manual_curation"
        with self.transaction() as conn:
            cursor = conn.execute(
                "UPDATE opened_links SET tags = ? WHERE canonical_url = ?;",
                (norm_tags, canonical_url),
            )
            if cursor.rowcount == 0:
                conn.execute(
                    """
                    INSERT INTO opened_links (
                        canonical_url, original_url, source_file,
                        first_opened_at, last_opened_at, opening_status, open_count,
                        is_favorite, tags, notes
                    ) VALUES (?, ?, ?, '', '', 'unopened', 0, 0, ?, '');
                    """,
                    (canonical_url, orig, src, norm_tags),
                )

    def add_tags_to_courses(
        self,
        canonical_urls: List[str],
        tags_to_add: str,
        url_map: Optional[Dict[str, str]] = None,
        source_file: Optional[str] = None,
    ) -> int:
        """Append tags to multiple courses without overwriting existing tags."""
        if not canonical_urls or not tags_to_add.strip():
            return 0
        src = source_file or "bulk_curation"
        count = 0
        with self.transaction() as conn:
            for canon in canonical_urls:
                if not canon:
                    continue
                row = conn.execute(
                    "SELECT tags FROM opened_links WHERE canonical_url = ?;",
                    (canon,),
                ).fetchone()
                if row is not None:
                    current_tags = row["tags"] or ""
                    merged = merge_tags(current_tags, tags_to_add)
                    conn.execute(
                        "UPDATE opened_links SET tags = ? WHERE canonical_url = ?;",
                        (merged, canon),
                    )
                else:
                    norm = format_tags(parse_tags(tags_to_add))
                    orig = (url_map or {}).get(canon, canon)
                    conn.execute(
                        """
                        INSERT INTO opened_links (
                            canonical_url, original_url, source_file,
                            first_opened_at, last_opened_at, opening_status, open_count,
                            is_favorite, tags, notes
                        ) VALUES (?, ?, ?, '', '', 'unopened', 0, 0, ?, '');
                        """,
                        (canon, orig, src, norm),
                    )
                count += 1
        return count

    def remove_tags_from_courses(
        self,
        canonical_urls: List[str],
        tags_to_remove: List[str] | str,
    ) -> int:
        """Remove specified tags from courses."""
        if not canonical_urls:
            return 0
        count = 0
        with self.transaction() as conn:
            for canon in canonical_urls:
                row = conn.execute(
                    "SELECT tags FROM opened_links WHERE canonical_url = ?;",
                    (canon,),
                ).fetchone()
                if row is not None:
                    current_tags = row["tags"] or ""
                    updated = remove_tags_from_string(current_tags, tags_to_remove)
                    conn.execute(
                        "UPDATE opened_links SET tags = ? WHERE canonical_url = ?;",
                        (updated, canon),
                    )
                    count += 1
        return count

    def get_all_distinct_tags(self) -> List[Tuple[str, int]]:
        """Return all distinct tags across all courses along with occurrence counts, sorted by tag name."""
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT tags FROM opened_links WHERE tags IS NOT NULL AND tags != '';"
            ).fetchall()
            tag_counts: Dict[str, int] = {}
            for r in rows:
                for tag in parse_tags(r["tags"]):
                    tag_counts[tag] = tag_counts.get(tag, 0) + 1
            return sorted(tag_counts.items(), key=lambda x: x[0].lower())

    def update_notes(
        self,
        canonical_url: str,
        notes: str,
        original_url: Optional[str] = None,
        source_file: Optional[str] = None,
    ) -> None:
        """Update notes for a canonical URL."""
        if not canonical_url:
            return
        clean_notes = notes.strip()
        orig = original_url or canonical_url
        src = source_file or "manual_curation"
        with self.transaction() as conn:
            cursor = conn.execute(
                "UPDATE opened_links SET notes = ? WHERE canonical_url = ?;",
                (clean_notes, canonical_url),
            )
            if cursor.rowcount == 0:
                conn.execute(
                    """
                    INSERT INTO opened_links (
                        canonical_url, original_url, source_file,
                        first_opened_at, last_opened_at, opening_status, open_count,
                        is_favorite, tags, notes
                    ) VALUES (?, ?, ?, '', '', 'unopened', 0, 0, '', ?);
                    """,
                    (canonical_url, orig, src, clean_notes),
                )

    def get_course_curation(self, canonical_url: str) -> Optional[Dict[str, Any]]:
        """Fetch favorite status, tags, notes, and collections for a course."""
        if not canonical_url:
            return None
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT is_favorite, tags, notes FROM opened_links WHERE canonical_url = ?;",
                (canonical_url,),
            ).fetchone()
            coll_rows = conn.execute(
                """
                SELECT c.id, c.name FROM collections c
                INNER JOIN collection_items ci ON c.id = ci.collection_id
                WHERE ci.canonical_url = ?
                ORDER BY c.name ASC;
                """,
                (canonical_url,),
            ).fetchall()
            collections = [{"id": r["id"], "name": r["name"]} for r in coll_rows]
            if row:
                return {
                    "is_favorite": bool(row["is_favorite"]),
                    "tags": row["tags"] or "",
                    "notes": row["notes"] or "",
                    "collections": collections,
                }
            else:
                return {
                    "is_favorite": False,
                    "tags": "",
                    "notes": "",
                    "collections": collections,
                }

    # -------------------------------------------------------------------------
    # Collections & Smart Filter Schema Support
    # -------------------------------------------------------------------------

    def create_collection(
        self,
        name: str,
        description: Optional[str] = None,
        is_smart: bool = False,
        filter_query_json: Optional[str] = None,
    ) -> int:
        """Create a new collection and return its ID."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Collection name cannot be empty")
        now = _utc_now_iso()
        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO collections (name, description, created_at, updated_at, is_smart, filter_query_json)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    clean_name,
                    description.strip() if description else None,
                    now,
                    now,
                    1 if is_smart else 0,
                    filter_query_json,
                ),
            )
            return cursor.lastrowid or 0

    def rename_collection(
        self,
        collection_id: int,
        new_name: str,
        new_description: Optional[str] = None,
    ) -> bool:
        """Rename a collection and optionally update its description."""
        clean_name = new_name.strip()
        if not clean_name:
            return False
        now = _utc_now_iso()
        with self.transaction() as conn:
            if new_description is not None:
                cursor = conn.execute(
                    "UPDATE collections SET name = ?, description = ?, updated_at = ? WHERE id = ?;",
                    (clean_name, new_description.strip(), now, collection_id),
                )
            else:
                cursor = conn.execute(
                    "UPDATE collections SET name = ?, updated_at = ? WHERE id = ?;",
                    (clean_name, now, collection_id),
                )
            return cursor.rowcount > 0

    def delete_collection(self, collection_id: int) -> bool:
        """
        Delete a collection and its item associations.
        CRITICAL: Never deletes associated courses from opened_links or url_opening_events.
        """
        with self.transaction() as conn:
            conn.execute("DELETE FROM collection_items WHERE collection_id = ?;", (collection_id,))
            cursor = conn.execute("DELETE FROM collections WHERE id = ?;", (collection_id,))
            return cursor.rowcount > 0

    def add_to_collection(self, collection_id: int, canonical_url: str) -> None:
        """Add a course URL to a collection."""
        if not canonical_url:
            return
        now = _utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO collection_items (collection_id, canonical_url, added_at)
                VALUES (?, ?, ?);
                """,
                (collection_id, canonical_url, now),
            )

    def add_items_to_collection(self, collection_id: int, canonical_urls: List[str]) -> int:
        """Add multiple canonical URLs to a collection, ignoring duplicates."""
        if not canonical_urls:
            return 0
        now = _utc_now_iso()
        count = 0
        with self.transaction() as conn:
            for url in canonical_urls:
                if not url:
                    continue
                cursor = conn.execute(
                    """
                    INSERT OR IGNORE INTO collection_items (collection_id, canonical_url, added_at)
                    VALUES (?, ?, ?);
                    """,
                    (collection_id, url, now),
                )
                count += cursor.rowcount
        return count

    def remove_from_collection(self, collection_id: int, canonical_url: str) -> None:
        """Remove a course URL from a collection."""
        if not canonical_url:
            return
        with self.transaction() as conn:
            conn.execute(
                "DELETE FROM collection_items WHERE collection_id = ? AND canonical_url = ?;",
                (collection_id, canonical_url),
            )

    def remove_items_from_collection(self, collection_id: int, canonical_urls: List[str]) -> int:
        """Remove multiple canonical URLs from a collection."""
        if not canonical_urls:
            return 0
        count = 0
        with self.transaction() as conn:
            for url in canonical_urls:
                if not url:
                    continue
                cursor = conn.execute(
                    "DELETE FROM collection_items WHERE collection_id = ? AND canonical_url = ?;",
                    (collection_id, url),
                )
                count += cursor.rowcount
        return count

    def get_collection_items(self, collection_id: int) -> List[str]:
        """Fetch all canonical URLs assigned to a collection."""
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT canonical_url FROM collection_items WHERE collection_id = ? ORDER BY added_at ASC;",
                (collection_id,),
            ).fetchall()
            return [r["canonical_url"] for r in rows]

    def get_collection_by_id(self, collection_id: int) -> Optional[CourseCollection]:
        """Fetch a single collection by ID."""
        with self.transaction() as conn:
            row = conn.execute(
                """
                SELECT c.*, COUNT(ci.canonical_url) as item_count
                FROM collections c
                LEFT JOIN collection_items ci ON c.id = ci.collection_id
                WHERE c.id = ?
                GROUP BY c.id;
                """,
                (collection_id,),
            ).fetchone()
            if not row:
                return None
            return CourseCollection(
                id=row["id"],
                name=row["name"],
                description=row["description"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                is_smart=bool(row["is_smart"]),
                filter_query_json=row["filter_query_json"],
                item_count=row["item_count"],
            )

    def get_collection_by_name(self, name: str) -> Optional[CourseCollection]:
        """Fetch a single collection by name."""
        with self.transaction() as conn:
            row = conn.execute(
                """
                SELECT c.*, COUNT(ci.canonical_url) as item_count
                FROM collections c
                LEFT JOIN collection_items ci ON c.id = ci.collection_id
                WHERE c.name = ?
                GROUP BY c.id;
                """,
                (name.strip(),),
            ).fetchone()
            if not row:
                return None
            return CourseCollection(
                id=row["id"],
                name=row["name"],
                description=row["description"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                is_smart=bool(row["is_smart"]),
                filter_query_json=row["filter_query_json"],
                item_count=row["item_count"],
            )

    def get_collections(self) -> List[CourseCollection]:
        """List all collections with item counts."""
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT c.*, COUNT(ci.canonical_url) as item_count
                FROM collections c
                LEFT JOIN collection_items ci ON c.id = ci.collection_id
                GROUP BY c.id
                ORDER BY c.name ASC;
                """
            ).fetchall()
            return [
                CourseCollection(
                    id=r["id"],
                    name=r["name"],
                    description=r["description"],
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                    is_smart=bool(r["is_smart"]),
                    filter_query_json=r["filter_query_json"],
                    item_count=r["item_count"],
                )
                for r in rows
            ]

    def get_all_collection_memberships(self) -> Dict[str, List[int]]:
        """Return a mapping of canonical_url -> list of collection_ids for fast filtering."""
        memberships: Dict[str, List[int]] = {}
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT collection_id, canonical_url FROM collection_items ORDER BY collection_id ASC;"
            ).fetchall()
            for r in rows:
                memberships.setdefault(r["canonical_url"], []).append(r["collection_id"])
        return memberships

    # -------------------------------------------------------------------------
    # Session Management & Safe Crash Recovery
    # -------------------------------------------------------------------------

    def _row_to_batch_session(self, row: sqlite3.Row) -> BatchSession:
        """Convert a sqlite3.Row from opening_sessions to a BatchSession dataclass."""
        keys = row.keys()
        return BatchSession(
            session_id=row["id"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            total_requested=row["total_requested"],
            total_launched=row["total_launched"],
            total_failed=row["total_failed"],
            total_skipped=row["total_skipped"],
            batch_size=row["batch_size"],
            delay_seconds=row["delay_seconds"],
            status=row["status"],
            pid=row["pid"] if "pid" in keys else None,
            hostname=row["hostname"] if "hostname" in keys else None,
            heartbeat_at=row["heartbeat_at"] if "heartbeat_at" in keys else None,
            interrupted_reason=row["interrupted_reason"] if "interrupted_reason" in keys else None,
            session_type=row["session_type"] if "session_type" in keys else "initial_batch",
        )

    def create_session(
        self,
        total_requested: int,
        batch_size: int,
        delay_seconds: float,
        pid: Optional[int] = None,
        hostname: Optional[str] = None,
        session_type: Optional[str] = "initial_batch",
    ) -> int:
        """Create a new opening session record and return its ID."""
        now = _utc_now_iso()
        curr_pid = pid if pid is not None else os.getpid()
        curr_host = hostname if hostname is not None else platform.node()
        stype = session_type or "initial_batch"

        with self.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO opening_sessions (
                    started_at, total_requested, batch_size, delay_seconds, status,
                    pid, hostname, heartbeat_at, session_type
                ) VALUES (?, ?, ?, ?, 'in_progress', ?, ?, ?, ?);
                """,
                (now, total_requested, batch_size, delay_seconds, curr_pid, curr_host, now, stype),
            )
            return cursor.lastrowid or 0

    def heartbeat_session(self, session_id: int) -> None:
        """Update heartbeat timestamp for an active in-progress session."""
        now = _utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                "UPDATE opening_sessions SET heartbeat_at = ? WHERE id = ? AND status = 'in_progress';",
                (now, session_id),
            )

    def update_session(
        self,
        session_id: int,
        total_launched: int,
        total_failed: int,
        total_skipped: int = 0,
        status: str = "completed",
    ) -> None:
        """Update session metrics on completion or clean interruption."""
        now = _utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                UPDATE opening_sessions SET
                    completed_at = ?,
                    total_launched = ?,
                    total_failed = ?,
                    total_skipped = ?,
                    status = ?
                WHERE id = ?;
                """,
                (now, total_launched, total_failed, total_skipped, status, session_id),
            )

    def get_last_session(self) -> Optional[BatchSession]:
        """Fetch the most recent session summary."""
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM opening_sessions ORDER BY id DESC LIMIT 1;"
            ).fetchone()
            if row:
                return self._row_to_batch_session(row)
        return None

    def get_last_completed_or_stopped_session(self) -> Optional[BatchSession]:
        """
        Fetch the most recent session that has completed or stopped,
        strictly excluding any currently active or in-progress session.
        """
        with self.transaction() as conn:
            row = conn.execute(
                """
                SELECT * FROM opening_sessions
                WHERE status IN ('completed', 'stopped')
                ORDER BY id DESC LIMIT 1;
                """
            ).fetchone()
            if row:
                return self._row_to_batch_session(row)
        return None

    def get_session_by_id(self, session_id: int) -> Optional[BatchSession]:
        """Fetch session summary by explicit session ID."""
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM opening_sessions WHERE id = ? LIMIT 1;",
                (session_id,),
            ).fetchone()
            if row:
                return self._row_to_batch_session(row)
        return None

    def get_all_sessions(
        self,
        limit: int = 100,
        offset: int = 0,
        session_type: Optional[str] = None,
        status: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> List[BatchSession]:
        """Fetch all opening sessions ordered newest first with optional filtering and pagination."""
        query = "SELECT * FROM opening_sessions"
        conditions: List[str] = []
        params: List[Any] = []

        if session_type:
            conditions.append("session_type = ?")
            params.append(session_type)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if start_date:
            conditions.append("started_at >= ?")
            params.append(start_date)
        if end_date:
            conditions.append("started_at <= ?")
            params.append(end_date)

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY id DESC LIMIT ? OFFSET ?;"
        params.extend([limit, offset])

        with self.transaction() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [self._row_to_batch_session(r) for r in rows]

    def get_sessions_count(
        self,
        session_type: Optional[str] = None,
        status: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> int:
        """Return total count of opening sessions matching optional filters."""
        query = "SELECT count(*) FROM opening_sessions"
        conditions: List[str] = []
        params: List[Any] = []

        if session_type:
            conditions.append("session_type = ?")
            params.append(session_type)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if start_date:
            conditions.append("started_at >= ?")
            params.append(start_date)
        if end_date:
            conditions.append("started_at <= ?")
            params.append(end_date)

        if conditions:
            query += " WHERE " + " AND ".join(conditions)

        with self.transaction() as conn:
            row = conn.execute(query, tuple(params)).fetchone()
            return row[0] if row else 0

    def get_session_urls(self, session_id: int) -> List[Dict[str, Any]]:
        """Retrieve all URLs launched in session_id preserving chronological launch sequence."""
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT e.canonical_url, e.original_url,
                       COALESCE(o.source_file, 'Session History') AS source_file,
                       e.opened_at, e.status AS launch_status, e.error_message,
                       COALESCE(o.open_count, 1) AS open_count,
                       COALESCE(o.is_favorite, 0) AS is_favorite,
                       COALESCE(o.tags, '') AS tags
                FROM url_opening_events e
                LEFT JOIN opened_links o ON e.canonical_url = o.canonical_url
                WHERE e.session_id = ?
                ORDER BY e.id ASC;
                """,
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_failed_urls(self, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
        """Retrieve courses whose most recent launch attempt failed."""
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT canonical_url, original_url, source_file, first_opened_at, last_opened_at,
                       opening_status, open_count, last_error, is_favorite, tags, notes
                FROM opened_links
                WHERE opening_status = 'launch_failed'
                ORDER BY last_opened_at DESC
                LIMIT ? OFFSET ?;
                """,
                (limit, offset),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_failed_urls_count(self) -> int:
        """Return total count of failed courses."""
        with self.transaction() as conn:
            return conn.execute(
                "SELECT count(*) FROM opened_links WHERE opening_status = 'launch_failed';"
            ).fetchone()[0]

    def get_recently_opened_urls(self, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
        """Retrieve successfully launched courses ordered newest first."""
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT canonical_url, original_url, source_file, first_opened_at, last_opened_at,
                       opening_status, open_count, last_error, is_favorite, tags, notes
                FROM opened_links
                WHERE opening_status = 'launch_requested'
                ORDER BY last_opened_at DESC
                LIMIT ? OFFSET ?;
                """,
                (limit, offset),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_urls_by_date_range(
        self,
        start_date: str,
        end_date: str,
        status: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """
        Retrieve distinct course URLs launched within the date range [start_date, end_date].
        Sorted newest first with pagination.
        """
        params: List[Any] = [start_date, end_date]
        status_filter = ""
        if status:
            status_filter = "AND e.status = ?"
            params.append(status)

        params.extend([limit, offset])

        with self.transaction() as conn:
            rows = conn.execute(
                f"""
                SELECT e.canonical_url, e.original_url,
                       COALESCE(o.source_file, 'Date Range') AS source_file,
                       MAX(e.opened_at) AS last_opened_at,
                       MIN(e.opened_at) AS first_opened_at,
                       COALESCE(o.opening_status, e.status) AS opening_status,
                       COALESCE(o.open_count, 1) AS open_count,
                       COALESCE(o.is_favorite, 0) AS is_favorite,
                       COALESCE(o.tags, '') AS tags
                FROM url_opening_events e
                LEFT JOIN opened_links o ON e.canonical_url = o.canonical_url
                WHERE e.opened_at >= ? AND e.opened_at <= ? {status_filter}
                GROUP BY e.canonical_url
                ORDER BY last_opened_at DESC
                LIMIT ? OFFSET ?;
                """,
                tuple(params),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_urls_by_date_range_count(
        self,
        start_date: str,
        end_date: str,
        status: Optional[str] = None,
    ) -> int:
        """Count distinct course URLs launched within date range."""
        params: List[Any] = [start_date, end_date]
        status_filter = ""
        if status:
            status_filter = "AND status = ?"
            params.append(status)

        with self.transaction() as conn:
            return conn.execute(
                f"""
                SELECT count(DISTINCT canonical_url)
                FROM url_opening_events
                WHERE opened_at >= ? AND opened_at <= ? {status_filter};
                """,
                tuple(params),
            ).fetchone()[0]

    def recover_abandoned_sessions(self) -> int:
        """
        Safely identify and transition abandoned 'in_progress' sessions to 'interrupted'.

        Rules:
        - Only marks as 'interrupted' if the owning process is confirmed not alive.
        - Preserves all recorded counts (total_requested, total_launched, total_failed, total_skipped).
        - Sets completed_at to the last heartbeat_at (or started_at if no heartbeat).
        - Sets interrupted_reason = 'process_terminated_unexpectedly'.
        - Never marks a genuinely active session as interrupted.
        - Returns the count of recovered sessions.
        """
        recovered_count = 0
        now = _utc_now_iso()
        curr_pid = os.getpid()

        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM opening_sessions WHERE status = 'in_progress' ORDER BY id ASC;"
            ).fetchall()

            for r in rows:
                s_id = r["id"]
                s_pid = r["pid"] if "pid" in r.keys() else None
                is_abandoned = False

                if s_pid is not None:
                    if s_pid == curr_pid:
                        # Owned by the currently running process, active
                        continue
                    if not is_pid_alive(s_pid):
                        is_abandoned = True
                else:
                    # Legacy session without PID ownership record
                    is_abandoned = True

                if is_abandoned:
                    completed_time = (
                        (r["heartbeat_at"] if "heartbeat_at" in r.keys() else None)
                        or r["started_at"]
                        or now
                    )
                    conn.execute(
                        """
                        UPDATE opening_sessions SET
                            status = 'interrupted',
                            completed_at = ?,
                            interrupted_reason = 'process_terminated_unexpectedly'
                        WHERE id = ?;
                        """,
                        (completed_time, s_id),
                    )
                    recovered_count += 1

        return recovered_count

    # -------------------------------------------------------------------------
    # Application Settings (Key-Value)
    # -------------------------------------------------------------------------

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """Retrieve a saved setting value."""
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = ? LIMIT 1;",
                (key,),
            ).fetchone()
            if row:
                return str(row["value"])
        return default

    def set_setting(self, key: str, value: str) -> None:
        """Store or update a setting value."""
        now = _utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at;
                """,
                (key, str(value), now),
            )
