"""
The saved Telegram sign-in: one file, encrypted by Windows for the current Windows user (DPAPI).

It holds the session of Telethon and the access values of the configured channels. Telegram gives these values
to one sign-in only, so they are useless without it and belong in the same file. Nothing of it is ever written
without encryption: where Windows cannot encrypt, saving is refused.

The session is saved just before Telegram is asked to sign the user in, marked as unfinished. If the program is
killed in that moment, the session is still known and can be ended.

DPAPI protects the file from other Windows users and on other computers. It does not protect it from programs
that run as the same Windows user.
"""

import ctypes
import json
import os
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, TypeVar

from udemy_app.errors import DataDirectoryError, ProtectionUnavailable, SessionFileError, SessionUnreadable
from udemy_app.paths import create_folder

HEADER = b"UdemyTelegram session 1\n"
LARGEST_FILE = 1_000_000  # bytes; a real one has about one thousand
UNFINISHED = "unfinished-"
TRIES = 5  # a virus scanner can hold a new file for a moment
PAUSE = 0.2  # seconds between them

_UNREADABLE = (
    "The saved sign-in cannot be decrypted. It is damaged, or it belongs to another Windows user or computer."
    " It was not changed. To remove it, run: logout --local-only"
)
INTERRUPTED = (
    "An earlier sign-in was interrupted, and Telegram may have signed you in. Run logout first to end it, then login."
)
Result = TypeVar("Result")


class Protection(Protocol):
    """Both functions raise ``ProtectionUnavailable`` if the system cannot do this at all."""

    def encrypt(self, data: bytes) -> bytes: ...

    def decrypt(self, data: bytes) -> bytes:
        """Raises ``SessionUnreadable`` if the data is damaged or belongs to somebody else."""


@dataclass(frozen=True)
class SavedSession:
    session: str = field(repr=False)  # the text of Telethon's StringSession
    access: Mapping[int, int] = field(default_factory=dict, repr=False)  # number of the channel: access value
    unfinished: bool = False  # it is not known if Telegram signed the user in


class SessionStore:
    """Only one process may use it at a time: hold the lock of the application."""

    def __init__(self, path: Path, protection: Protection | None = None) -> None:
        self.path = path
        self._protection = protection or Dpapi()

    def check(self) -> None:
        """Make sure that a sign-in could be saved now. Call it before the user signs in."""
        if self._protection.decrypt(self._protection.encrypt(HEADER)) != HEADER:
            raise ProtectionUnavailable("The encryption of Windows does not work, so a sign-in cannot be saved.")
        self._prepare_folder()
        self._remove(self._write(HEADER))

    def exists(self) -> bool:
        self._refuse_links()
        return self._file("read", self.path.exists)

    def load(self) -> SavedSession | None:
        """The saved sign-in, or None if there is none."""
        if not self.exists():
            return None
        data = self._file("read", self._read)
        if not data.startswith(HEADER) or len(data) > LARGEST_FILE:
            raise SessionUnreadable(_UNREADABLE)
        return _unpack(self._protection.decrypt(data[len(HEADER):]))

    def save(self, saved: SavedSession) -> None:
        """Replace the file completely or not at all. The new content is read back before that."""
        self._replace(saved)

    def save_unfinished(self, session: str) -> None:
        """Call it before Telegram is asked to sign the user in. ``save`` or ``delete`` must follow."""
        self._replace(SavedSession(session, unfinished=True))

    def _replace(self, saved: SavedSession) -> None:
        self._prepare_folder()
        content = {"session": saved.session, "access": {str(number): value for number, value in saved.access.items()}}
        if saved.unfinished:
            content["unfinished"] = True
        unfinished = self._write(HEADER + self._protection.encrypt(json.dumps(content).encode()))
        try:
            written = self._file("read", unfinished.read_bytes)
            if _unpack(self._protection.decrypt(written[len(HEADER):])) != saved:
                raise SessionFileError("The sign-in was not written correctly. Nothing was saved.")
            self._file("write", lambda: os.replace(unfinished, self.path))
        finally:
            self._remove(unfinished)

    def delete(self) -> bool:
        """Delete the file and the rests of interrupted writes. Returns whether there was a sign-in."""
        self._refuse_links()
        existed = self.exists()
        self._file("delete", lambda: self.path.unlink(missing_ok=True))
        self._remove_rests()
        return existed

    def _prepare_folder(self) -> None:
        self._refuse_links()
        try:
            create_folder(self.path.parent)  # only for this user, if the system supports that for new folders
        except DataDirectoryError:
            raise SessionFileError("The folder of the sign-in cannot be created.") from None
        if os.name != "nt":
            self._file("write", lambda: self.path.parent.chmod(0o700))
        self._remove_rests()

    def _refuse_links(self) -> None:
        """A link could lead the sign-in to another place, such as a synchronized folder."""
        for path in (self.path.parent, self.path):
            expected = path.parent.resolve() / path.name
            if os.path.normcase(path.resolve()) != os.path.normcase(expected):
                raise SessionFileError("The file or the folder of the sign-in is a link. It was not used.")

    def _read(self) -> bytes:
        with self.path.open("rb") as file:
            return file.read(LARGEST_FILE + 1)

    def _write(self, data: bytes) -> Path:
        """A new file in the same folder, readable only for this user and completely on the disk."""
        def write() -> Path:
            handle, name = tempfile.mkstemp(prefix=UNFINISHED, dir=self.path.parent)
            try:
                with os.fdopen(handle, "wb") as file:
                    file.write(data)
                    file.flush()
                    os.fsync(file.fileno())
            except BaseException:
                self._remove(Path(name))
                raise
            return Path(name)

        return self._file("write", write)

    def _remove_rests(self) -> None:
        for file in self.path.parent.glob(f"{UNFINISHED}*"):
            self._remove(file)

    def _remove(self, file: Path) -> None:
        """These files are encrypted too. One that cannot be deleted now is deleted next time."""
        try:
            self._file("delete", lambda: file.unlink(missing_ok=True))
        except SessionFileError:
            pass

    @staticmethod
    def _file(action: str, work: Callable[[], Result]) -> Result:
        for left in reversed(range(TRIES)):
            try:
                return work()
            except PermissionError as error:
                problem = type(error).__name__
                if left and os.name == "nt":
                    time.sleep(PAUSE)
                    continue
                break
            except OSError as error:
                problem = type(error).__name__
                break
        raise SessionFileError(f"The file of the sign-in cannot be used ({action}: {problem}).")


