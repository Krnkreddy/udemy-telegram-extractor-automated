"""
telegram_auth_service.py — Telegram session and authentication service foundation
===================================================================================

**What this module does (Phase 7.3 Component 2.2.3-B):**
    1. ``inspect_session()`` reads a Telethon ``.session`` database without
       creating, upgrading, or modifying anything, and without ever selecting an
       authorization key.
    2. ``SessionOperationLock`` takes the scraper's own ``.extractor.lock`` for the
       length of one operation.
    3. ``TelegramAuthService.authenticated_client()`` owns exactly one client for
       one operation and always disconnects it.
    4. ``probe_client_health()`` / ``TelegramAuthService.check_health()`` ask
       Telegram directly whether the session is authorized.
    5. ``TelegramAuthService.logout()`` logs out on the server first and removes
       local files only after that logout and the disconnect both succeeded.

**What it does not do:**
    It never signs in, never prompts, and never sends messages, joins channels, or
    changes account settings. The Component 2.1 path (``cli.py`` ->
    ``telegram_client.connect()`` -> ``scanner.py``) is unchanged and does not
    depend on this module.

**Lock lifecycle:**
    API credentials are resolved first (the credential store may take its own
    lock), then ``.extractor.lock`` is acquired, then the session is inspected and
    the client is created. The client is disconnected before the lock is released.
    The two locks are therefore never nested. A caller that already holds
    ``.extractor.lock`` (such as ``cli.main()``) must use
    ``check_health(client=...)`` with its own client; asking this service for a
    second client reports ``LOCK_BUSY`` instead of deadlocking.

**Secrets:**
    Results, exceptions, and log records carry fixed text, status names, exception
    class names, and counts only. Original exceptions are not chained, because
    their text can contain database values or request details.

Telethon is imported lazily, so importing this module needs neither Telethon nor Qt.
"""

from __future__ import annotations

import asyncio
import enum
import errno
import inspect
import logging
import os
import sqlite3
import stat
import sys
import time
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, Iterator, List, Optional, Set, Tuple, Union
from urllib.parse import quote

from udemy_common.env_config import (
    resolve_telegram_credentials,
    validate_telegram_credentials,
)
from udemy_common.paths import RuntimePaths, resolve_runtime_paths

log = logging.getLogger(__name__)

PathLike = Union[str, Path]

SESSION_EXTENSION: str = ".session"
SESSION_SIDECAR_SUFFIXES: Tuple[str, ...] = ("-journal", "-wal", "-shm")
MIN_SESSION_SCHEMA_VERSION: int = 1
MAX_SESSION_SCHEMA_VERSION: int = 8
# A Telegram authorization key is always 2048 bits.
AUTH_KEY_LENGTH_BYTES: int = 256


# ═══════════════════════════════════════════════════════════════════════════
# B1 — READ-ONLY SESSION INSPECTION
# ═══════════════════════════════════════════════════════════════════════════

class SessionState(str, enum.Enum):
    """Local condition of a session database. Says nothing about the server."""

    MISSING = "missing"
    INACCESSIBLE = "inaccessible"
    CORRUPT = "corrupt"
    INCOMPATIBLE = "incompatible"
    UNINITIALIZED = "uninitialized"
    LOCAL_VALID = "local_valid"


@dataclass(frozen=True)
class SessionInspection:
    """
    Secret-free result of :func:`inspect_session`.

    ``reason`` is a fixed identifier, never text taken from the database.
    ``upgrade_supported`` is False when Telethon would have to upgrade the schema
    but its own upgrade step cannot succeed on this file.
    """

    state: SessionState
    reason: str
    schema_version: Optional[int] = None
    needs_schema_upgrade: bool = False
    upgrade_supported: bool = True
    auth_key_present: bool = False
    sidecars_present: Tuple[str, ...] = ()

    @property
    def usable(self) -> bool:
        """True when a client can open this session and has a key to present."""
        return self.state is SessionState.LOCAL_VALID and self.upgrade_supported

    def to_dict(self) -> Dict[str, Any]:
        return {
            "state": self.state.value,
            "reason": self.reason,
            "schema_version": self.schema_version,
            "needs_schema_upgrade": self.needs_schema_upgrade,
            "upgrade_supported": self.upgrade_supported,
            "auth_key_present": self.auth_key_present,
            "sidecars_present": list(self.sidecars_present),
        }


_SESSION_COLUMNS = ("dc_id", "server_address", "port", "auth_key")
_ENTITY_COLUMNS = ("id", "hash", "username", "phone", "name")
_SENT_FILE_COLUMNS = ("md5_digest", "file_size", "type", "id", "hash")
_UPDATE_STATE_COLUMNS = ("id", "pts", "qts", "date", "seq")


def _expected_tables(version: int) -> Dict[str, Optional[Tuple[str, ...]]]:
    """
    Tables and exact column order Telethon expects at ``version``.

    Order matters: Telethon reads and writes these rows by position. ``None`` means
    the table must exist but its columns are irrelevant (the version 2 layout of
    ``sent_files`` is dropped by the upgrade).
    """
    sessions = _SESSION_COLUMNS
    if version >= 5:
        sessions += ("takeout_id",)
    if version >= 8:
        sessions += ("tmp_auth_key",)

    tables: Dict[str, Optional[Tuple[str, ...]]] = {
        "sessions": sessions,
        "entities": _ENTITY_COLUMNS + (("date",) if version >= 7 else ()),
    }
    if version >= 2:
        tables["sent_files"] = _SENT_FILE_COLUMNS if version >= 3 else None
    if version >= 4:
        tables["update_state"] = _UPDATE_STATE_COLUMNS
    return tables


def session_file_path(session_stem: PathLike) -> Path:
    """Apply Telethon's own file name rule (append ``.session`` unless present)."""
    text = os.fspath(session_stem)
    return Path(text if text.endswith(SESSION_EXTENSION) else text + SESSION_EXTENSION)


