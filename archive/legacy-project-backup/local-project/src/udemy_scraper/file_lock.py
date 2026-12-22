"""
file_lock.py — Cross-platform exclusive file locking
======================================================

**What this module does:**
    Prevents two instances of the extractor from running at the same
    time.  If two instances modified ``seen_messages.json`` and
    ``udemy_links.txt`` simultaneously, the files could be corrupted.

**Why it exists:**
    On Windows, it is easy to accidentally start two PowerShell windows
    or have a Task Scheduler run overlap with a manual run.

**How it works:**
    - Creates a ``.extractor.lock`` file in the project root.
    - Uses ``msvcrt.locking`` (Windows) or ``fcntl.flock`` (Linux/macOS)
      to acquire an exclusive lock on the file.
    - The second instance fails to acquire the lock and exits with
      an error message instead of corrupting state.

**Who uses it:**
    ``cli.py`` calls ``acquire_lock()`` at the start of ``main()``
    and ``release_lock()`` in the ``finally`` block.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

from udemy_scraper.config import LOCK_FILE


# Module-level variable to hold the lock file handle.
# This must stay open for the entire duration of the extraction
# to maintain the lock.
_lock_handle = None


def acquire_lock(lock_file: Optional[Path] = None) -> bool:
    """
    Acquire an exclusive lock file; return True on success.

    Opens the lock file without truncation, secures the OS-level exclusive
    byte lock before modifying any contents, and only then truncates and
    writes the current process ID. If another process already holds the lock,
    returns False without truncating or unlinking the active lock file.

    Args:
        lock_file: Override the lock file path (used in tests).

    Returns:
        True if the lock was acquired, False if another instance is running.
    """
    global _lock_handle
    path = lock_file or LOCK_FILE

    handle = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_CREAT | os.O_RDWR
        if hasattr(os, "O_NOINHERIT"):
            flags |= os.O_NOINHERIT
        fd = os.open(str(path), flags, 0o666)
        try:
            handle = os.fdopen(fd, "r+b", buffering=0)
        except Exception:
            os.close(fd)
            raise

        if sys.platform == "win32":
            # Windows: acquire non-blocking exclusive byte lock before touching contents.
            import msvcrt

            os.lseek(handle.fileno(), 0, os.SEEK_SET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            # Linux / macOS: acquire exclusive flock before touching contents.
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

        # Kernel lock secured; overwrite file cleanly with current PID.
        os.lseek(handle.fileno(), 0, os.SEEK_SET)
        handle.truncate(0)
        handle.write(str(os.getpid()).encode("ascii"))
        handle.flush()
        _lock_handle = handle
        return True

    except (IOError, OSError):
        # Could not acquire the lock — never modify or unlink another holder's file.
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass
        return False


def release_lock(lock_file: Optional[Path] = None) -> None:
    """
    Release the exclusive lock and remove the lock file.

    Safe to call even if the lock was never acquired.

    Args:
        lock_file: Override the lock file path (used in tests).
    """
    global _lock_handle
    path = lock_file or LOCK_FILE
    handle = _lock_handle
    _lock_handle = None

    if handle is None:
        return

    if sys.platform == "win32":
        try:
            import msvcrt

            os.lseek(handle.fileno(), 0, os.SEEK_SET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    else:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass
