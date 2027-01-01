"""A lock between processes. The system releases it when the process ends, even after a crash."""

import errno
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from udemy_app.errors import AlreadyCollecting

COLLECTING = "Links are already being collected. Wait until that is finished."

if os.name == "nt":
    import msvcrt

    _TAKEN = (errno.EACCES,)

    def _lock(handle: int) -> None:
        msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
else:
    import fcntl

    _TAKEN = (errno.EAGAIN, errno.EWOULDBLOCK)

    def _lock(handle: int) -> None:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def only_one(path: Path, message: str = COLLECTING) -> Iterator[None]:
    """
    Hold the lock, or raise ``AlreadyCollecting`` at once. The empty file stays: only the lock counts.

    ``message`` is the text of that error. Any other problem, such as a missing permission or a disk without
    locks, stays an ``OSError``: it does not mean that somebody else holds the lock.
    """
    handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            _lock(handle)
        except OSError as error:
            if error.errno not in _TAKEN:
                raise
            raise AlreadyCollecting(message) from None
        yield
    finally:
        os.close(handle)  # this also releases the lock