def _sidecar_path(session_path: Path, suffix: str) -> Path:
    return session_path.with_name(session_path.name + suffix)


def _read_only_uri(path: Path) -> str:
    # Quoting keeps '?', '#' and '%' in folder names from ending the path early and
    # dropping mode=ro. Windows drives need the leading slash; UNC paths need an
    # empty authority.
    posix = path.as_posix()
    if not posix.startswith("/"):
        posix = "/" + posix
    return "file://" + quote(posix, safe="/:") + "?mode=ro"


def _read_header(path: Path) -> bytes:
    with open(path, "rb", buffering=0) as handle:
        return handle.read(20)


def _classify_sqlite_error(exc: sqlite3.Error) -> Tuple[SessionState, str]:
    # Primary result code; Python 3.10 does not expose it.
    code = (getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF
    if code in (11, 26) or (not code and not isinstance(exc, sqlite3.OperationalError)):
        return SessionState.CORRUPT, "database_damaged"  # CORRUPT, NOTADB
    if code in (5, 6):
        return SessionState.INACCESSIBLE, "database_busy"  # BUSY, LOCKED
    if code == 8:
        # READONLY: an interrupted write needs a rollback, which would modify files.
        return SessionState.INACCESSIBLE, "recovery_required"
    if code == 1:
        return SessionState.CORRUPT, "schema_unreadable"  # ERROR
    return SessionState.INACCESSIBLE, "database_unavailable"


def inspect_session(session_stem: PathLike, *, busy_timeout_seconds: float = 0.5) -> SessionInspection:
    """
    Describe a Telethon session database without changing it.

    Never raises for a bad file: every condition maps to a :class:`SessionState`.
    A database in WAL mode is reported as ``INACCESSIBLE`` and not opened, because
    SQLite creates ``-wal`` and ``-shm`` files even for a ``mode=ro`` connection.
    Telethon itself never uses WAL mode.

    On POSIX, do not call this while the same process has the session open: closing
    any descriptor of a file drops the process's SQLite locks on it. Windows is not
    affected.
    """
    path = session_file_path(session_stem)
    try:
        path = path.resolve()
        info = path.stat()
        sidecars = tuple(
            suffix for suffix in SESSION_SIDECAR_SUFFIXES if _sidecar_path(path, suffix).exists()
        )
    except (FileNotFoundError, NotADirectoryError):
        return SessionInspection(SessionState.MISSING, "file_not_found")
    except (OSError, RuntimeError, ValueError):
        return SessionInspection(SessionState.INACCESSIBLE, "file_unavailable")

    def result(state: SessionState, reason: str, **details: Any) -> SessionInspection:
        return SessionInspection(state, reason, sidecars_present=sidecars, **details)

    if not stat.S_ISREG(info.st_mode):
        return result(SessionState.CORRUPT, "not_a_regular_file")
    if info.st_size == 0:
        return result(SessionState.CORRUPT, "empty_file")

    try:
        header = _read_header(path)
    except OSError:
        return result(SessionState.INACCESSIBLE, "file_unavailable")
    if len(header) < 20 or not header.startswith(b"SQLite format 3\x00"):
        return result(SessionState.CORRUPT, "not_a_sqlite_database")
    if 2 in header[18:20] or "-wal" in sidecars:
        return result(SessionState.INACCESSIBLE, "wal_mode_not_supported")

    connection = None
    try:
        connection = sqlite3.connect(_read_only_uri(path), uri=True, timeout=busy_timeout_seconds)
        connection.execute("PRAGMA query_only = ON")
        return result(**_inspect_schema(connection))
    except sqlite3.Error as exc:
        state, reason = _classify_sqlite_error(exc)
        return result(state, reason)
    finally:
        if connection is not None:
            connection.close()


def _inspect_schema(connection: sqlite3.Connection) -> Dict[str, Any]:
    """Return SessionInspection fields for an open, read-only connection."""

    def bad(state: SessionState, reason: str, **details: Any) -> Dict[str, Any]:
        return {"state": state, "reason": reason, **details}

    if connection.execute("PRAGMA query_only").fetchone() != (1,):
        return bad(SessionState.INACCESSIBLE, "query_only_unavailable")
    if connection.execute("PRAGMA quick_check(1)").fetchall() != [("ok",)]:
        return bad(SessionState.CORRUPT, "integrity_check_failed")

    def columns(table: str) -> Tuple[str, ...]:
        is_table = connection.execute(
            "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()[0]
        if not is_table:
            return ()
        return tuple(row[1] for row in connection.execute(f"PRAGMA table_info({table})"))

    if columns("version") != ("version",):
        return bad(SessionState.CORRUPT, "version_table_invalid")
    # CASE keeps a value of an unexpected type inside SQLite.
    versions = connection.execute(
        "SELECT CASE WHEN typeof(version) = 'integer' THEN version END FROM version LIMIT 2"
    ).fetchall()
    if len(versions) != 1 or versions[0][0] is None:
        return bad(SessionState.CORRUPT, "version_value_invalid")
    version = versions[0][0]
    if not MIN_SESSION_SCHEMA_VERSION <= version <= MAX_SESSION_SCHEMA_VERSION:
        return bad(SessionState.INCOMPATIBLE, "schema_version_unsupported", schema_version=version)

    for table, expected in _expected_tables(version).items():
        actual = columns(table)
        if not actual or (expected is not None and actual != expected):
            return bad(SessionState.CORRUPT, "schema_incomplete", schema_version=version)

    details: Dict[str, Any] = {
        "schema_version": version,
        "needs_schema_upgrade": version < MAX_SESSION_SCHEMA_VERSION,
        # Telethon 1.45.0 drops sent_files while upgrading from version 1 as well,
        # although version 1 has no such table, so that upgrade fails.
        "upgrade_supported": version != 1 or bool(columns("sent_files")),
    }

    # Only the key's length leaves SQLite, never the key.
    rows = connection.execute(
        "SELECT typeof(dc_id) = 'integer' AND dc_id > 0"
        " AND typeof(server_address) = 'text' AND length(server_address) > 0"
        " AND typeof(port) = 'integer' AND port BETWEEN 1 AND 65535,"
        " typeof(auth_key) IN ('blob', 'null'), COALESCE(length(auth_key), 0)"
        " FROM sessions LIMIT 2"
    ).fetchall()
    if not rows:
        return bad(SessionState.UNINITIALIZED, "no_session_row", **details)
    if len(rows) > 1:
        return bad(SessionState.CORRUPT, "multiple_session_rows", **details)
    has_server, key_type_ok, key_length = rows[0]
    if key_type_ok and key_length == 0:
        return bad(SessionState.UNINITIALIZED, "no_authorization_key", **details)
    if not key_type_ok or key_length != AUTH_KEY_LENGTH_BYTES:
        return bad(SessionState.CORRUPT, "authorization_key_malformed", **details)
    if not has_server:
        return bad(SessionState.CORRUPT, "server_details_malformed", auth_key_present=True, **details)
    return {
        "state": SessionState.LOCAL_VALID,
        "reason": "authorization_key_present",
        "auth_key_present": True,
        **details,
    }


# ═══════════════════════════════════════════════════════════════════════════
# B2 — PER-OPERATION SESSION LOCK
# ═══════════════════════════════════════════════════════════════════════════

class SessionLockError(RuntimeError):
    """The lock file could not be opened or written."""


class SessionLockTimeoutError(SessionLockError):
    """Another operation or a running scraper kept the lock until the timeout."""


class SessionOperationLock:
    """
    Exclusive lock on the scraper's ``.extractor.lock`` for one operation.

    Uses the protocol of ``udemy_scraper.file_lock`` (open without truncation,
    lock byte 0, write the PID only once locked, remove the file on release), so
    it excludes ``cli.py``, is visible to ``check_external_scraper_lock()``, and
    is excluded by both. The handle belongs to the instance;
    ``file_lock._lock_handle`` is never touched.

    One instance is held by one operation at a time and is not reentrant.
    """

    _POLL_SECONDS = 0.05

    def __init__(self, lock_file: PathLike) -> None:
        self._path = Path(lock_file)
        self._handle: Any = None

    @property
    def held(self) -> bool:
        return self._handle is not None

    @property
    def path(self) -> Path:
        return self._path

    def try_acquire(self) -> bool:
        """Make one attempt. False means contention; other failures raise."""
        if self._handle is not None:
            raise SessionLockError("This session lock instance is already held.")
        failed = False
        handle = None
        try:
            handle = self._open()
            if handle is None:
                return False
            if not self._lock_byte(handle) or not self._is_current_file(handle):
                handle.close()
                return False
            handle.seek(0)
            handle.truncate(0)
            handle.write(str(os.getpid()).encode("ascii"))
        except OSError:
            failed = True
        except BaseException:
            if handle is not None:
                handle.close()
            raise
        if failed:
            if handle is not None:
                try:
                    handle.close()  # also drops the OS lock
                except OSError:
                    pass
            raise SessionLockError("The session lock file is not accessible.")
        self._handle = handle
        return True

    def acquire(self, timeout_seconds: float = 0.0) -> None:
        """Acquire, polling until ``timeout_seconds``. Blocks the calling thread."""
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while not self.try_acquire():
            time.sleep(self._next_delay(deadline))

    async def acquire_async(self, timeout_seconds: float = 0.0) -> None:
        """Like :meth:`acquire`, without blocking the event loop while waiting."""
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while not self.try_acquire():
            await asyncio.sleep(self._next_delay(deadline))

    def release(self) -> None:
        """Release if held. Safe to call repeatedly; never touches a foreign lock."""
        handle, self._handle = self._handle, None
        if handle is None:
            return
        if sys.platform == "win32":
            # Windows refuses to delete an open file, so close first. If another
            # process opened it in between, that process keeps it.
            self._unlock_byte(handle)
            self._close_quietly(handle)
            self._unlink_quietly()
        else:
            # Remove while still locked, and only if the path is still our file.
            if self._is_current_file(handle):
                self._unlink_quietly()
            self._unlock_byte(handle)
            self._close_quietly(handle)

    def __enter__(self) -> "SessionOperationLock":
        self.acquire()
        return self

    def __exit__(self, *_exc_info: Any) -> None:
        self.release()

    def _next_delay(self, deadline: float) -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SessionLockTimeoutError("The Telegram session is in use by another operation.")
        return min(self._POLL_SECONDS, remaining)

    def _open(self) -> Any:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOINHERIT", 0)
        try:
            fd = os.open(str(self._path), flags, 0o666)
        except PermissionError:
            if sys.platform == "win32":
                return None  # another process is deleting the file right now
            raise
        try:
            return os.fdopen(fd, "r+b", buffering=0)
        except BaseException:
            os.close(fd)
            raise

    @staticmethod
    def _lock_byte(handle: Any) -> bool:
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK):
                return False
            raise
        return True

    @staticmethod
    def _unlock_byte(handle: Any) -> None:
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass

    def _is_current_file(self, handle: Any) -> bool:
        """False if the previous holder unlinked the file we just locked (POSIX)."""
        if sys.platform == "win32":
            return True
        try:
            return os.path.samestat(os.fstat(handle.fileno()), os.stat(self._path))
        except OSError:
            return False

    @staticmethod
    def _close_quietly(handle: Any) -> None:
        try:
            handle.close()
        except OSError:
            pass

    def _unlink_quietly(self) -> None:
        try:
            self._path.unlink()
        except OSError:
            pass


# ═══════════════════════════════════════════════════════════════════════════
# STRUCTURED OUTCOMES
# ═══════════════════════════════════════════════════════════════════════════

class AuthStatus(str, enum.Enum):
    """Outcome of one authentication-service operation."""

    AUTHORIZED = "authorized"
    UNAUTHORIZED = "unauthorized"
    REVOKED_OR_EXPIRED = "revoked_or_expired"
    INVALID_CREDENTIALS = "invalid_credentials"
    CREDENTIALS_UNAVAILABLE = "credentials_unavailable"
    SESSION_MISSING = "session_missing"
    SESSION_NOT_SIGNED_IN = "session_not_signed_in"
    SESSION_UNUSABLE = "session_unusable"
    LOCK_BUSY = "lock_busy"
    LOCK_UNAVAILABLE = "lock_unavailable"
    CONNECTION_FAILED = "connection_failed"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    RPC_ERROR = "rpc_error"
    INTERNAL_ERROR = "internal_error"


_STATUS_MESSAGES: Dict[AuthStatus, str] = {
    AuthStatus.AUTHORIZED: "The Telegram session is authorized.",
    AuthStatus.UNAUTHORIZED: "The Telegram session is not authorized. Sign in again.",
    AuthStatus.REVOKED_OR_EXPIRED: "Telegram has revoked or expired this session. Sign in again.",
    AuthStatus.INVALID_CREDENTIALS: "Telegram rejected the configured API credentials.",
    AuthStatus.CREDENTIALS_UNAVAILABLE: "Telegram API credentials are missing or invalid.",
    AuthStatus.SESSION_MISSING: "There is no local Telegram session.",
    AuthStatus.SESSION_NOT_SIGNED_IN: "The local Telegram session has no authorization key.",
    AuthStatus.SESSION_UNUSABLE: "The local Telegram session file cannot be used.",
    AuthStatus.LOCK_BUSY: "The Telegram session is in use by a scraper run or another operation.",
    AuthStatus.LOCK_UNAVAILABLE: "The session lock file is not accessible.",
    AuthStatus.CONNECTION_FAILED: "Could not connect to Telegram.",
    AuthStatus.TIMEOUT: "Telegram did not answer in time.",
    AuthStatus.RATE_LIMITED: "Telegram asked to wait before the next request.",
    AuthStatus.RPC_ERROR: "Telegram returned an error for the request.",
    AuthStatus.INTERNAL_ERROR: "The Telegram operation failed unexpectedly.",
}


@dataclass(frozen=True)
class HealthReport:
    """
    Secret-free connection and authorization state.

    ``connected`` and ``authorized`` are None when the operation did not get far
    enough to know. ``client_disconnected`` is None when the service did not own a
    client (including a client the caller passed in).
    """

    status: AuthStatus
    connected: Optional[bool] = None
    authorized: Optional[bool] = None
    error_type: Optional[str] = None
    retry_after_seconds: Optional[int] = None
    session: Optional[SessionInspection] = None
    client_disconnected: Optional[bool] = None

    @property
    def ok(self) -> bool:
        return self.status is AuthStatus.AUTHORIZED

    @property
    def message(self) -> str:
        return _STATUS_MESSAGES[self.status]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "message": self.message,
            "connected": self.connected,
            "authorized": self.authorized,
            "error_type": self.error_type,
            "retry_after_seconds": self.retry_after_seconds,
            "session": self.session.to_dict() if self.session else None,
            "client_disconnected": self.client_disconnected,
        }


