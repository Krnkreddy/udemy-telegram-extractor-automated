"""
udemy_common/logging_utils.py — Lazy rotating logging with secret redaction
===========================================================================

Provides shared logging utilities designed to avoid import-time file creation,
prevent duplicate handlers across repeated initialization, rotate logs within
documented size bounds, fail safely on unwritable paths, and redact secrets and
sensitive Telegram authentication data from logs and tracebacks.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional, Sequence, TextIO


DEFAULT_LOG_MAX_BYTES: int = 5 * 1024 * 1024  # 5 MiB per file
DEFAULT_LOG_BACKUP_COUNT: int = 5  # Retain current file + up to 5 rotated backups (~30 MiB max)
DEFAULT_LOG_FORMAT: str = "%(asctime)s | %(levelname)s | %(message)s"

_SENSITIVE_ENV_KEYS: tuple[str, ...] = (
    "TELEGRAM_API_ID",
    "TELEGRAM_API_HASH",
    "TELEGRAM_BOT_TOKEN",
    "BOT_TOKEN",
    "TELETHON_SESSION",
    "SESSION_STRING",
    "TELEGRAM_PASSWORD",
    "TELEGRAM_PHONE",
    "TELEGRAM_2FA_PASSWORD",
)

_SAFE_PLACEHOLDERS: frozenset[str] = frozenset(
    {
        "",
        "0",
        "none",
        "null",
        "placeholder",
        "your_telegram_api_id_here",
        "your_telegram_api_hash_here",
    }
)

_BOT_TOKEN_RE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{25,}\b")
_KV_SECRET_RE = re.compile(
    r"(?i)\b("
    r"telegram_api_id|telegram_api_hash|telegram_bot_token|telegram_password|"
    r"telegram_phone|telegram_2fa_password|"
    r"api_id|api_hash|bot_token|session_string|telethon_session|auth_key|"
    r"login_code|phone_code|verification_code|auth_code|sms_code|otp_code|"
    r"passcode|otp|two_factor|2fa|2fa_code|"
    r"phone_number|phone|password|secret|token"
    r")\b(\s*[=:]\s*)(['\"]?)([^\s,;'\"]+)(\3)"
)
_OTP_CODE_RE = re.compile(r"(?i)\bcode\b(\s*[=:]\s*)(['\"]?)(\d{5,8})(\2)\b")
_JSON_SECRET_RE = re.compile(
    r'(?i)"('
    r'telegram_api_id|telegram_api_hash|telegram_bot_token|telegram_password|'
    r'telegram_phone|api_id|api_hash|bot_token|session_string|telethon_session|'
    r'auth_key|login_code|phone_code|verification_code|auth_code|sms_code|'
    r'otp_code|passcode|otp|phone_number|phone|password|secret|token'
    r')"\s*:\s*"([^"]*)"'
)
_INTL_PHONE_RE = re.compile(r"(?<!\w)\+\d(?:[\d \-()]{6,16})\d(?!\w)")

_CONFIG_LOCK = threading.RLock()


def redact_sensitive_text(text: str, extra_secrets: Sequence[str] = ()) -> str:
    """
    Scrub Telegram credentials, bot tokens, OTP/auth secrets, and phone numbers
    before log output or tracebacks reach console streams or disk files.
    """
    if not text:
        return text

    redacted = _BOT_TOKEN_RE.sub("[REDACTED_TOKEN]", text)
    redacted = _INTL_PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    redacted = _JSON_SECRET_RE.sub(r'"\1": "[REDACTED]"', redacted)
    redacted = _KV_SECRET_RE.sub(r"\1\2\3[REDACTED]\5", redacted)
    redacted = _OTP_CODE_RE.sub(r"code\1\2[REDACTED]\4", redacted)

    candidates: list[str] = []
    for key in _SENSITIVE_ENV_KEYS:
        val = os.environ.get(key, "").strip()
        if len(val) >= 5 and val.lower() not in _SAFE_PLACEHOLDERS:
            candidates.append(val)
    for extra in extra_secrets:
        val = (extra or "").strip()
        if len(val) >= 5 and val.lower() not in _SAFE_PLACEHOLDERS:
            candidates.append(val)

    for secret in sorted(set(candidates), key=len, reverse=True):
        if secret in redacted:
            redacted = redacted.replace(secret, "[REDACTED]")

    return redacted


class SecretRedactingFilter(logging.Filter):
    """Logging filter that scrubs sensitive values inside log messages before emission."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            scrubbed = redact_sensitive_text(rendered)
            if scrubbed != rendered:
                record.msg = scrubbed
                record.args = ()
        except Exception:
            record.msg = "[REDACTED LOG MESSAGE]"
            record.args = ()
        return True


class RedactingFormatter(logging.Formatter):
    """Formatter wrapper that ensures formatted messages and tracebacks are redacted."""

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_sensitive_text(formatted)


