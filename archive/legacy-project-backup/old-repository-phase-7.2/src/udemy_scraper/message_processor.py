"""
message_processor.py — Per-message processing orchestration
==============================================================

**What this module does:**
    Contains the ``process_message()`` function that analyses a single
    Telegram message and determines what to do with it:
    - Extract a direct Udemy URL and save it.
    - Detect an indirect enrollment URL for later Playwright resolution.
    - Detect an enroll button without an accessible URL.
    - Determine that the message has no relevant URL.

**Why it exists:**
    Separating per-message logic from the scan loop makes it easier
    to test and understand.  Each call to ``process_message()`` is
    independent and has no side effects beyond appending to the
    output file.

**Who uses it:**
    ``scanner.py`` calls ``process_message()`` for every Telegram
    message encountered during scanning.

**What it returns:**
    A tuple of ``(udemy_url, indirect_url, status)`` where status
    is one of the constants from ``config.py``.
"""

from __future__ import annotations

from typing import Dict, Optional, Set, Tuple

from udemy_scraper.config import (
    S_DUPLICATE,
    S_ERROR,
    S_INDIRECT,
    S_NO_LINK,
    S_SAVED,
    S_UNRESOLVED,
)
from udemy_scraper.logger import log
from udemy_scraper.storage import save_url
from udemy_scraper.url_extractor import (
    extract_direct_udemy_url,
    extract_indirect_enroll_url,
    has_enroll_button,
)


def make_stats() -> Dict[str, int]:
    """
    Return a fresh statistics counter dictionary.

    This dictionary tracks how many messages fell into each category
    during a scan.  It is displayed in the final summary.

    Returns:
        A dict with all status counters initialised to zero.
    """
    return {
        "visited": 0,
        S_SAVED: 0,
        S_DUPLICATE: 0,
        S_NO_LINK: 0,
        S_INDIRECT: 0,
        S_UNRESOLVED: 0,
        S_ERROR: 0,
    }


def process_message(
    message,
    existing_urls: Set[str],
) -> Tuple[Optional[str], Optional[str], str]:
    """
    Analyse a single Telegram message and extract a Udemy coupon URL.

    **Processing steps:**

    1. Try to extract a **direct Udemy URL** from buttons or text.
       → If found: save it to the output file.
       → Return status: ``S_SAVED`` (new) or ``S_DUPLICATE`` (already saved).

    2. Try to extract an **indirect enrollment URL** (non-Udemy URL
       on an "Enroll Free" button that redirects to Udemy).
       → If found: return it for later Playwright resolution.
       → Return status: ``S_INDIRECT``.

    3. Check if there is an **enroll button without a URL** (callback
       button, missing URL field, etc.).
       → Return status: ``S_UNRESOLVED``.

    4. No relevant URL found.
       → Return status: ``S_NO_LINK``.

    If any exception occurs during processing, the error is logged
    and status ``S_ERROR`` is returned.

    Args:
        message: A Telegram message object.
        existing_urls: The set of already-saved URLs.

    Returns:
        A tuple of (udemy_url, indirect_url, status).
        - udemy_url: The extracted Udemy URL (or None).
        - indirect_url: The non-Udemy enrollment URL (or None).
        - status: One of the S_* status constants.
    """
    try:
        # Step 1: Try direct extraction (buttons → text → entities).
        url = extract_direct_udemy_url(message)
        if url:
            is_new = save_url(url, existing_urls)
            return (url, None, S_SAVED if is_new else S_DUPLICATE)

        # Step 2: Try indirect extraction (non-Udemy enroll button/text).
        indirect = extract_indirect_enroll_url(message)
        if indirect:
            return (None, indirect, S_INDIRECT)

        # Step 3: Check for unresolvable enroll button.
        if has_enroll_button(message):
            return (None, None, S_UNRESOLVED)

        # Step 4: No relevant URL found.
        return (None, None, S_NO_LINK)

    except Exception:
        # Catch-all: log the error and return S_ERROR status.
        # The caller will add this message ID to failed_ids for retry.
        log.exception(
            "Error processing message %s", getattr(message, "id", "?")
        )
        return (None, None, S_ERROR)