class TelegramAuthServiceError(RuntimeError):
    """No authenticated client could be provided. ``report`` says why."""

    def __init__(self, report: HealthReport) -> None:
        super().__init__(report.message)
        self.report = report


class LogoutStatus(str, enum.Enum):
    LOGGED_OUT = "logged_out"
    LOGGED_OUT_DISCONNECT_FAILED = "logged_out_disconnect_failed"
    LOGGED_OUT_CLEANUP_INCOMPLETE = "logged_out_cleanup_incomplete"
    NOT_CONFIRMED = "not_confirmed"
    NO_LOCAL_SESSION = "no_local_session"
    FAILED = "failed"


@dataclass(frozen=True)
class LogoutResult:
    """
    Secret-free logout outcome.

    ``server_logged_out`` is True only when Telegram confirmed the logout, False
    when it certainly did not happen through this call, and None when the request
    may have been processed but no answer arrived. ``failure`` explains anything
    that stopped the server-side logout. ``local_files_removed`` is True only when
    the session file and its sidecars are gone.

    ``confirmed_by_earlier_call`` is True when this call sent nothing to Telegram
    and only continued the local cleanup after a logout confirmed before.
    """

    status: LogoutStatus
    server_logged_out: Optional[bool] = False
    client_disconnected: Optional[bool] = None
    local_files_removed: bool = False
    remaining_files: Tuple[str, ...] = ()
    failure: Optional[HealthReport] = None
    confirmed_by_earlier_call: bool = False

    @property
    def ok(self) -> bool:
        return self.status in (LogoutStatus.LOGGED_OUT, LogoutStatus.NO_LOCAL_SESSION)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "server_logged_out": self.server_logged_out,
            "client_disconnected": self.client_disconnected,
            "local_files_removed": self.local_files_removed,
            "remaining_files": list(self.remaining_files),
            "failure": self.failure.to_dict() if self.failure else None,
            "confirmed_by_earlier_call": self.confirmed_by_earlier_call,
        }


