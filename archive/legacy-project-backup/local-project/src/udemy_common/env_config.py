"""
udemy_common/env_config.py — Explicit .env loading and safe Telegram credential validation
==========================================================================================

Replaces CWD-dependent ``load_dotenv()`` calls and import-time ``int(...)`` crashes on
placeholder credentials with explicit path resolution, deterministic precedence
(``OS Env > DPAPI Protected Store > Explicit .env``), and lazy validation at point of use.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from udemy_common.logging_utils import redact_sensitive_text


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

_PROTECTED_STORE_ERROR_MESSAGES: dict[str, str] = {
    "protected_store_corrupt": (
        "DPAPI protected credential store is corrupt or cannot be decrypted for the current "
        "Windows user. Re-save credentials or configure TELEGRAM_API_ID and TELEGRAM_API_HASH "
        "via environment variables."
    ),
    "protected_store_unsupported": (
        "DPAPI protected credential store uses an unsupported format or schema version. "
        "Update the store or configure TELEGRAM_API_ID and TELEGRAM_API_HASH via environment variables."
    ),
    "protected_store_invalid": (
        "DPAPI protected credential store contains an invalid schema or malformed credentials. "
        "Re-save valid credentials or configure TELEGRAM_API_ID and TELEGRAM_API_HASH via environment variables."
    ),
    "protected_store_unavailable": (
        "Windows DPAPI protection is unavailable on this platform or session, so stored credentials "
        "cannot be decrypted. Configure TELEGRAM_API_ID and TELEGRAM_API_HASH via environment variables."
    ),
    "protected_store_error": (
        "DPAPI protected credential store could not be loaded safely. Re-save credentials or "
        "configure TELEGRAM_API_ID and TELEGRAM_API_HASH via environment variables."
    ),
}

_ENV_TRACKER_LOCK = threading.RLock()
_ENV_INJECTED_VALUES: Dict[str, Tuple[Optional[str], str]] = {}


class TelegramConfigurationError(RuntimeError):
    """Raised when Telegram credentials are missing, placeholder, or invalid at point of use."""


@dataclass(frozen=True)
class ResolvedTelegramCredentials:
    """
    Deterministic Telegram API credential resolution result across:
    OS Environment (1) > DPAPI Protected Store (2) > Explicit .env (3).
    """

    api_id: int
    api_hash: str
    api_id_error: Optional[str]
    api_hash_error: Optional[str]
    source: str
    credential_store_status: str
    credential_store_error: Optional[str] = None

    def __repr__(self) -> str:
        return (
            "ResolvedTelegramCredentials(api_id=[REDACTED], api_hash=[REDACTED], "
            f"api_id_error={self.api_id_error!r}, api_hash_error={self.api_hash_error!r}, "
            f"source={self.source!r}, credential_store_status={self.credential_store_status!r})"
        )

    def __str__(self) -> str:
        return self.__repr__()


def read_env_file_values(env_file: Optional[Path]) -> Dict[str, str]:
    """
    Read key/value pairs from an explicit ``.env`` file path without mutating ``os.environ``.

    Returns an empty dictionary if ``env_file`` is None, missing, unreadable, or if
    ``python-dotenv`` is unavailable. Never prints or logs file contents.
    """
    if env_file is None:
        return {}
    target = Path(env_file)
    if not target.is_file():
        return {}

    try:
        from dotenv import dotenv_values
    except ImportError:
        return {}

    try:
        parsed = dotenv_values(dotenv_path=target)
    except OSError:
        return {}

    result: Dict[str, str] = {}
    for key, val in parsed.items():
        if key is None:
            continue
        result[str(key)] = "" if val is None else str(val)
    return result


def _prune_stale_env_tracking_locked() -> None:
    for tracked_key in list(_ENV_INJECTED_VALUES.keys()):
        if tracked_key not in os.environ:
            _ENV_INJECTED_VALUES.pop(tracked_key, None)


def clear_env_injection_tracking() -> None:
    """Clear internal tracking of values injected into ``os.environ`` by ``load_env_explicit``."""
    with _ENV_TRACKER_LOCK:
        _ENV_INJECTED_VALUES.clear()


def capture_original_os_env(environ: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """
    Snapshot OS environment variables excluding values that were injected into ``os.environ``
    by previous ``load_env_explicit()`` calls.

    When an explicit custom ``environ`` mapping (other than ``os.environ``) is supplied,
    returns a direct stringified copy without filtering.
    """
    if environ is not None and environ is not os.environ:
        return {str(k): str(v) for k, v in environ.items()}

    with _ENV_TRACKER_LOCK:
        _prune_stale_env_tracking_locked()
        snapshot: Dict[str, str] = {}
        for key, value in os.environ.items():
            tracked = _ENV_INJECTED_VALUES.get(key)
            if tracked is not None and tracked[0] == value:
                continue
            snapshot[key] = value
        return snapshot


def load_env_explicit(env_file: Path, *, override: bool = False) -> bool:
    """
    Load environment variables from an explicit ``.env`` file path without relying on CWD.

    Process environment variables always take precedence unless ``override=True``.
    Records which keys were newly injected (or overridden) by `.env` so subsequent
    credential resolution never confuses `.env` injection with original OS env values.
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

    resolved_target = str(target.resolve())
    file_entries = read_env_file_values(target)
    with _ENV_TRACKER_LOCK:
        _prune_stale_env_tracking_locked()
        pre_existing = {key: (key in os.environ) for key in file_entries}
        loaded = bool(load_dotenv(dotenv_path=target, override=override))
        if loaded:
            for key in file_entries:
                if key in os.environ and (not pre_existing.get(key, False) or override):
                    _ENV_INJECTED_VALUES[key] = (os.environ.get(key), resolved_target)
        return loaded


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
        if id_reason in _PROTECTED_STORE_ERROR_MESSAGES:
            raise TelegramConfigurationError(_PROTECTED_STORE_ERROR_MESSAGES[id_reason])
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
        if hash_reason in _PROTECTED_STORE_ERROR_MESSAGES:
            raise TelegramConfigurationError(_PROTECTED_STORE_ERROR_MESSAGES[hash_reason])
        if hash_reason == "placeholder":
            raise TelegramConfigurationError(
                f"TELEGRAM_API_HASH is still set to a placeholder value. {guidance}"
            )
        raise TelegramConfigurationError(
            f"TELEGRAM_API_HASH is not configured. {guidance}"
        )

    cleaned_hash = api_hash.strip()
    if not cleaned_hash or any(ch.isspace() for ch in cleaned_hash):
        if api_hash_error in _PROTECTED_STORE_ERROR_MESSAGES:
            raise TelegramConfigurationError(_PROTECTED_STORE_ERROR_MESSAGES[api_hash_error])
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


