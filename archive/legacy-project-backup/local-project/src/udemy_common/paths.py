"""
udemy_common/paths.py — Unified CWD-independent runtime path resolver
=======================================================================

Establishes strict separation between:
1. ``APP_ROOT``: Application installation or source-checkout root (read-only code/resources).
2. ``USER_DATA_ROOT``: Per-user writable data directory (default ``%LOCALAPPDATA%\\UdemyLinkManager``).
3. ``PORTABLE_ROOT``: Explicitly opted-in portable location enabled via ``portable.flag``.

Also provides an opt-in, non-destructive copy-and-verify data migration helper
that never deletes or overwrites source files automatically.

This module intentionally uses Python stdlib only (no PySide6, no Telethon) to
prevent circular imports and GUI startup side effects during path resolution.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple, Union


APP_DIR_NAME: str = "UdemyLinkManager"
DATA_DIR_ENV_VAR: str = "UDEMY_DATA_DIR"
ENV_FILE_ENV_VAR: str = "UDEMY_ENV_FILE"
APP_MODE_ENV_VAR: str = "UDEMY_APP_MODE"
PORTABLE_MARKER_FILENAME: str = "portable.flag"

_VALID_EXPLICIT_MODES: frozenset[str] = frozenset(
    {"", "auto", "installed", "portable", "source_dev"}
)


class PathConfigurationError(RuntimeError):
    """Raised when explicit runtime path configuration is invalid or ambiguous."""


class DataMigrationError(RuntimeError):
    """Raised when opt-in data migration fails validation or safety checks."""


@dataclass(frozen=True)
class RuntimePaths:
    """Resolved runtime directory layout separating read-only code and writable state."""

    app_root: Path
    bundle_root: Path
    user_data_root: Path
    portable_root: Path
    data_root: Path
    mode: str
    env_file: Path
    data_dir: Path
    urls_dir: Path
    checkpoints_dir: Path
    state_dir: Path
    db_backups_dir: Path
    scraper_backups_dir: Path
    sessions_dir: Path
    logs_dir: Path
    permanent_archive_file: Path
    latest_run_file: Path
    seen_file: Path
    session_file_stem: Path
    log_file: Path
    link_manager_log_file: Path
    scraper_lock_file: Path
    tracking_db_file: Path
    instance_lock_file: Path
    credentials_file: Path


@dataclass(frozen=True)
class CopiedFileVerification:
    """Verification record for a file copied during opt-in data migration."""

    relative_path: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class DataMigrationReport:
    """Summary returned by ``copy_data_root_non_destructive``."""

    source_root: Path
    dest_root: Path
    copied_files: Tuple[CopiedFileVerification, ...]
    skipped_files: Tuple[str, ...]
    verified: bool
    total_bytes: int


def _normalize_path_no_cwd(raw_path: Union[str, Path], anchor: Path) -> Path:
    """Resolve a path deterministically without depending on ``Path.cwd()``."""
    candidate = Path(os.path.expanduser(str(raw_path)))
    if not candidate.is_absolute():
        candidate = anchor / candidate
    return Path(os.path.normpath(str(candidate.resolve())))


def _is_protected_or_system_location(path: Path) -> bool:
    """Return True if path resides inside standard read-only OS or site-packages dirs."""
    norm = os.path.normcase(os.path.abspath(str(path)))
    parts = {p.lower() for p in Path(norm).parts}
    if "site-packages" in parts or "dist-packages" in parts:
        return True
    for env_key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "WINDIR"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            root_norm = os.path.normcase(os.path.abspath(raw))
            if norm == root_norm or norm.startswith(root_norm.rstrip("\\/") + os.sep):
                return True
    return False


def _looks_like_source_checkout(candidate: Path) -> bool:
    """Identify an editable source repository root vs an installed deployment."""
    if _is_protected_or_system_location(candidate):
        return False
    return (
        (candidate / "pyproject.toml").is_file()
        and (candidate / "main.py").is_file()
        and (candidate / "src" / "udemy_link_manager").is_dir()
        and (candidate / "src" / "udemy_scraper").is_dir()
    )


def _resolve_home_dir_safe(
    env: Mapping[str, str],
    home_dir: Optional[Path] = None,
) -> Path:
    """Resolve user home safely without failing in minimal stripped Windows environments."""
    if home_dir is not None:
        return Path(home_dir).resolve()
    for key in ("USERPROFILE", "HOME"):
        val = env.get(key, "").strip()
        if val:
            return Path(os.path.expanduser(val)).resolve()
    homedrive = env.get("HOMEDRIVE", "").strip()
    homepath = env.get("HOMEPATH", "").strip()
    if homedrive and homepath:
        return Path(homedrive + homepath).resolve()
    try:
        return Path.home().resolve()
    except RuntimeError:
        import tempfile

        fallback_temp = env.get("TEMP", "").strip() or env.get("TMP", "").strip() or tempfile.gettempdir()
        return Path(fallback_temp).resolve()


def get_user_data_root(
    *,
    environ: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
    home_dir: Optional[Path] = None,
) -> Path:
    """
    Compute the deterministic per-user writable data root.

    On Windows: ``%LOCALAPPDATA%\\UdemyLinkManager`` (or ``~/AppData/Local/UdemyLinkManager``
    when ``LOCALAPPDATA`` is unset).
    On POSIX: ``$XDG_DATA_HOME/UdemyLinkManager`` or ``~/.local/share/UdemyLinkManager``.
    """
    env = os.environ if environ is None else environ
    plat = os.name if platform_name is None else platform_name

    if plat == "nt":
        local_app_data = env.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            base = Path(os.path.expanduser(local_app_data))
            if not base.is_absolute():
                base = _resolve_home_dir_safe(env, home_dir) / base
        else:
            base = _resolve_home_dir_safe(env, home_dir) / "AppData" / "Local"
    else:
        xdg_data = env.get("XDG_DATA_HOME", "").strip()
        if xdg_data:
            base = Path(os.path.expanduser(xdg_data))
            if not base.is_absolute():
                base = _resolve_home_dir_safe(env, home_dir) / base
        else:
            base = _resolve_home_dir_safe(env, home_dir) / ".local" / "share"

    return (base / APP_DIR_NAME).resolve()


def detect_app_root(
    *,
    app_root: Optional[Union[str, Path]] = None,
    frozen: Optional[bool] = None,
    executable: Optional[Union[str, Path]] = None,
    meipass: Optional[Union[str, Path]] = None,
) -> Tuple[Path, Path, bool]:
    """
    Determine ``(app_root, bundle_root, is_source_checkout)`` without inspecting CWD.

    - In frozen builds (PyInstaller), ``app_root`` is the directory containing the
      executable, ``bundle_root`` is ``sys._MEIPASS`` (or ``app_root``), and
      ``is_source_checkout`` is always ``False``.
    - In source checkouts, ``app_root`` and ``bundle_root`` point to the repo root.
    - In non-frozen wheel/site-packages installs, ``app_root`` is the Python executable's
      parent (or package install parent) and ``is_source_checkout`` is ``False``.
    """
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    exe_path = Path(sys.executable if executable is None else executable).resolve()

    if app_root is not None:
        resolved_app_root = Path(os.path.expanduser(str(app_root))).resolve()
    elif is_frozen:
        resolved_app_root = exe_path.parent
    else:
        source_candidate = Path(__file__).resolve().parent.parent.parent
        if _looks_like_source_checkout(source_candidate):
            resolved_app_root = source_candidate
        else:
            resolved_app_root = exe_path.parent

    if is_frozen:
        raw_meipass = getattr(sys, "_MEIPASS", None) if meipass is None else meipass
        resolved_bundle_root = (
            Path(os.path.expanduser(str(raw_meipass))).resolve()
            if raw_meipass
            else resolved_app_root
        )
        return resolved_app_root, resolved_bundle_root, False

    src_checkout = _looks_like_source_checkout(resolved_app_root)
    return resolved_app_root, resolved_app_root, src_checkout


def resolve_runtime_paths(
    *,
    app_root: Optional[Union[str, Path]] = None,
    environ: Optional[Mapping[str, str]] = None,
    frozen: Optional[bool] = None,
    executable: Optional[Union[str, Path]] = None,
    meipass: Optional[Union[str, Path]] = None,
    platform_name: Optional[str] = None,
    home_dir: Optional[Path] = None,
) -> RuntimePaths:
    """
    Resolve all application and writable runtime paths deterministically.

    Data-root precedence (highest to lowest):
        1. Explicit ``UDEMY_DATA_DIR`` environment variable (``env_override``).
        2. Explicit ``portable.flag`` file adjacent to ``APP_ROOT`` (``portable``),
           or explicit ``UDEMY_APP_MODE=portable``.
        3. Installed / frozen execution (``installed``) -> ``%LOCALAPPDATA%\\UdemyLinkManager``.
        4. Editable source-development checkout (``source_dev``) -> ``APP_ROOT``.

    Never creates directories on disk and never silently switches away from an
    explicitly configured or expected root when that root is unavailable.
    """
    env = os.environ if environ is None else environ
    resolved_app_root, resolved_bundle_root, is_source_checkout = detect_app_root(
        app_root=app_root,
        frozen=frozen,
        executable=executable,
        meipass=meipass,
    )
    user_data_root = get_user_data_root(
        environ=env,
        platform_name=platform_name,
        home_dir=home_dir,
    )
    portable_root = resolved_app_root

    explicit_mode = env.get(APP_MODE_ENV_VAR, "").strip().lower()
    if explicit_mode not in _VALID_EXPLICIT_MODES:
        raise PathConfigurationError(
            f"Unsupported {APP_MODE_ENV_VAR} value {explicit_mode!r}; expected one of "
            "'installed', 'portable', 'source_dev', 'auto'."
        )

    raw_data_dir = env.get(DATA_DIR_ENV_VAR)
    portable_marker = resolved_app_root / PORTABLE_MARKER_FILENAME

    if raw_data_dir is not None and raw_data_dir != "":
        stripped = raw_data_dir.strip()
        if not stripped:
            raise PathConfigurationError(
                f"{DATA_DIR_ENV_VAR} is set to whitespace; provide a valid directory path or unset it."
            )
        data_root = _normalize_path_no_cwd(stripped, resolved_app_root)
        if data_root.exists() and data_root.is_file():
            raise PathConfigurationError(
                f"{DATA_DIR_ENV_VAR} points to a regular file instead of a directory: '{data_root}'."
            )
        mode = "env_override"
    elif portable_marker.exists() or explicit_mode == "portable":
        data_root = portable_root
        mode = "portable"
    elif explicit_mode == "installed" or (not is_source_checkout and explicit_mode != "source_dev"):
        if user_data_root.exists() and user_data_root.is_file():
            raise PathConfigurationError(
                f"Configured user data root points to a regular file: '{user_data_root}'."
            )
        data_root = user_data_root
        mode = "installed"
    else:
        data_root = resolved_app_root
        mode = "source_dev"

    raw_env_file = env.get(ENV_FILE_ENV_VAR)
    if raw_env_file is not None and raw_env_file != "":
        stripped_env = raw_env_file.strip()
        if not stripped_env:
            raise PathConfigurationError(
                f"{ENV_FILE_ENV_VAR} is set to whitespace; provide a valid file path or unset it."
            )
        env_file = _normalize_path_no_cwd(stripped_env, data_root)
        if env_file.exists() and env_file.is_dir():
            raise PathConfigurationError(
                f"{ENV_FILE_ENV_VAR} points to a directory instead of a file: '{env_file}'."
            )
    else:
        env_file = data_root / ".env"

    data_dir = data_root / "data"
    urls_dir = data_dir / "urls"
    checkpoints_dir = data_dir / "checkpoints"
    state_dir = data_dir / "state"
    db_backups_dir = state_dir / "backups"
    scraper_backups_dir = data_root / "backups"
    sessions_dir = data_root / "sessions"
    logs_dir = data_root / "logs"

    return RuntimePaths(
        app_root=resolved_app_root,
        bundle_root=resolved_bundle_root,
        user_data_root=user_data_root,
        portable_root=portable_root,
        data_root=data_root,
        mode=mode,
        env_file=env_file,
        data_dir=data_dir,
        urls_dir=urls_dir,
        checkpoints_dir=checkpoints_dir,
        state_dir=state_dir,
        db_backups_dir=db_backups_dir,
        scraper_backups_dir=scraper_backups_dir,
        sessions_dir=sessions_dir,
        logs_dir=logs_dir,
        permanent_archive_file=urls_dir / "udemy_links.txt",
        latest_run_file=urls_dir / "latest_run_links.txt",
        seen_file=checkpoints_dir / "seen_messages.json",
        session_file_stem=sessions_dir / "udemy_session",
        log_file=logs_dir / "extractor.log",
        link_manager_log_file=logs_dir / "link_manager.log",
        scraper_lock_file=data_root / ".extractor.lock",
        tracking_db_file=state_dir / "opened_links.sqlite3",
        instance_lock_file=state_dir / "opened_links.lock",
        credentials_file=data_root / "credentials.dpapi",
    )


def _compute_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest().upper()


def _is_file_exclusively_locked_by_other(lock_path: Path) -> bool:
    """Non-destructively probe whether an existing OS lock file is held by another process."""
    if not lock_path.exists():
        return False
    try:
        handle = open(lock_path, "r+b")
    except FileNotFoundError:
        return False
    except OSError:
        return True

    try:
        if os.name == "nt":
            import msvcrt

            try:
                os.lseek(handle.fileno(), 0, os.SEEK_SET)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            try:
                os.lseek(handle.fileno(), 0, os.SEEK_SET)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            return False
        else:
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            return False
    finally:
        try:
            handle.close()
        except OSError:
            pass


def _collect_migration_candidates(
    source_root: Path,
    *,
    include_backups: bool,
    include_logs: bool,
) -> List[Path]:
    """Enumerate relative paths under ``source_root`` eligible for opt-in copy."""
    candidates: List[Path] = []
    explicit_relatives = (
        Path("data/urls/udemy_links.txt"),
        Path("data/urls/latest_run_links.txt"),
        Path("data/checkpoints/seen_messages.json"),
        Path("data/checkpoints/seen_messages_backup.json"),
        Path("data/checkpoints/udemy_seen_ids.json"),
        Path("data/state/opened_links.sqlite3"),
        Path("data/state/opened_links.sqlite3-wal"),
        Path("data/state/opened_links.sqlite3-shm"),
        Path(".env"),
    )
    for rel in explicit_relatives:
        full = source_root / rel
        if full.is_file():
            candidates.append(rel)

    sessions_dir = source_root / "sessions"
    if sessions_dir.is_dir():
        for entry in sorted(sessions_dir.iterdir()):
            if entry.is_file() and entry.name.endswith(".session"):
                candidates.append(entry.relative_to(source_root))

    if include_backups:
        for bak_dir in (source_root / "data" / "state" / "backups", source_root / "backups"):
            if bak_dir.is_dir():
                for entry in sorted(bak_dir.rglob("*")):
                    if entry.is_file():
                        candidates.append(entry.relative_to(source_root))

    if include_logs:
        logs_dir = source_root / "logs"
        if logs_dir.is_dir():
            for entry in sorted(logs_dir.rglob("*")):
                if entry.is_file():
                    candidates.append(entry.relative_to(source_root))

    return candidates


def copy_data_root_non_destructive(
    source_root: Path,
    dest_root: Path,
    *,
    overwrite_existing: bool = False,
    include_backups: bool = True,
    include_logs: bool = False,
) -> DataMigrationReport:
    """
    Opt-in, non-destructive copy-and-verify migration between data roots.

    Guarantees:
    - Never invoked automatically on startup or import.
    - Never deletes, truncates, renames, or modifies any file in ``source_root``.
    - Refuses to proceed if source or destination locks are currently active.
    - Refuses to overwrite existing destination files unless ``overwrite_existing=True``.
    - Compares byte size and SHA-256 checksum for every copied file, plus runs a
      read-only SQLite ``PRAGMA integrity_check`` on the copied database when no
      unmerged WAL sidecar is present.
    """
    src = Path(source_root).resolve()
    dst = Path(dest_root).resolve()

    if src == dst:
        raise DataMigrationError(
            f"Source and destination data roots resolve to the same directory: '{src}'."
        )
    if not src.exists() or not src.is_dir():
        raise DataMigrationError(f"Source data root does not exist: '{src}'.")
    if dst.exists() and dst.is_file():
        raise DataMigrationError(f"Destination data root is a regular file: '{dst}'.")

    for lock_candidate in (
        src / ".extractor.lock",
        src / "data" / "state" / "opened_links.oslock",
        dst / ".extractor.lock",
        dst / "data" / "state" / "opened_links.oslock",
    ):
        if _is_file_exclusively_locked_by_other(lock_candidate):
            raise DataMigrationError(
                f"Active lock detected at '{lock_candidate}'. Stop running processes before migrating."
            )

    relatives = _collect_migration_candidates(
        src,
        include_backups=include_backups,
        include_logs=include_logs,
    )

    conflicts = [rel.as_posix() for rel in relatives if (dst / rel).exists()]
    if conflicts and not overwrite_existing:
        raise FileExistsError(
            "Destination already contains target file(s) and overwrite_existing=False: "
            + ", ".join(conflicts[:5])
        )

    copied_records: List[CopiedFileVerification] = []
    skipped_records: List[str] = []
    total_bytes = 0

    for rel in relatives:
        src_file = src / rel
        dst_file = dst / rel
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)

        src_size = src_file.stat().st_size
        dst_size = dst_file.stat().st_size
        src_hash = _compute_sha256(src_file)
        dst_hash = _compute_sha256(dst_file)

        if src_size != dst_size or src_hash != dst_hash:
            raise DataMigrationError(
                f"Copy verification failed for '{rel.as_posix()}': "
                f"src=({src_size}, {src_hash}) vs dst=({dst_size}, {dst_hash})."
            )

        total_bytes += dst_size
        copied_records.append(
            CopiedFileVerification(
                relative_path=rel.as_posix(),
                size_bytes=dst_size,
                sha256=dst_hash,
            )
        )

    dst_db = dst / "data" / "state" / "opened_links.sqlite3"
    dst_wal = dst / "data" / "state" / "opened_links.sqlite3-wal"
    if dst_db.is_file() and not (dst_wal.is_file() and dst_wal.stat().st_size > 0):
        conn = sqlite3.connect(f"file:{dst_db.as_posix()}?mode=ro", uri=True)
        try:
            conn.execute("PRAGMA query_only = ON;")
            rows = [r[0] for r in conn.execute("PRAGMA integrity_check;").fetchall()]
            if rows != ["ok"]:
                raise DataMigrationError(
                    f"Copied database failed PRAGMA integrity_check: {rows}"
                )
        finally:
            conn.close()

    return DataMigrationReport(
        source_root=src,
        dest_root=dst,
        copied_files=tuple(copied_records),
        skipped_files=tuple(skipped_records),
        verified=True,
        total_bytes=total_bytes,
    )