def _classify_client_error(exc: Exception) -> HealthReport:
    """Map a Telethon, network, or SQLite exception to a secret-free report."""
    from telethon import errors

    status, connected, authorized = AuthStatus.INTERNAL_ERROR, None, None
    retry_after = None

    # TimeoutError before OSError: it is a subclass of it.
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        status = AuthStatus.TIMEOUT
    elif isinstance(exc, (ConnectionError, OSError)):
        status, connected = AuthStatus.CONNECTION_FAILED, False
    elif isinstance(exc, sqlite3.Error):
        status = AuthStatus.SESSION_UNUSABLE
    elif isinstance(exc, (errors.ApiIdInvalidError, errors.ApiIdPublishedFloodError)):
        status, connected = AuthStatus.INVALID_CREDENTIALS, True
    elif isinstance(exc, errors.FloodError):
        status, connected = AuthStatus.RATE_LIMITED, True
        seconds = getattr(exc, "seconds", None)
        retry_after = seconds if isinstance(seconds, int) else None
    elif isinstance(exc, errors.AuthKeyUnregisteredError):
        # Telegram's answer for a key that is not signed in, for whatever reason.
        status, connected, authorized = AuthStatus.UNAUTHORIZED, True, False
    elif isinstance(
        exc,
        (
            errors.AuthKeyNotFound,
            errors.AuthKeyError,
            errors.AuthKeyInvalidError,
            errors.SessionExpiredError,
            errors.SessionRevokedError,
            errors.UserDeactivatedError,
            errors.UserDeactivatedBanError,
        ),
    ):
        status, connected, authorized = AuthStatus.REVOKED_OR_EXPIRED, True, False
    elif isinstance(exc, errors.UnauthorizedError):
        status, connected, authorized = AuthStatus.UNAUTHORIZED, True, False
    elif isinstance(exc, (errors.RPCError, ValueError)):
        # Telethon raises ValueError once its internal retries are used up.
        status, connected = AuthStatus.RPC_ERROR, True
    return HealthReport(
        status,
        connected=connected,
        authorized=authorized,
        error_type=type(exc).__name__,
        retry_after_seconds=retry_after,
    )


