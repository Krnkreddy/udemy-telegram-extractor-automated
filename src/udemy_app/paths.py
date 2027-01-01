"""Where user data is stored. It is never inside a Git repository."""

import ctypes
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from udemy_app.errors import DataDirectoryError

APP_FOLDER = "UdemyTelegram"
OVERRIDE = "UDEMY_TELEGRAM_DATA_DIR"
DRIVE_REMOTE = 4  # from the Windows function GetDriveType


@dataclass(frozen=True)
class AppPaths:
    root: Path

    @property
    def database(self) -> Path:
        return self.root / "udemy_telegram.sqlite3"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def telegram_session(self) -> Path:
        return self.root / "telegram" / "session.dpapi"

    @property
    def exports(self) -> Path:
        return self.root / "exports"


def resolve_paths(
    override: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
    platform: str = sys.platform,
) -> AppPaths:
    """
    Find the data folder without creating it.

    Order: ``override``, the variable ``UDEMY_TELEGRAM_DATA_DIR``, then the default of
    the system. If none can be used, this fails: it never falls back to another folder.
    """
    environ = os.environ if environ is None else environ
    chosen = override or environ.get(OVERRIDE) or _default(environ, platform)
    text = str(chosen)
    if platform == "win32":
        _refuse_network(text)
    path = Path(text)
    if not path.is_absolute():
        raise DataDirectoryError("The data folder must be a full path, not a relative one.")
    path = path.resolve()
    if platform == "win32":
        _refuse_network(str(path))  # a link or a mapped drive can lead to a network folder
    home = Path.home().resolve()
    for folder in (path, *path.parents):
        # A home folder that is itself under version control is common and not a project.
        if folder != home and (folder / ".git").exists():
            raise DataDirectoryError("The data folder cannot be inside a Git repository.")
    return AppPaths(path)


def _refuse_network(text: str) -> None:
    """Windows accepts both slashes, also mixed. Device paths such as ``\\\\?\\`` are refused too."""
    root = PureWindowsPath(text).anchor
    if text.replace("/", "\\").startswith("\\\\") or _drive_type(root) == DRIVE_REMOTE:
        raise DataDirectoryError("The data folder cannot be on a network drive: SQLite needs a local disk.")


def _drive_type(root: str) -> int:
    """What Windows says about a drive such as ``Z:\\``. This reads the type and changes nothing."""
    return ctypes.windll.kernel32.GetDriveTypeW(root) if sys.platform == "win32" and root else 0


def _default(environ: Mapping[str, str], platform: str) -> Path:
    if platform == "win32":
        base = environ.get("LOCALAPPDATA")
        if not base:
            raise DataDirectoryError(f"LOCALAPPDATA is not set. Set {OVERRIDE} or use --data-dir.")
        return Path(base) / APP_FOLDER
    if platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_FOLDER
    return Path(environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_FOLDER


def create_folder(folder: Path) -> None:
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as error:
        raise DataDirectoryError(f"The data folder cannot be created ({type(error).__name__}).") from None