def _inspect_protected_store(
    *,
    credential_store: Any = None,
    credentials_file: Optional[Path] = None,
) -> tuple[str, Optional[Any], Optional[str]]:
    """
    Non-destructively inspect the DPAPI credential store without mutating disk or
    crashing imports. Propagates programming errors while catching expected
    I/O and ``CredentialProtectionError`` states cleanly.
    """
    from udemy_common.credential_store import (
        CredentialProtectionError,
        CredentialStore,
        CredentialStoreStatus,
    )

    if credential_store is None and credentials_file is None:
        return CredentialStoreStatus.MISSING.value, None, None

    target_store = (
        credential_store
        if credential_store is not None
        else CredentialStore(store_path=Path(credentials_file))
    )

    try:
        result = target_store.inspect_status()
    except CredentialProtectionError as exc:
        err_status = (exc.status or CredentialStoreStatus.CORRUPT).value
        return err_status, None, redact_sensitive_text(str(exc)) or "Protected credential store error."
    except OSError as exc:
        return CredentialStoreStatus.CORRUPT.value, None, (
            f"Could not access protected credential store: {redact_sensitive_text(str(exc))}"
        )

    status_val = result.status.value
    err_msg = redact_sensitive_text(result.error_message) if result.error_message else None
    return status_val, result.credentials, err_msg


def _resolve_dpapi_credentials_pair(
    creds: Any,
) -> Tuple[int, Optional[str], str, Optional[str]]:
    raw_id = getattr(creds, "api_id", None) if creds is not None else None
    raw_hash = getattr(creds, "api_hash", None) if creds is not None else None

    if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
        api_id, api_id_error = 0, "missing"
    elif isinstance(raw_id, bool):
        api_id, api_id_error = 0, "invalid"
    elif isinstance(raw_id, int):
        api_id, api_id_error = (raw_id, None) if raw_id > 0 else (0, "invalid")
    else:
        api_id, api_id_error = parse_telegram_api_id(str(raw_id))

    if isinstance(raw_hash, str) and raw_hash.strip():
        api_hash, api_hash_error = parse_telegram_api_hash(raw_hash)
    elif raw_hash is None or (isinstance(raw_hash, str) and not raw_hash.strip()):
        api_hash, api_hash_error = "", "missing"
    else:
        api_hash, api_hash_error = "", "invalid"

    return api_id, api_id_error, api_hash, api_hash_error