# ═══════════════════════════════════════════════════════════════════════════
# B4 — DIRECT-RPC HEALTH CHECK
# ═══════════════════════════════════════════════════════════════════════════


class _SuspendedFloodSleep(int):
    """
    A 0 that can be told apart, by identity, from a 0 set by the caller.

    It counts as true because Telethon's setter stores ``value or 0``, which would
    replace it with a plain 0 otherwise.
    """

    def __bool__(self) -> bool:
        return True


@dataclass
class _FloodSleepSuspension:
    """
    Running probes of one client.

    The caller's setting is the client's current value, unless that value is
    ``marker``. Then it is ``caller_value``.
    """

    caller_value: Any
    marker: Any = field(default_factory=_SuspendedFloodSleep)
    probes: int = 0


# Clients being probed, by id. The running probes keep the client alive.
_FLOOD_SLEEP_SUSPENDED: Dict[int, _FloodSleepSuspension] = {}


@contextmanager
def _flood_waits_raised(client: Any) -> Iterator[None]:
    """
    Make Telethon raise rate limits instead of sleeping through up to a minute.

    Telethon 1.45.0 accepts ``flood_sleep_threshold`` per request but ignores it,
    so the client's own setting is changed and put back. Overlapping probes of one
    client restore it once, after the last of them. A value the caller sets
    meanwhile is kept, including 0.

    Entering and leaving must stay free of ``await``: that is what keeps tasks of
    one event loop apart. Other threads are not covered.
    """
    if not hasattr(client, "flood_sleep_threshold"):
        yield
        return
    current = client.flood_sleep_threshold
    entry = _FLOOD_SLEEP_SUSPENDED.get(id(client))
    if entry is None:
        entry = _FLOOD_SLEEP_SUSPENDED[id(client)] = _FloodSleepSuspension(current)
    elif current is not entry.marker:  # the caller changed it since
        entry.caller_value = current
    entry.probes += 1
    try:
        client.flood_sleep_threshold = entry.marker
        yield
    finally:
        entry.probes -= 1
        if entry.probes == 0:
            del _FLOOD_SLEEP_SUSPENDED[id(client)]
            if client.flood_sleep_threshold is entry.marker:  # else the caller changed it
                client.flood_sleep_threshold = entry.caller_value


async def probe_client_health(client: Any, *, timeout_seconds: float = 30.0) -> HealthReport:
    """
    Ask Telegram whether ``client`` is authorized, without taking ownership of it.

    Sends one read-only ``updates.getState`` request. ``is_user_authorized()`` is
    not used because Telethon turns every RPC error, including rate limits and
    rejected API credentials, into False. The client is neither connected nor
    disconnected here.

    Rate limits are reported at once instead of being waited out. For that the
    client's ``flood_sleep_threshold`` equals 0 during the probe, so the client
    should not be running other requests at the same time. It is a private marker
    that counts as true, so compare it with a number and do not test its truth.

    A value set by the caller meanwhile is kept, including 0, if it is set on the
    client's own event loop. Overlapping probes through both a client and its
    takeout wrapper are not supported.
    """
    from telethon.tl.functions.updates import GetStateRequest

    if not client.is_connected():
        return HealthReport(AuthStatus.CONNECTION_FAILED, connected=False)
    try:
        with _flood_waits_raised(client):
            await asyncio.wait_for(client(GetStateRequest()), timeout_seconds)
    except Exception as exc:
        return _classify_client_error(exc)
    return HealthReport(AuthStatus.AUTHORIZED, connected=True, authorized=True)


# ═══════════════════════════════════════════════════════════════════════════
# B3 — SINGLE-CLIENT LIFECYCLE
# ═══════════════════════════════════════════════════════════════════════════

ClientFactory = Callable[[str, int, str], Any]
CredentialResolver = Callable[[], Tuple[int, str]]


def _telethon_client_factory(session: str, api_id: int, api_hash: str) -> Any:
    from telethon import TelegramClient

    return TelegramClient(session, api_id, api_hash)


@dataclass
class ClientLease:
    """
    The one client of an operation.

    ``client`` may be handed to code that follows the Component 2.1 rule that a
    caller-owned client is never disconnected by the callee, such as
    ``scanner.run_incremental(..., client=lease.client)``. It is owned by the
    service and must not be used after the ``async with`` block.
    """

    client: Any = field(repr=False)
    report: HealthReport
    client_disconnected: Optional[bool] = None


