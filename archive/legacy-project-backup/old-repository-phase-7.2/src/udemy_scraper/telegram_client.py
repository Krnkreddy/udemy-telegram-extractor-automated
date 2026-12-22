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
from pathlib import Path

from telethon import TelegramClient

from udemy_scraper.config import (
    CONNECT_RETRIES,
    CONNECT_RETRY_BASE,
    validate_telegram_credentials,
)
from udemy_scraper.logger import log


async def connect(
    session: str,
    api_id: int,
    api_hash: str,
) -> TelegramClient:
    """
    Create and start a TelegramClient with exponential-backoff retries.

    **Retry behaviour:**
    - Attempts up to CONNECT_RETRIES times (default: 5).
    - On each failure, waits 2s, 4s, 8s, 16s, … before retrying.
    - On the final failure, raises the exception to the caller.

    **Session reuse:**
    An existing session file is reused automatically.  A new interactive
    login is only triggered when no valid session is found.

    Args:
        session: Path/name for the Telethon session file.
        api_id: Telegram API ID (integer).
        api_hash: Telegram API hash (hex string).

    Returns:
        A connected and authenticated TelegramClient.

    Raises:
        ConnectionError, OSError, asyncio.TimeoutError: if all retries fail.
    """
    valid_api_id, valid_api_hash = validate_telegram_credentials(api_id, api_hash)
    Path(session).parent.mkdir(parents=True, exist_ok=True)
    client = TelegramClient(session, valid_api_id, valid_api_hash)

    for attempt in range(1, CONNECT_RETRIES + 1):
        try:
            await client.connect()

            # Check if the saved session is still valid.
            if not await client.is_user_authorized():
                # No valid session — start interactive login.
                # This will prompt for phone number and code.
                await client.start()

            return client

        except (ConnectionError, OSError, asyncio.TimeoutError) as exc:
            if attempt == CONNECT_RETRIES:
                # All retries exhausted — give up.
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
            try:
                await client.disconnect()
            except Exception:
                pass

            await asyncio.sleep(delay)

    # Unreachable but satisfies type checkers.
    return client  # pragma: no cover