def resolve_telegram_credentials(
    *,
    os_environ: Optional[Mapping[str, str]] = None,
    credential_store: Any = None,
    credentials_file: Optional[Path] = None,
    env_file: Optional[Path] = None,
) -> ResolvedTelegramCredentials:
    """
    Resolve Telegram API credentials deterministically without cross-source mixing
    or silent downgrading of broken higher-priority sources:

    1. Original OS environment variables (``TELEGRAM_API_ID``, ``TELEGRAM_API_HASH``).
       Values previously injected into ``os.environ`` by ``load_env_explicit()`` are
       excluded cleanly so ``.env`` cannot masquerade as original OS environment.
    2. Valid DPAPI-protected store (``credentials.dpapi``).
    3. Explicit ``.env`` file (non-mutating read via ``read_env_file_values``).

    If a tier supplies only one credential field (partial configuration), the missing
    field remains ``"missing"`` and is never silently pulled from a lower tier.
    If ``credentials.dpapi`` exists on disk in a corrupt, unsupported, invalid, or
    DPAPI-unavailable state and no OS env override is active, imports succeed safely
    with ``source="dpapi_error"`` and secret-free store error diagnostics rather than
    silently falling back to stale ``.env`` values.
    """
    env_map = (
        capture_original_os_env()
        if (os_environ is None or os_environ is os.environ)
        else {str(k): str(v) for k, v in os_environ.items()}
    )

    raw_os_id = env_map.get("TELEGRAM_API_ID")
    raw_os_hash = env_map.get("TELEGRAM_API_HASH")
    has_os_id = raw_os_id is not None and str(raw_os_id).strip() != ""
    has_os_hash = raw_os_hash is not None and str(raw_os_hash).strip() != ""

    store_status, store_creds, store_error = _inspect_protected_store(
        credential_store=credential_store,
        credentials_file=credentials_file,
    )

    # 1. Tier 1: Original OS environment (usable even if DPAPI store is corrupt).
    if has_os_id or has_os_hash:
        api_id, api_id_error = parse_telegram_api_id(raw_os_id if has_os_id else None)
        api_hash, api_hash_error = parse_telegram_api_hash(raw_os_hash if has_os_hash else None)
        return ResolvedTelegramCredentials(
            api_id=api_id,
            api_hash=api_hash,
            api_id_error=api_id_error,
            api_hash_error=api_hash_error,
            source="os_env",
            credential_store_status=store_status,
            credential_store_error=store_error,
        )

    # 2. Tier 2: DPAPI credential store (takes precedence over explicit .env).
    if store_status == "valid" and store_creds is not None:
        api_id, api_id_error, api_hash, api_hash_error = _resolve_dpapi_credentials_pair(store_creds)
        return ResolvedTelegramCredentials(
            api_id=api_id,
            api_hash=api_hash,
            api_id_error=api_id_error,
            api_hash_error=api_hash_error,
            source="dpapi",
            credential_store_status=store_status,
            credential_store_error=store_error,
        )

    store_error_map = {
        "corrupt": "protected_store_corrupt",
        "unsupported_version": "protected_store_unsupported",
        "invalid_schema": "protected_store_invalid",
        "backend_unavailable": "protected_store_unavailable",
    }
    if store_status in store_error_map:
        err_kind = store_error_map[store_status]
        return ResolvedTelegramCredentials(
            api_id=0,
            api_hash="",
            api_id_error=err_kind,
            api_hash_error=err_kind,
            source="dpapi_error",
            credential_store_status=store_status,
            credential_store_error=store_error or _PROTECTED_STORE_ERROR_MESSAGES[err_kind],
        )

    # 3. Tier 3: Explicit .env fallback (used only when DPAPI store is absent).
    dot_values = read_env_file_values(env_file)
    raw_dot_id = dot_values.get("TELEGRAM_API_ID")
    raw_dot_hash = dot_values.get("TELEGRAM_API_HASH")
    has_dot_id = raw_dot_id is not None and raw_dot_id.strip() != ""
    has_dot_hash = raw_dot_hash is not None and raw_dot_hash.strip() != ""

    if has_dot_id or has_dot_hash:
        api_id, api_id_error = parse_telegram_api_id(raw_dot_id if has_dot_id else None)
        api_hash, api_hash_error = parse_telegram_api_hash(raw_dot_hash if has_dot_hash else None)
        return ResolvedTelegramCredentials(
            api_id=api_id,
            api_hash=api_hash,
            api_id_error=api_id_error,
            api_hash_error=api_hash_error,
            source="env_file",
            credential_store_status=store_status,
            credential_store_error=store_error,
        )

    # 4. Neither OS env, DPAPI store, nor .env configured Telegram credentials.
    return ResolvedTelegramCredentials(
        api_id=0,
        api_hash="",
        api_id_error="missing",
        api_hash_error="missing",
        source="none",
        credential_store_status=store_status,
        credential_store_error=store_error,
    )