class LazyRotatingFileHandler(RotatingFileHandler):
    """
    Rotating file handler that creates parent directories lazily on first actual write
    and fails safely without raising unhandled exceptions or leaking secrets.
    """

    def __init__(
        self,
        filename: Path | str,
        *,
        max_bytes: int = DEFAULT_LOG_MAX_BYTES,
        backup_count: int = DEFAULT_LOG_BACKUP_COUNT,
        encoding: str = "utf-8",
    ) -> None:
        self._file_io_warned = False
        super().__init__(
            str(filename),
            mode="a",
            maxBytes=max(1, int(max_bytes)),
            backupCount=max(0, int(backup_count)),
            encoding=encoding,
            delay=True,
        )

    def _open(self) -> TextIO:
        target = Path(self.baseFilename)
        target.parent.mkdir(parents=True, exist_ok=True)
        return super()._open()

    def handleError(self, record: logging.LogRecord) -> None:
        if not self._file_io_warned:
            self._file_io_warned = True
            exc = sys.exc_info()[1]
            detail = redact_sensitive_text(str(exc)) if exc is not None else "write error"
            print(
                f"[WARN] File logging unavailable ({Path(self.baseFilename).name}): {detail}",
                file=sys.stderr,
            )

    def emit(self, record: logging.LogRecord) -> None:
        try:
            super().emit(record)
        except OSError as exc:
            if not self._file_io_warned:
                self._file_io_warned = True
                safe_err = redact_sensitive_text(str(exc))
                print(
                    f"[WARN] File logging unavailable ({Path(self.baseFilename).name}): {safe_err}",
                    file=sys.stderr,
                )


def _close_and_remove_handler(target_logger: logging.Logger, handler: logging.Handler) -> None:
    target_logger.removeHandler(handler)
    try:
        handler.close()
    except Exception:
        pass


def reset_managed_logger(logger_name: str) -> logging.Logger:
    """Close and detach all managed handlers on ``logger_name`` (useful in tests)."""
    with _CONFIG_LOCK:
        target_logger = logging.getLogger(logger_name)
        for handler in list(target_logger.handlers):
            if getattr(handler, "_udemy_managed_handler", None) is not None:
                _close_and_remove_handler(target_logger, handler)
        return target_logger


def configure_rotating_logger(
    logger_name: str,
    log_file: Optional[Path] = None,
    *,
    level: int = logging.INFO,
    log_format: str = DEFAULT_LOG_FORMAT,
    max_bytes: int = DEFAULT_LOG_MAX_BYTES,
    backup_count: int = DEFAULT_LOG_BACKUP_COUNT,
    attach_console: bool = True,
    attach_file: bool = True,
    propagate: bool = True,
) -> logging.Logger:
    """
    Configure or refresh a named logger idempotently without calling ``basicConfig()``.

    - Repeated calls with the same configuration never attach duplicate handlers.
    - Changing ``log_file``, ``max_bytes``, or ``backup_count`` replaces only the
      previous managed file handler after closing it cleanly.
    - Never creates log directories or files at configuration time (uses ``delay=True``).
    """
    with _CONFIG_LOCK:
        target_logger = logging.getLogger(logger_name)
        target_logger.setLevel(level)
        target_logger.propagate = propagate

        has_filter = any(isinstance(f, SecretRedactingFilter) for f in target_logger.filters)
        if not has_filter:
            target_logger.addFilter(SecretRedactingFilter())

        formatter = RedactingFormatter(log_format)

        existing_console = [
            h
            for h in target_logger.handlers
            if getattr(h, "_udemy_managed_handler", None) == "console"
        ]
        if attach_console:
            if not existing_console:
                console_handler = logging.StreamHandler()
                console_handler.setLevel(level)
                console_handler.setFormatter(formatter)
                console_handler.addFilter(SecretRedactingFilter())
                setattr(console_handler, "_udemy_managed_handler", "console")
                target_logger.addHandler(console_handler)
            else:
                for h in existing_console[1:]:
                    _close_and_remove_handler(target_logger, h)
                existing_console[0].setLevel(level)
                existing_console[0].setFormatter(formatter)
        else:
            for h in existing_console:
                _close_and_remove_handler(target_logger, h)

        existing_files = [
            h
            for h in target_logger.handlers
            if getattr(h, "_udemy_managed_handler", None) == "file"
        ]
        if attach_file and log_file is not None:
            desired_path = str(Path(log_file))
            reusable: Optional[LazyRotatingFileHandler] = None
            for h in existing_files:
                if (
                    isinstance(h, LazyRotatingFileHandler)
                    and h.baseFilename == os.path.abspath(desired_path)
                    and h.maxBytes == max(1, int(max_bytes))
                    and h.backupCount == max(0, int(backup_count))
                ):
                    reusable = h
                    break

            for h in existing_files:
                if h is not reusable:
                    _close_and_remove_handler(target_logger, h)

            if reusable is None:
                try:
                    file_handler = LazyRotatingFileHandler(
                        desired_path,
                        max_bytes=max_bytes,
                        backup_count=backup_count,
                        encoding="utf-8",
                    )
                    file_handler.setLevel(level)
                    file_handler.setFormatter(formatter)
                    file_handler.addFilter(SecretRedactingFilter())
                    setattr(file_handler, "_udemy_managed_handler", "file")
                    target_logger.addHandler(file_handler)
                except OSError as exc:
                    safe_err = redact_sensitive_text(str(exc))
                    print(
                        f"[WARN] Could not prepare log file '{Path(desired_path).name}': {safe_err}",
                        file=sys.stderr,
                    )
            else:
                reusable.setLevel(level)
                reusable.setFormatter(formatter)
        else:
            for h in existing_files:
                _close_and_remove_handler(target_logger, h)

        return target_logger