def _unpack(data: bytes) -> SavedSession:
    try:
        content = json.loads(data)
        session = content["session"]
        access = {int(number): value for number, value in content["access"].items()}
        unfinished = content.get("unfinished", False)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SessionUnreadable(_UNREADABLE) from None
    if not isinstance(session, str) or not session or any(type(value) is not int for value in access.values()):
        raise SessionUnreadable(_UNREADABLE)
    if type(unfinished) is not bool:
        raise SessionUnreadable(_UNREADABLE)
    return SavedSession(session, access, unfinished)


class Dpapi:
    """The encryption of Windows for the current user. https://learn.microsoft.com/windows/win32/api/dpapi/"""

    _NO_WINDOW = 0x1  # CRYPTPROTECT_UI_FORBIDDEN

    def encrypt(self, data: bytes) -> bytes:
        encrypted = self._call("CryptProtectData", data)
        if encrypted is None:
            raise ProtectionUnavailable("Windows could not encrypt the sign-in, so it was not saved.")
        return encrypted

    def decrypt(self, data: bytes) -> bytes:
        decrypted = self._call("CryptUnprotectData", data)
        if decrypted is None:
            raise SessionUnreadable(_UNREADABLE)
        return decrypted

    def _call(self, name: str, data: bytes) -> bytes | None:
        if sys.platform != "win32":
            raise ProtectionUnavailable(
                "A Telegram sign-in is saved only with the encryption of Windows (DPAPI), which this system does not"
                " have. It is never saved without encryption."
            )
        from ctypes import wintypes

        class Blob(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

        function = getattr(ctypes.WinDLL("crypt32"), name)
        blob = ctypes.POINTER(Blob)
        function.argtypes = (
            blob, ctypes.c_void_p, blob, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, blob,
        )
        function.restype = wintypes.BOOL
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes, free.restype = (ctypes.c_void_p,), ctypes.c_void_p

        buffer = ctypes.create_string_buffer(data, len(data) or 1)
        given, purpose, result = Blob(len(data), ctypes.addressof(buffer)), self._purpose(Blob), Blob()
        try:
            if not function(given, None, purpose[0], None, None, self._NO_WINDOW, result):
                return None
            try:
                return ctypes.string_at(result.data, result.size)
            finally:
                ctypes.memset(result.data, 0, result.size)
                free(result.data)
        finally:
            ctypes.memset(buffer, 0, len(buffer))

    @staticmethod
    def _purpose(blob: type) -> tuple[ctypes.Structure, object]:
        """Not a secret. It only prevents that data for another purpose is accepted here by mistake."""
        text = ctypes.create_string_buffer(HEADER, len(HEADER))
        return blob(len(HEADER), ctypes.addressof(text)), text
