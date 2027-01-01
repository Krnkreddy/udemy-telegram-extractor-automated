"""
Load the Telegram API ID and hash. They are only read, never stored or changed.

The rules are those of ``telegram_credentials.py``, which the existing scripts use. Sources, in this order:

1. Environment variables.
2. The ``.env`` file in the root of the repository. Git ignores it; see ``.env.example``.

``TG_API_ID`` and ``TG_API_HASH`` are read first, then ``TELEGRAM_API_ID`` and ``TELEGRAM_API_HASH``. Both
values come from the same source: if the environment sets either of them, ``.env`` is not used. Errors
never contain a value.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from udemy_app.errors import CredentialsError

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

_ID_NAMES = ("TG_API_ID", "TELEGRAM_API_ID")
_HASH_NAMES = ("TG_API_HASH", "TELEGRAM_API_HASH")
_HELP = "Set TG_API_ID and TG_API_HASH in the environment or in the .env file (see .env.example)."


@dataclass(frozen=True)
class Credentials:
    api_id: int = field(repr=False)
    api_hash: str = field(repr=False)


def load_credentials(environ: Mapping[str, str] | None = None, env_file: Path | None = None) -> Credentials:
    values: Mapping[str, str | None] = os.environ if environ is None else environ
    if not (_first(values, _ID_NAMES) or _first(values, _HASH_NAMES)):
        values = _read_env_file(ENV_FILE if env_file is None else env_file)
    api_id = _first(values, _ID_NAMES)
    api_hash = _first(values, _HASH_NAMES)

    missing = [names[0] for names, value in ((_ID_NAMES, api_id), (_HASH_NAMES, api_hash)) if not value]
    if missing:
        raise CredentialsError(f"Not configured: {' and '.join(missing)}. {_HELP}")
    if not re.fullmatch(r"[0-9]{1,10}", api_id) or int(api_id) == 0:
        raise CredentialsError(f"TG_API_ID is invalid: it must be a positive whole number. {_HELP}")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
        raise CredentialsError(f"TG_API_HASH is invalid: it must be 32 hexadecimal characters. {_HELP}")
    return Credentials(int(api_id), api_hash)


def _first(values: Mapping[str, str | None], names: tuple[str, ...]) -> str:
    return next((text for name in names if (text := (values.get(name) or "").strip())), "")


def _read_env_file(path: Path) -> Mapping[str, str | None]:
    """Read the file without changing ``os.environ``."""
    if not path.is_file():
        return {}
    try:
        from dotenv import dotenv_values
    except ImportError:
        raise CredentialsError(
            "A .env file exists, but python-dotenv is not installed. Run: pip install -r requirements-app.txt"
        ) from None
    try:
        # utf-8-sig also accepts files saved with a byte order mark on Windows.
        return dotenv_values(path, interpolate=False, encoding="utf-8-sig")
    except (OSError, UnicodeError):  # a decoding error would carry the content of the file
        raise CredentialsError("The .env file cannot be read as UTF-8 text.") from None
