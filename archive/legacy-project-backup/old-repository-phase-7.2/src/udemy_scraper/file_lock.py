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

    If another process already holds the lock, returns False.

    Args:
        lock_file: Override the lock file path (used in tests).

    Returns:
        True if the lock was acquired, False if another instance is running.
    """
    global _lock_handle
    path = lock_file or LOCK_FILE

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _lock_handle = open(path, "w")

        if sys.platform == "win32":
            # Windows: use msvcrt for file locking.
            import msvcrt
            msvcrt.locking(_lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            # Linux / macOS: use fcntl for file locking.
            import fcntl
            fcntl.flock(_lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

        # Write our PID so it's easy to identify which process holds the lock.
        _lock_handle.write(str(os.getpid()))
        _lock_handle.flush()
        return True

    except (IOError, OSError):
        # Could not acquire the lock — another instance is running.
        if _lock_handle:
            try:
                _lock_handle.close()
            except OSError:
                pass
            _lock_handle = None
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

    if _lock_handle:
        try:
            _lock_handle.close()
        except OSError:
            pass
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        _lock_handle = None