class _OwnedClient:
    """
    The one client of an operation, together with the lock that protects it.

    The lock is released only once the client is known to be closed. Until then
    the object stays in ``_UNCLOSED``.
    """

    _MAX_ATTEMPTS = 2

    def __init__(self, lock: SessionOperationLock, disconnect_timeout: float) -> None:
        self.client: Any = None
        self.disconnected: Optional[bool] = None
        self.lock = lock
        self.loop = asyncio.get_running_loop()
        self.on_late_close: Optional[Callable[[], None]] = None
        self._timeout = disconnect_timeout
        self._closing: Optional["asyncio.Task[bool]"] = None
        self._recovering = False

    async def disconnect(self) -> Optional[bool]:
        """True only when a disconnect completed; None if there was no client."""
        if self.client is not None and self.disconnected is None:
            await self._close()
        return self.disconnected

    async def _close(self) -> None:
        """
        Disconnect within the time limit, whatever happens to the calling task.

        Cancellation is held back until the outcome is known and then raised. It
        neither stops nor repeats a disconnect that is under way.
        """
        deadline = time.monotonic() + self._timeout
        cancellation: Optional[asyncio.CancelledError] = None
        self.disconnected = False
        for attempt in range(self._MAX_ATTEMPTS):
            if attempt and time.monotonic() >= deadline:
                break
            if self._closing is None:
                self._closing = asyncio.create_task(self._request_disconnect())
            while not self._closing.done():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    await asyncio.wait({self._closing}, timeout=remaining)
                except asyncio.CancelledError as exc:
                    cancellation = exc
            if not self._closing.done():
                log.warning("Telegram client did not disconnect cleanly (still disconnecting).")
                break
            aborted = self._closing.cancelled()
            self.disconnected = self._collect()
            if self.disconnected or aborted:
                break
        if cancellation is not None:
            raise cancellation

    async def _request_disconnect(self) -> bool:
        pending = self.client.disconnect()
        if inspect.isawaitable(pending):
            await pending
        return not self.client.is_connected()

    def _collect(self) -> bool:
        """Evaluate and clear a finished attempt. An aborted one proves nothing."""
        closing, self._closing = self._closing, None
        if closing.cancelled():
            problem = "CancelledError"
        elif closing.exception() is not None:
            problem = type(closing.exception()).__name__
        elif not closing.result():
            problem = "still connected"
        else:
            return True
        log.warning("Telegram client did not disconnect cleanly (%s).", problem)
        return False

    def release_or_retain(self) -> None:
        """End the operation: free the lock, or keep it with the unclosed client."""
        if self.client is None or self.disconnected:
            self.lock.release()
            return
        log.warning("The session lock is kept because the Telegram client may still be connected.")
        _UNCLOSED.add(self)
        if self._closing is not None:
            self._closing.add_done_callback(self._closed_late)

    def _closed_late(self, closing: "asyncio.Task[bool]") -> None:
        # While recover() is waiting for the same attempt, it evaluates it.
        if closing is self._closing and not self._recovering and self._collect():
            self._finish_late()

    def _finish_late(self) -> None:
        self.disconnected = True
        _UNCLOSED.discard(self)
        try:
            if self.on_late_close is not None:
                self.on_late_close()  # still under the lock
        finally:
            self.lock.release()

    async def recover(self) -> bool:
        """Try again to close a retained client. True once its lock is released."""
        if self._recovering:
            return False
        own_loop = self.loop is asyncio.get_running_loop()
        if not own_loop and not self.loop.is_closed():
            return False
        self._recovering = True
        try:
            if own_loop:
                await self._close()
            else:
                self.disconnected = self._close_abandoned_session()
        finally:
            self._recovering = False
            if self.disconnected:
                self._finish_late()
            elif own_loop and self._closing is not None:
                self._closing.add_done_callback(self._closed_late)
        return bool(self.disconnected)

    def _close_abandoned_session(self) -> bool:
        """
        Close the session file of a client whose event loop is closed.

        Without its loop the client cannot send, receive, or reconnect. The lock
        still stays held unless the session file is closed without an error.
        """
        try:
            self.client.session.close()
        except Exception as exc:
            log.warning("Abandoned session file was not closed (%s).", type(exc).__name__)
            return False
        return True


# Clients that could not be closed. Keeps them, their disconnect task, and their
# lock alive when the operation and the service object are gone.
_UNCLOSED: Set[_OwnedClient] = set()


FileIdentity = Tuple[int, int, int, int]


def _same_path(first: Path, second: Path) -> bool:
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def _file_identity(path: Path) -> Optional[FileIdentity]:
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@dataclass
class _PendingCleanup:
    """
    The session file of a confirmed logout, so a later sign-in is never mistaken for it.

    ``identity`` is None until the client is closed, because Telethon still writes
    to the file while disconnecting.
    """

    original: Optional[FileIdentity]
    identity: Optional[FileIdentity] = None
    client_closed: bool = False


class TelegramAuthService:
    """
    Qt-free coordinator for operations on the one local Telegram session.

    Every operation resolves its own paths and credentials, so changed settings
    take effect immediately. Precedence stays with ``resolve_telegram_credentials``:
    original OS environment, then the DPAPI store, then the explicit ``.env``.

    Opening a client lets Telethon write to the session file, including its own
    schema upgrade. Only :func:`inspect_session` is read-only.
    """

    def __init__(
        self,
        *,
        runtime_paths: Optional[RuntimePaths] = None,
        session_stem: Optional[PathLike] = None,
        lock_file: Optional[PathLike] = None,
        credential_resolver: Optional[CredentialResolver] = None,
        client_factory: ClientFactory = _telethon_client_factory,
        lock_timeout_seconds: float = 2.0,
        connect_timeout_seconds: float = 60.0,
        rpc_timeout_seconds: float = 30.0,
        disconnect_timeout_seconds: float = 15.0,
    ) -> None:
        self._runtime_paths = runtime_paths
        self._session_stem = session_stem
        self._lock_file = lock_file
        self._credential_resolver = credential_resolver or self._resolve_credentials
        self._client_factory = client_factory
        self._lock_timeout = lock_timeout_seconds
        self._connect_timeout = connect_timeout_seconds
        self._rpc_timeout = rpc_timeout_seconds
        self._disconnect_timeout = disconnect_timeout_seconds
        # A confirmed logout whose files are not removed yet.
        self._pending_cleanup: Optional[_PendingCleanup] = None

    def inspect_session(self) -> SessionInspection:
        """Read-only local inspection. Needs no lock, credentials, or network."""
        return inspect_session(self._stem())

    @asynccontextmanager
    async def authenticated_client(self) -> AsyncIterator[ClientLease]:
        """
        Provide one connected client that Telegram has confirmed as authorized.

        Raises :class:`TelegramAuthServiceError` if that is not possible. Never
        prompts and never creates a session. Exceptions raised inside the block
        propagate unchanged, after the client is disconnected and the lock released.
        """
        async with self._session_client() as owned:
            report = await probe_client_health(owned.client, timeout_seconds=self._rpc_timeout)
            if not report.ok:
                disconnected = await owned.disconnect()
                raise TelegramAuthServiceError(replace(report, client_disconnected=disconnected))
            lease = ClientLease(owned.client, report)
            try:
                yield lease
            finally:
                try:
                    await owned.disconnect()
                finally:
                    lease.client_disconnected = owned.disconnected

    async def check_health(self, client: Any = None) -> HealthReport:
        """
        Report connection and authorization state; does not raise for failures.

        With ``client``, probes the caller's client and leaves its lifecycle and
        locking to the caller. Without, opens and closes one client itself.
        """
        if client is not None:
            return await probe_client_health(client, timeout_seconds=self._rpc_timeout)
        owned: Optional[_OwnedClient] = None
        try:
            async with self._session_client() as owned:
                report = await probe_client_health(owned.client, timeout_seconds=self._rpc_timeout)
        except TelegramAuthServiceError as exc:
            report = exc.report
        if owned is None:
            return report
        return replace(report, client_disconnected=owned.disconnected)

    async def logout(self, *, confirmed: bool = False) -> LogoutResult:
        """
        Log this session out on Telegram's server, then remove the local files.

        Does nothing unless the caller passes ``confirmed=True``. Local files are
        kept unless the server confirmed the logout *and* the client disconnected.
        Repeating the call is safe: after an earlier confirmed logout of this
        instance it only finishes the disconnect and the removal, without asking
        Telegram again (``confirmed_by_earlier_call``). Otherwise it reports that no
        local session exists.
        """
        if confirmed is not True:
            return LogoutResult(LogoutStatus.NOT_CONFIRMED)
        if self._pending_cleanup is not None:
            finished = await self._finish_pending_cleanup()
            if finished is not None:
                return finished

        # auth.LogOutRequest is sent directly instead of client.log_out(), which
        # deletes the session file itself and hides which step failed.
        from telethon import errors
        from telethon.tl.functions.auth import LogOutRequest
        from telethon.tl.types.auth import LoggedOut

        try:
            async with self._session_client() as owned:
                failure: Optional[HealthReport] = None
                refused = False
                try:
                    owned.client.flood_sleep_threshold = 0
                    answer = await asyncio.wait_for(
                        owned.client(LogOutRequest()), self._rpc_timeout
                    )
                    if not isinstance(answer, LoggedOut):
                        failure = HealthReport(AuthStatus.RPC_ERROR, connected=True)
                except Exception as exc:
                    failure = _classify_client_error(exc)
                    # Only a definite refusal proves that nothing happened. After a
                    # server fault, timeout, or lost connection it stays unknown.
                    refused = isinstance(exc, errors.RPCError) and not isinstance(
                        exc, (errors.ServerError, errors.TimedOutError)
                    )
                if failure is None:
                    # Before the next await, so that nothing can lose this fact.
                    self._remember_logout(owned)
                try:
                    disconnected = await owned.disconnect()
                except asyncio.CancelledError:
                    if failure is None and owned.disconnected:
                        self._remove_session_files()
                    raise

                if failure is not None:
                    log.warning("Telegram logout was not confirmed (%s).", failure.status.value)
                    return LogoutResult(
                        LogoutStatus.FAILED,
                        server_logged_out=False if refused else None,
                        client_disconnected=disconnected,
                        remaining_files=self._existing_files(),
                        failure=failure,
                    )
                if not disconnected:
                    return LogoutResult(
                        LogoutStatus.LOGGED_OUT_DISCONNECT_FAILED,
                        server_logged_out=True,
                        client_disconnected=False,
                        remaining_files=self._existing_files(),
                    )
                return self._remove_session_files()
        except TelegramAuthServiceError as exc:
            report = exc.report
        if report.status is AuthStatus.SESSION_MISSING:
            return LogoutResult(LogoutStatus.NO_LOCAL_SESSION)
        return LogoutResult(
            LogoutStatus.FAILED,
            client_disconnected=report.client_disconnected,
            remaining_files=self._existing_files(),
            failure=report,
        )

    # ── internals ──────────────────────────────────────────────────────────

    def _paths(self) -> RuntimePaths:
        return self._runtime_paths if self._runtime_paths is not None else resolve_runtime_paths()

    def _stem(self) -> PathLike:
        return self._session_stem if self._session_stem is not None else self._paths().session_file_stem

    def _resolve_credentials(self) -> Tuple[int, str]:
        paths = self._paths()
        resolved = resolve_telegram_credentials(
            credentials_file=paths.credentials_file, env_file=paths.env_file
        )
        return validate_telegram_credentials(
            resolved.api_id,
            resolved.api_hash,
            api_id_error=resolved.api_id_error,
            api_hash_error=resolved.api_hash_error,
        )

    async def _acquire_lock(self) -> SessionOperationLock:
        lock = SessionOperationLock(self._lock_file or self._paths().scraper_lock_file)
        for unclosed in [item for item in _UNCLOSED if _same_path(item.lock.path, lock.path)]:
            if not await unclosed.recover():
                raise TelegramAuthServiceError(
                    HealthReport(AuthStatus.LOCK_BUSY, client_disconnected=False)
                )
        try:
            await lock.acquire_async(self._lock_timeout)
            return lock
        except SessionLockTimeoutError:
            status = AuthStatus.LOCK_BUSY
        except SessionLockError:
            status = AuthStatus.LOCK_UNAVAILABLE
        raise TelegramAuthServiceError(HealthReport(status))

    @asynccontextmanager
    async def _session_client(self) -> AsyncIterator[_OwnedClient]:
        """Hold the lock around one connected client and always clean both up."""
        credentials: Optional[Tuple[int, str]] = None
        try:
            credentials = self._credential_resolver()
        except Exception:
            pass  # reported below, after the state of the session is known

        lock = await self._acquire_lock()
        owned = _OwnedClient(lock, self._disconnect_timeout)
        try:
            session = inspect_session(self._stem())
            blocked = self._blocked_status(session, credentials)
            if blocked is not None:
                raise TelegramAuthServiceError(HealthReport(blocked, session=session))
            if self._is_logged_out_session():
                # Opening it again would change the file, and the remaining cleanup
                # would then take it for a newer session.
                raise TelegramAuthServiceError(
                    HealthReport(AuthStatus.UNAUTHORIZED, authorized=False, session=session)
                )
            failure = await self._connect(owned, credentials)
            if failure is not None:
                disconnected = await owned.disconnect()
                raise TelegramAuthServiceError(
                    replace(failure, session=session, client_disconnected=disconnected)
                )
            yield owned
        finally:
            try:
                await owned.disconnect()
            finally:
                owned.release_or_retain()

    @staticmethod
    def _blocked_status(
        session: SessionInspection, credentials: Optional[Tuple[int, str]]
    ) -> Optional[AuthStatus]:
        if session.state is SessionState.MISSING:
            return AuthStatus.SESSION_MISSING
        if session.state is SessionState.UNINITIALIZED:
            return AuthStatus.SESSION_NOT_SIGNED_IN
        if not session.usable:
            return AuthStatus.SESSION_UNUSABLE
        if credentials is None:
            return AuthStatus.CREDENTIALS_UNAVAILABLE
        return None

    async def _connect(
        self, owned: _OwnedClient, credentials: Tuple[int, str]
    ) -> Optional[HealthReport]:
        # One attempt: Telethon already retries the connection internally.
        try:
            owned.client = self._client_factory(os.fspath(self._stem()), *credentials)
            await asyncio.wait_for(owned.client.connect(), self._connect_timeout)
        except Exception as exc:
            return _classify_client_error(exc)
        return None

    def _session_files(self) -> List[Path]:
        path = session_file_path(self._stem())
        return [path] + [_sidecar_path(path, suffix) for suffix in SESSION_SIDECAR_SUFFIXES]

    def _existing_files(self) -> Tuple[str, ...]:
        return tuple(path.name for path in self._session_files() if os.path.lexists(path))

    def _remember_logout(self, owned: _OwnedClient) -> None:
        session_file = self._session_files()[0]
        pending = _PendingCleanup(_file_identity(session_file))
        self._pending_cleanup = pending

        def closed() -> None:
            pending.client_closed = True
            pending.identity = _file_identity(session_file)
            # Same device and file number: Telethon's own last writes are fine, a
            # replaced file is not.
            if (pending.identity or ())[:2] != (pending.original or ())[:2]:
                if self._pending_cleanup is pending:
                    self._pending_cleanup = None

        owned.on_late_close = closed

    def _remove_session_files(self) -> LogoutResult:
        """Call only after a confirmed logout and a completed disconnect."""
        for path in self._session_files():
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                # The database goes first. If it cannot be removed, its sidecars
                # stay with it.
                log.warning("Session file removal is incomplete (%s).", type(exc).__name__)
                break
        remaining = self._existing_files()
        identity = _file_identity(self._session_files()[0])
        self._pending_cleanup = (
            _PendingCleanup(identity, identity, client_closed=True) if remaining else None
        )
        return LogoutResult(
            LogoutStatus.LOGGED_OUT_CLEANUP_INCOMPLETE if remaining else LogoutStatus.LOGGED_OUT,
            server_logged_out=True,
            client_disconnected=True,
            local_files_removed=not remaining,
            remaining_files=remaining,
        )

    def _is_logged_out_session(self) -> bool:
        """
        Whether the local file is still the one of a confirmed logout.

        Call only with the lock held. Forgets the logout if the file was replaced.
        """
        pending = self._pending_cleanup
        if pending is None:
            return False
        session_file = self._session_files()[0]
        identity = _file_identity(session_file)
        if identity == pending.identity and (
            identity is not None or not os.path.lexists(session_file)
        ):
            return True
        self._pending_cleanup = None
        return False

    async def _finish_pending_cleanup(self) -> Optional[LogoutResult]:
        """Continue an already confirmed logout, unless its files were replaced."""
        pending = self._pending_cleanup
        try:
            lock = await self._acquire_lock()
        except TelegramAuthServiceError as exc:
            closed = pending.client_closed
            return LogoutResult(
                LogoutStatus.LOGGED_OUT_CLEANUP_INCOMPLETE
                if closed
                else LogoutStatus.LOGGED_OUT_DISCONNECT_FAILED,
                server_logged_out=True,
                client_disconnected=closed,
                remaining_files=self._existing_files(),
                failure=exc.report,
                confirmed_by_earlier_call=True,
            )
        try:
            if not self._is_logged_out_session():
                return None
            return replace(self._remove_session_files(), confirmed_by_earlier_call=True)
        finally:
            lock.release()
