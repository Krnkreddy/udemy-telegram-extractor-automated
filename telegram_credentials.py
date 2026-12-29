"""
Load the Telegram API ID and hash from local configuration.

Sources, in this order:

1. Environment variables, for example set by GitHub Actions.
2. The ``.env`` file next to this module. Git ignores it; see ``.env.example``.

``TG_API_ID`` and ``TG_API_HASH`` are read first, then ``TELEGRAM_API_ID`` and
``TELEGRAM_API_HASH``. Both values come from the same source: if the environment
sets either of them, ``.env`` is not used. Errors never contain a value.
"""

import os
import re
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent / ".env"

_ID_NAMES = ("TG_API_ID", "TELEGRAM_API_ID")
_HASH_NAMES = ("TG_API_HASH", "TELEGRAM_API_HASH")
_HELP = "Set TG_API_ID and TG_API_HASH in the environment or in the .env file (see .env.example)."


class TelegramConfigurationError(RuntimeError):
    """The Telegram API credentials are missing or invalid. Never contains a value."""


def load_telegram_credentials(environ=None, env_file=None):
    """Return ``(api_id, api_hash)`` or raise ``TelegramConfigurationError``."""
    values = os.environ if environ is None else environ
    if not (_first(values, _ID_NAMES) or _first(values, _HASH_NAMES)):
        values = _read_env_file(ENV_FILE if env_file is None else Path(env_file))

    api_id = _first(values, _ID_NAMES)
    api_hash = _first(values, _HASH_NAMES)

    missing = [names[0] for names, value in ((_ID_NAMES, api_id), (_HASH_NAMES, api_hash)) if not value]
    if missing:
        raise TelegramConfigurationError(f"{' and '.join(missing)} not configured. {_HELP}")
    if not re.fullmatch(r"[0-9]{1,10}", api_id) or int(api_id) == 0:
        raise TelegramConfigurationError(f"TG_API_ID is invalid: it must be a positive whole number. {_HELP}")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
        raise TelegramConfigurationError(
            f"TG_API_HASH is invalid: it must be 32 hexadecimal characters. {_HELP}"
        )
    return int(api_id), api_hash


def _first(values, names):
    """The first non-empty value. GitHub Actions passes an unset secret as an empty text."""
    for name in names:
        value = (values.get(name) or "").strip()
        if value:
            return value
    return ""


def _read_env_file(path):
    """Read ``path`` without changing ``os.environ``."""
    if not path.is_file():
        return {}
    try:
        from dotenv import dotenv_values
    except ImportError:
        raise TelegramConfigurationError(
            "A .env file exists, but python-dotenv is not installed. Run: pip install -r requirements.txt"
        ) from None
    try:
        # utf-8-sig also accepts files saved with a byte order mark on Windows.
        return dotenv_values(path, interpolate=False, encoding="utf-8-sig")
    except (OSError, UnicodeError):  # a decoding error would carry the file's content
        raise TelegramConfigurationError("The .env file cannot be read as UTF-8 text.") from None
