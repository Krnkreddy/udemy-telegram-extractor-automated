"""
udemy_link_manager/services/file_watcher.py — Qt-native authoritative source file watcher
=========================================================================================

Monitors the active authoritative URL input file on the Qt GUI thread using
QFileSystemWatcher + debounced QTimer verification, safely handling Windows atomic
replacements, deletion/recreation, transient write locks, and clean shutdown.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from udemy_link_manager.config import LATEST_RUN_FILE, PERMANENT_ARCHIVE_FILE


@dataclass(frozen=True)
class FileFingerprint:
    """Read-only content and availability snapshot for a watched URL file."""

    exists: bool
    size: int = 0
    mtime_ns: int = 0
    sha256: Optional[str] = None
    readable: bool = True
    transient_busy: bool = False
    error: Optional[str] = None

    def content_key(self) -> Tuple[bool, int, Optional[str]]:
        """Comparable key representing actual file presence and content."""
        return (self.exists, self.size, self.sha256)


def _norm_key(path: Path) -> str:
    """Return case- and separator-normalized absolute path string."""
    return os.path.normcase(os.path.abspath(str(path)))


def resolve_authoritative_paths(
    source_type: str,
    custom_path: Optional[Path] = None,
    permanent_file: Path = PERMANENT_ARCHIVE_FILE,
    latest_file: Path = LATEST_RUN_FILE,
) -> List[Path]:
    """
    Resolve the authoritative input path(s) to watch for the active source mode.

    In default ``permanent`` mode only ``udemy_links.txt`` is monitored, ensuring
    writes to sibling outputs such as ``latest_run_links.txt`` or checkpoints
    never trigger false reload notifications.
    """
    if source_type == "permanent":
        return [permanent_file]
    if source_type == "latest_run":
        return [latest_file]
    if source_type == "combined":
        return [permanent_file, latest_file]
    if source_type == "custom" and custom_path is not None:
        return [custom_path]
    return []


def probe_file_fingerprint(path: Path) -> FileFingerprint:
    """
    Safely read file metadata and SHA-256 without modifying or locking the file.

    Returns ``transient_busy=True`` if a lock/sharing violation occurs or if file
    size/mtime changes mid-read (active external writer).
    """
    try:
        st_before = path.stat()
    except FileNotFoundError:
        return FileFingerprint(exists=False, readable=True)
    except OSError as exc:
        return FileFingerprint(
            exists=True,
            readable=False,
            transient_busy=True,
            error=str(exc),
        )

    hasher = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                hasher.update(chunk)
        st_after = path.stat()
    except FileNotFoundError:
        return FileFingerprint(exists=False, readable=True)
    except OSError as exc:
        return FileFingerprint(
            exists=True,
            size=st_before.st_size,
            mtime_ns=st_before.st_mtime_ns,
            readable=False,
            transient_busy=True,
            error=str(exc),
        )

    if (st_before.st_size, st_before.st_mtime_ns) != (st_after.st_size, st_after.st_mtime_ns):
        return FileFingerprint(
            exists=True,
            size=st_after.st_size,
            mtime_ns=st_after.st_mtime_ns,
            readable=False,
            transient_busy=True,
            error="File modified while reading",
        )

    return FileFingerprint(
        exists=True,
        size=st_after.st_size,
        mtime_ns=st_after.st_mtime_ns,
        sha256=hasher.hexdigest(),
        readable=True,
    )


def _quick_stat(path: Path) -> Tuple[bool, int, int]:
    """Return lightweight (exists, size, mtime_ns) tuple without reading file contents."""
    try:
        st = path.stat()
        return (True, st.st_size, st.st_mtime_ns)
    except FileNotFoundError:
        return (False, 0, 0)
    except OSError:
        # Treat permission/sharing error as a stat change so retry backoff runs.
        return (True, -1, -1)


class ScraperFileWatcher(QObject):
    """
    Debounced Qt filesystem watcher for Link Manager's active source file(s).

    Signals:
        source_changed(change_kind, changed_paths): Emitted once per confirmed external change
            (``change_kind`` is ``"modified"``, ``"recreated"``, or ``"deleted"``).
        source_unavailable(path, reason): Emitted if a watched file remains unreadable
            past transient retry attempts.
    """

    source_changed = Signal(str, list)
    source_unavailable = Signal(str, str)

    def __init__(
        self,
        parent: Optional[QObject] = None,
        debounce_ms: int = 250,
        retry_delay_ms: int = 150,
        max_retries: int = 6,
    ) -> None:
        super().__init__(parent)
        self._debounce_ms = max(0, int(debounce_ms))
        self._retry_delay_ms = max(10, int(retry_delay_ms))
        self._max_retries = max(0, int(max_retries))

        self._fs_watcher = QFileSystemWatcher(self)
        self._fs_watcher.fileChanged.connect(self._on_file_changed)
        self._fs_watcher.directoryChanged.connect(self._on_directory_changed)

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(self._debounce_ms)
        self._debounce_timer.timeout.connect(self._evaluate_changes)

        self._retry_timer = QTimer(self)
        self._retry_timer.setSingleShot(True)
        self._retry_timer.setInterval(self._retry_delay_ms)
        self._retry_timer.timeout.connect(self._evaluate_changes)

        self._targets: Tuple[Path, ...] = ()
        self._target_norm_set: set[str] = set()
        self._loaded_fingerprints: Dict[str, FileFingerprint] = {}
        self._last_stats: Dict[str, Tuple[bool, int, int]] = {}
        self._last_notified_state: Optional[Tuple[Tuple[str, bool, int, Optional[str]], ...]] = None
        self._last_notified_fingerprints: Dict[str, FileFingerprint] = {}
        self._pending_retry_count: int = 0
        self._notifications_deferred: bool = False
        self._deferred_dirty: bool = False
        self._stopped: bool = False

    @property
    def target_paths(self) -> Tuple[Path, ...]:
        """Configured authoritative source paths currently monitored."""
        return self._targets

    def watched_files(self) -> List[str]:
        """Return currently registered file paths inside QFileSystemWatcher."""
        return list(self._fs_watcher.files())

    def watched_directories(self) -> List[str]:
        """Return currently registered directory paths inside QFileSystemWatcher."""
        return list(self._fs_watcher.directories())

    def set_targets(self, paths: Sequence[Path], reset_baseline: bool = True) -> None:
        """
        Replace the active authoritative target paths and reset baseline fingerprints.

        Must be invoked on the Qt GUI thread owning this QObject.
        """
        if self._stopped:
            return

        self._debounce_timer.stop()
        self._retry_timer.stop()
        self._pending_retry_count = 0

        deduped: List[Path] = []
        seen: set[str] = set()
        for raw_path in paths:
            resolved = Path(os.path.abspath(str(raw_path)))
            key = _norm_key(resolved)
            if key not in seen:
                seen.add(key)
                deduped.append(resolved)

        self._clear_fs_watches()
        self._targets = tuple(deduped)
        self._target_norm_set = seen
        self._last_notified_state = None
        self._last_notified_fingerprints = {}

        if reset_baseline:
            self.mark_reloaded()
        else:
            self._sync_watched_paths()

    def mark_reloaded(self) -> None:
        """Capture current disk state as loaded baseline and reset notification deduplication."""
        self._debounce_timer.stop()
        self._retry_timer.stop()
        self._pending_retry_count = 0

        loaded: Dict[str, FileFingerprint] = {}
        stats: Dict[str, Tuple[bool, int, int]] = {}
        for target in self._targets:
            key = _norm_key(target)
            fp = probe_file_fingerprint(target)
            loaded[key] = fp
            stats[key] = (fp.exists, fp.size, fp.mtime_ns) if fp.readable else _quick_stat(target)

        self._loaded_fingerprints = loaded
        self._last_stats = stats
        self._last_notified_state = None
        self._last_notified_fingerprints = {}
        self._deferred_dirty = False
        self._sync_watched_paths()

    @property
    def notifications_deferred(self) -> bool:
        """Return True while notifications are coalesced during a managed scraper run."""
        return self._notifications_deferred

    def set_notifications_deferred(self, deferred: bool) -> None:
        """
        Defer change notifications during an active scraper run without disabling OS watches.

        When deferral ends, synchronously perform one final change verification so any
        changes written during the run surface cleanly via normal user-controlled notification.
        """
        if self._stopped:
            return

        deferred_flag = bool(deferred)
        if deferred_flag == self._notifications_deferred:
            return

        self._notifications_deferred = deferred_flag
        if deferred_flag:
            self._debounce_timer.stop()
            self._retry_timer.stop()
            self._pending_retry_count = 0
            self._sync_watched_paths()
        else:
            was_dirty = self._deferred_dirty
            self._deferred_dirty = False
            self._sync_watched_paths()
            if was_dirty or self._has_unnotified_disk_change():
                self._evaluate_changes()

    def _has_unnotified_disk_change(self) -> bool:
        """Fast check whether any target stat changed relative to loaded baseline."""
        for target in self._targets:
            key = _norm_key(target)
            cur_stat = _quick_stat(target)
            loaded_fp = self._loaded_fingerprints.get(key)
            loaded_stat = (
                (loaded_fp.exists, loaded_fp.size, loaded_fp.mtime_ns)
                if loaded_fp is not None
                else None
            )
            if cur_stat != loaded_stat:
                return True
        return False

    def stop(self) -> None:
        """Stop timers and detach all QFileSystemWatcher watches cleanly on close."""
        if self._stopped:
            return
        self._stopped = True
        self._debounce_timer.stop()
        self._retry_timer.stop()
        self._clear_fs_watches()
        self._targets = ()
        self._target_norm_set.clear()

    # -------------------------------------------------------------------------
    # Internal helpers & Qt slots
    # -------------------------------------------------------------------------

    def _clear_fs_watches(self) -> None:
        files = self._fs_watcher.files()
        if files:
            self._fs_watcher.removePaths(files)
        dirs = self._fs_watcher.directories()
        if dirs:
            self._fs_watcher.removePaths(dirs)

    def _sync_watched_paths(self) -> None:
        """Ensure all existing targets and parent directories remain registered."""
        if self._stopped:
            return

        current_files = {_norm_key(Path(p)) for p in self._fs_watcher.files()}
        current_dirs = {_norm_key(Path(d)) for d in self._fs_watcher.directories()}

        desired_dirs: Dict[str, Path] = {}
        for target in self._targets:
            key = _norm_key(target)
            if target.exists() and key not in current_files:
                self._fs_watcher.addPath(str(target))
            parent = target.parent
            if parent.exists():
                desired_dirs[_norm_key(parent)] = parent

        for dir_key, dir_path in desired_dirs.items():
            if dir_key not in current_dirs:
                self._fs_watcher.addPath(str(dir_path))

    def _reregister_replaced_file(self, target: Path) -> None:
        """Refresh Windows file handle registration after replace or recreation."""
        if not target.exists():
            return
        target_str = str(target)
        key = _norm_key(target)
        watched = {_norm_key(Path(p)): p for p in self._fs_watcher.files()}
        if key in watched:
            self._fs_watcher.removePath(watched[key])
        self._fs_watcher.addPath(target_str)

    def _on_file_changed(self, path_str: str) -> None:
        if self._stopped:
            return
        key = _norm_key(Path(path_str))
        if key not in self._target_norm_set:
            return
        self._sync_watched_paths()
        self._schedule_debounced_check()

    def _on_directory_changed(self, dir_str: str) -> None:
        if self._stopped:
            return
        self._sync_watched_paths()
        # Ignore sibling files (e.g., latest_run_links.txt or .tmp) when targets are untouched.
        dir_key = _norm_key(Path(dir_str))
        relevant_change = False
        for target in self._targets:
            if _norm_key(target.parent) != dir_key:
                continue
            key = _norm_key(target)
            cur_stat = _quick_stat(target)
            prev_stat = self._last_stats.get(key)
            loaded_fp = self._loaded_fingerprints.get(key)
            loaded_stat = (
                (loaded_fp.exists, loaded_fp.size, loaded_fp.mtime_ns)
                if loaded_fp is not None
                else None
            )
            if cur_stat != prev_stat or cur_stat != loaded_stat:
                relevant_change = True
                break

        if relevant_change:
            self._schedule_debounced_check()

    def _schedule_debounced_check(self) -> None:
        if self._notifications_deferred:
            self._deferred_dirty = True
            self._debounce_timer.stop()
            self._retry_timer.stop()
            return
        self._retry_timer.stop()
        self._pending_retry_count = 0
        self._debounce_timer.start(self._debounce_ms)

    def _evaluate_changes(self) -> None:
        if self._stopped or not self._targets:
            return
        if self._notifications_deferred:
            self._deferred_dirty = True
            return

        self._sync_watched_paths()

        probed: Dict[str, FileFingerprint] = {}
        for target in self._targets:
            key = _norm_key(target)
            fp = probe_file_fingerprint(target)
            probed[key] = fp
            if fp.transient_busy:
                if self._pending_retry_count < self._max_retries:
                    self._pending_retry_count += 1
                    self._retry_timer.start(self._retry_delay_ms)
                else:
                    self.source_unavailable.emit(str(target), fp.error or "File temporarily unavailable")
                return

        self._pending_retry_count = 0

        # Refresh file watch handles for any targets whose metadata changed (e.g., os.replace).
        for target in self._targets:
            key = _norm_key(target)
            fp = probed[key]
            cur_stat = (fp.exists, fp.size, fp.mtime_ns)
            if fp.exists and cur_stat != self._last_stats.get(key):
                self._reregister_replaced_file(target)
            self._last_stats[key] = cur_stat

        state_key = tuple(
            (key, *probed[key].content_key())
            for key in sorted(probed)
        )
        loaded_state_key = tuple(
            (
                key,
                *(
                    self._loaded_fingerprints[key].content_key()
                    if key in self._loaded_fingerprints
                    else (False, 0, None)
                ),
            )
            for key in sorted(probed)
        )

        recovered_from_deletion = any(
            (key in self._last_notified_fingerprints)
            and (not self._last_notified_fingerprints[key].exists)
            and probed[key].exists
            for key in probed
        )

        if state_key == loaded_state_key and not recovered_from_deletion:
            # Disk content matches already-loaded snapshot; suppress duplicate alerts.
            self._last_notified_state = None
            self._last_notified_fingerprints = {}
            return

        if state_key == self._last_notified_state and not recovered_from_deletion:
            return

        prior_notified = self._last_notified_fingerprints
        self._last_notified_state = state_key
        self._last_notified_fingerprints = dict(probed)

        changed_paths: List[str] = []
        saw_deleted = False
        saw_recreated = False
        for target in self._targets:
            key = _norm_key(target)
            cur_fp = probed[key]
            loaded_fp = self._loaded_fingerprints.get(key)
            prior_fp = prior_notified.get(key) or loaded_fp
            if (
                loaded_fp is None
                or cur_fp.content_key() != loaded_fp.content_key()
                or (prior_fp is not None and (not prior_fp.exists) and cur_fp.exists)
            ):
                changed_paths.append(str(target))
                if prior_fp is not None and prior_fp.exists and not cur_fp.exists:
                    saw_deleted = True
                elif (prior_fp is None or not prior_fp.exists) and cur_fp.exists:
                    saw_recreated = True

        if saw_recreated:
            change_kind = "recreated"
        elif saw_deleted:
            change_kind = "deleted"
        else:
            change_kind = "modified"

        self.source_changed.emit(change_kind, changed_paths)
