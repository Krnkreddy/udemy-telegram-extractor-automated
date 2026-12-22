"""
udemy_common/env_config.py — Explicit .env loading and safe Telegram credential validation
==========================================================================================

Replaces CWD-dependent ``load_dotenv()`` calls and import-time ``int(...)`` crashes on
placeholder credentials with explicit path resolution and lazy validation at point of use.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional, Tuple


_PLACEHOLDER_VALUES: frozenset[str] = frozenset(
    {
        "",
        "0",
        "none",
        "null",
        "your_telegram_api_id_here",
        "your_telegram_api_hash_here",
        "your_api_id_here",
        "your_api_hash_here",
        "placeholder",
        "changeme",
    }
)
_PLACEHOLDER_PREFIXES: tuple[str, ...] = ("your_", "placeholder_", "example_")


class TelegramConfigurationError(RuntimeError):
    """Raised when Telegram credentials are missing, placeholder, or invalid at point of use."""


def load_env_explicit(env_file: Path, *, override: bool = False) -> bool:
    """
    Load environment variables from an explicit ``.env`` file path without relying on CWD.

    Process environment variables always take precedence unless ``override=True``.
    Never prints or logs file contents. Returns ``True`` if ``env_file`` existed and
    was processed, ``False`` otherwise.
    """
    target = Path(env_file)
    if not target.is_file():
        return False

    try:
        from dotenv import load_dotenv
    except ImportError:
        return False

    return bool(load_dotenv(dotenv_path=target, override=override))


def _is_placeholder_text(raw: str) -> bool:
    norm = raw.strip().strip("'\"").lower()
    if norm in _PLACEHOLDER_VALUES:
        return True
    return norm.startswith(_PLACEHOLDER_PREFIXES)


def parse_telegram_api_id(raw_value: Optional[str]) -> Tuple[int, Optional[str]]:
    """
    Safely parse ``TELEGRAM_API_ID`` at import/config time without crashing.

    Returns ``(api_id_int, error_kind)`` where ``error_kind`` is ``None`` for valid
    positive integers, or one of ``"missing"``, ``"placeholder"``, or ``"invalid"``.
    """
    if raw_value is None:
        return 0, "missing"
    cleaned = str(raw_value).strip()
    if not cleaned:
        return 0, "missing"
    if _is_placeholder_text(cleaned):
        return 0, "placeholder"
    if cleaned.isdigit():
        val = int(cleaned)
        if val > 0:
            return val, None
        return 0, "invalid"
    return 0, "invalid"


def parse_telegram_api_hash(raw_value: Optional[str]) -> Tuple[str, Optional[str]]:
    """
    Safely parse ``TELEGRAM_API_HASH`` at import/config time.

    Returns ``(api_hash_str, error_kind)`` where ``error_kind`` is ``None`` for configured
    non-placeholder values, or ``"missing"`` / ``"placeholder"``.
    """
    if raw_value is None:
        return "", "missing"
    cleaned = str(raw_value).strip()
    if not cleaned:
        return "", "missing"
    if _is_placeholder_text(cleaned):
        return "", "placeholder"
    return cleaned, None


def validate_telegram_credentials(
    api_id: Any,
    api_hash: Any,
    *,
    api_id_error: Optional[str] = None,
    api_hash_error: Optional[str] = None,
    env_file: Optional[Path] = None,
) -> Tuple[int, str]:
    """
    Validate Telegram API credentials strictly at the point of Telegram usage.

    Never echoes actual credential values, raw API IDs, or hashes in raised exceptions.
    """
    hint_target = f"'{env_file}'" if env_file is not None else "your .env configuration file"
    guidance = (
        f"Obtain credentials at https://my.telegram.org/auth and configure "
        f"TELEGRAM_API_ID and TELEGRAM_API_HASH in environment variables or {hint_target} "
        f"(see .env.example)."
    )

    valid_id: int = 0
    id_reason: Optional[str] = None

    if isinstance(api_id, bool):
        id_reason = "invalid"
    elif isinstance(api_id, int):
        if api_id > 0:
            valid_id = api_id
        elif api_id < 0:
            id_reason = "invalid"
        else:
            id_reason = api_id_error or "missing"
    elif isinstance(api_id, str):
        parsed, err = parse_telegram_api_id(api_id)
        if parsed > 0:
            valid_id = parsed
        else:
            id_reason = err or "invalid"
    else:
        id_reason = api_id_error or ("missing" if api_id is None else "invalid")

    if valid_id <= 0:
        if id_reason == "placeholder":
            raise TelegramConfigurationError(
                f"TELEGRAM_API_ID is still set to a placeholder value. {guidance}"
            )
        if id_reason == "invalid":
            raise TelegramConfigurationError(
                f"TELEGRAM_API_ID is invalid (must be a positive integer). {guidance}"
            )
        raise TelegramConfigurationError(
            f"TELEGRAM_API_ID is not configured (must be a positive integer). {guidance}"
        )

    if not isinstance(api_hash, str):
        hash_reason = api_hash_error or ("missing" if api_hash is None else "invalid")
        if hash_reason == "placeholder":
            raise TelegramConfigurationError(
                f"TELEGRAM_API_HASH is still set to a placeholder value. {guidance}"
            )
        raise TelegramConfigurationError(
            f"TELEGRAM_API_HASH is not configured. {guidance}"
        )

    cleaned_hash = api_hash.strip()
    if not cleaned_hash or any(ch.isspace() for ch in cleaned_hash):
        if api_hash_error == "placeholder":
            raise TelegramConfigurationError(
                f"TELEGRAM_API_HASH is still set to a placeholder value. {guidance}"
            )
        raise TelegramConfigurationError(
            f"TELEGRAM_API_HASH is missing or malformed. {guidance}"
        )

    if _is_placeholder_text(cleaned_hash):
        raise TelegramConfigurationError(
            f"TELEGRAM_API_HASH is still set to a placeholder value. {guidance}"
        )

    return valid_id, cleaned_hash
