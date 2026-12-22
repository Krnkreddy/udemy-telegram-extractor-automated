"""
telegram_client.py — Telegram connection with retry logic
============================================================

**What this module does:**
    Establishes a connection to Telegram using Telethon, with
    exponential-backoff retries for transient network errors.

**Why it exists:**
    Network connections can fail due to DNS issues, firewall rules,
    Telegram server outages, or Windows network stack errors.
    Without retry logic, a single transient failure would abort
    the entire extraction run.

**Who uses it:**
    ``scanner.py`` calls ``connect()`` at the start of each scan mode.

**How authentication works:**
    Telethon stores authentication state in a ``.session`` file.
    On the first run, it prompts for a phone number and verification
    code.  On subsequent runs, it reuses the saved session — no
    re-login needed.
"""

from __future__ import annotations

import asyncio
import inspect
import sys
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import ApiIdInvalidError, AuthKeyError, UnauthorizedError

from udemy_scraper.config import (
    CONNECT_RETRIES,
    CONNECT_RETRY_BASE,
    TelegramConfigurationError,
    validate_telegram_credentials,
)
from udemy_scraper.logger import log


class TelegramAuthenticationRequiredError(RuntimeError):
    """Raised when Telegram session authorization is required in non-interactive mode."""


async def _safe_disconnect(client: object) -> None:
    """Best-effort disconnect helper supporting async and mock clients cleanly."""
    disconnect_fn = getattr(client, "disconnect", None)
    if disconnect_fn is None:
        return
    try:
        result = disconnect_fn()
        if inspect.isawaitable(result):
            await result
    except Exception:
        pass


async def connect(
    session: str,
    api_id: int,
    api_hash: str,
    non_interactive: bool = False,
) -> TelegramClient:
    """
    Create and start a TelegramClient with exponential-backoff retries.

    **Retry behaviour:**
    - Attempts up to CONNECT_RETRIES times (default: 5).
    - On each transient network failure, waits 2s, 4s, 8s, 16s, … before retrying.
    - On the final failure, cleans up and raises the exception to the caller.

    **Session reuse & non-interactive guard:**
    - When ``non_interactive=False`` (default), triggers ``client.start()`` if the
      saved session is missing or unauthorized.
    - When ``non_interactive=True``, never blocks or prompts on stdin; raises
      ``TelegramAuthenticationRequiredError`` immediately if unauthorized, expired,
      or revoked, after disconnecting any partially initialized client.
    - Rejected API credentials (``ApiIdInvalidError``) raise
      ``TelegramConfigurationError`` without logging credential secrets.

    Args:
        session: Path/name for the Telethon session file.
        api_id: Telegram API ID (integer).
        api_hash: Telegram API hash (hex string).
        non_interactive: Disable interactive login prompts when True.

    Returns:
        A connected and authenticated TelegramClient.

    Raises:
        TelegramConfigurationError: if credentials are missing/invalid or rejected.
        TelegramAuthenticationRequiredError: if session is missing/unauthorized/revoked.
        ConnectionError, OSError, asyncio.TimeoutError: if network retries fail.
    """
    valid_api_id, valid_api_hash = validate_telegram_credentials(api_id, api_hash)
    Path(session).parent.mkdir(parents=True, exist_ok=True)
    client = TelegramClient(session, valid_api_id, valid_api_hash)
    handed_off = False

    try:
        authorized = False
        for attempt in range(1, CONNECT_RETRIES + 1):
            try:
                await client.connect()
                authorized = bool(await client.is_user_authorized())
                break

            except ApiIdInvalidError as exc:
                log.error("Telegram rejected the configured API credentials (ApiIdInvalidError).")
                raise TelegramConfigurationError(
                    "Telegram rejected the configured TELEGRAM_API_ID / TELEGRAM_API_HASH "
                    "(ApiIdInvalidError). Verify credentials at https://my.telegram.org/auth."
                ) from exc

            except (AuthKeyError, UnauthorizedError) as exc:
                err_name = type(exc).__name__
                log.error("Telegram session authorization error (%s).", err_name)
                raise TelegramAuthenticationRequiredError(
                    f"Telegram session is unauthorized, expired, or revoked ({err_name}). "
                    "Please re-authenticate."
                ) from exc

            except (ConnectionError, OSError, asyncio.TimeoutError) as exc:
                if attempt == CONNECT_RETRIES:
                    # All retries exhausted — give up (cleanup runs in finally).
                    raise

                # Calculate exponential backoff delay.
                delay = CONNECT_RETRY_BASE * (2 ** (attempt - 1))
                log.warning(
                    "Connection attempt %d/%d failed: %s — retry in %.0fs",
                    attempt,
                    CONNECT_RETRIES,
                    exc,
                    delay,
                )

                # Disconnect before retrying (clean up any partial connection).
                await _safe_disconnect(client)
                await asyncio.sleep(delay)

        if not authorized:
            if non_interactive:
                raise TelegramAuthenticationRequiredError(
                    "Telegram session is missing or unauthorized while running with "
                    "--non-interactive. Sign in interactively before running headless scans."
                )
            try:
                # No valid session — start interactive login.
                # This will prompt for phone number and code.
                await client.start()
            except ApiIdInvalidError as exc:
                log.error("Telegram rejected the configured API credentials (ApiIdInvalidError).")
                raise TelegramConfigurationError(
                    "Telegram rejected the configured TELEGRAM_API_ID / TELEGRAM_API_HASH "
                    "(ApiIdInvalidError). Verify credentials at https://my.telegram.org/auth."
                ) from exc
            except (AuthKeyError, UnauthorizedError) as exc:
                err_name = type(exc).__name__
                log.error("Telegram session authorization error (%s).", err_name)
                raise TelegramAuthenticationRequiredError(
                    f"Telegram session is unauthorized, expired, or revoked ({err_name}). "
                    "Please re-authenticate."
                ) from exc
            except EOFError as exc:
                raise TelegramAuthenticationRequiredError(
                    "Interactive Telegram login failed because standard input is unavailable."
                ) from exc
            except OSError as exc:
                stdin_obj = getattr(sys, "stdin", None)
                stdin_unavailable = stdin_obj is None or getattr(stdin_obj, "closed", False)
                if "stdin" in str(exc).lower() or stdin_unavailable:
                    raise TelegramAuthenticationRequiredError(
                        "Interactive Telegram login failed because standard input is unavailable."
                    ) from exc
                raise

        handed_off = True
        return client
    finally:
        if not handed_off:
            await _safe_disconnect(client)

    # Unreachable but satisfies type checkers.
    return client  # pragma: no cover
