"""
url_extractor.py — Extract URLs from Telegram messages
========================================================

**What this module does:**
    Given a Telegram message object, searches for Udemy coupon URLs in
    three places (in priority order):
        1. Inline keyboard buttons (button.type.url or button.url)
        2. Text entities (hidden hyperlinks and visible URL entities)
        3. Plain-text regex scan (fallback)

    Also detects "indirect" enrollment URLs — non-Udemy URLs attached
    to "Enroll Free"-style buttons that redirect to Udemy through an
    intermediary website.

**Why it exists:**
    Telegram stores URLs in multiple locations depending on the message
    format.  A single extraction function would become hard to read
    and test.  This module breaks the extraction into focused helpers.

**Who uses it:**
    ``message_processor.py`` calls these functions for each Telegram
    message to determine what URL (if any) it contains.

**What it receives:**
    Telethon message objects (or SimpleNamespace mocks in tests).

**What it returns:**
    URL strings (or None if no relevant URL was found).
"""

from __future__ import annotations

import re
from typing import Optional

from telethon.tl.types import MessageEntityTextUrl, MessageEntityUrl

from udemy_scraper.url_utils import clean_url, is_http_url, is_udemy_url, label_is_enroll


# ═══════════════════════════════════════════════════════════════════════════
# BUTTON URL HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def _button_url(button) -> Optional[str]:
    """
    Extract the destination URL from a single Telegram inline button.

    Telethon represents button URLs differently depending on the
    Telethon version and the Telegram client that created the message:

        - **Current Telethon**: ``button.type.url``
        - **Older / alternative**: ``button.url``

    This helper safely checks both locations.

    Args:
        button: A Telethon button object (or SimpleNamespace mock).

    Returns:
        The cleaned URL string, or None if the button has no URL.
    """
    # First, try the direct .url attribute.
    url = getattr(button, "url", None)

    # If not found, check button.type.url (current Telethon format).
    if not url:
        btn_type = getattr(button, "type", None)
        if btn_type is not None:
            url = getattr(btn_type, "url", None)

    return clean_url(url) if url else None


def extract_button_udemy_url(message) -> Optional[str]:
    """
    Return the best direct Udemy URL from a message's inline keyboard buttons.

    Iterates over all buttons in the reply markup, collects Udemy URLs,
    and returns the one with the highest priority:
        - Priority 0: buttons labelled with enrollment keywords
        - Priority 1: other Udemy buttons

    Args:
        message: A Telegram message object.

    Returns:
        The best Udemy URL found in buttons, or None.
    """
    markup = getattr(message, "reply_markup", None)

    # Collect all Udemy button URLs with their priority.
    # Lower priority number = higher preference.
    candidates: list[tuple[int, str]] = []

    for row in getattr(markup, "rows", []) or []:
        for button in getattr(row, "buttons", []) or []:
            url = _button_url(button)
            if url and is_udemy_url(url):
                # Prefer enrollment-labelled buttons ("Enroll Free", etc.)
                priority = 0 if label_is_enroll(getattr(button, "text", "")) else 1
                candidates.append((priority, url))

    # Sort by priority and return the best match.
    candidates.sort(key=lambda x: x[0])
    return candidates[0][1] if candidates else None


# ═══════════════════════════════════════════════════════════════════════════
# TEXT & ENTITY EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════

def extract_text_urls(message):
    """
    Yield Udemy URLs found in message text, hidden text-links, and URL entities.

    Telegram messages can contain URLs in three text-based locations:

    1. **MessageEntityTextUrl** — a "hidden" hyperlink where the visible
       text is something like "Click here" but it links to a URL.
    2. **MessageEntityUrl** — the URL is written out in the message text
       and Telegram wraps it in an entity for formatting.
    3. **Plain text** — a URL that Telegram did not wrap in an entity
       (caught by a regex fallback).

    Yields:
        Unique Udemy URL strings (deduplication within the message).
    """
    text = getattr(message, "message", "") or ""
    raw: list[str] = []

    # Step 1: Extract URLs from Telegram message entities.
    for entity in getattr(message, "entities", []) or []:
        if isinstance(entity, MessageEntityTextUrl):
            # Hidden hyperlink — the URL is stored in the entity itself.
            raw.append(entity.url)
        elif isinstance(entity, MessageEntityUrl):
            # Visible URL entity — extract the text span from the message.
            raw.append(text[entity.offset : entity.offset + entity.length])

    # Step 2: Regex fallback — catches URLs not wrapped in entities.
    raw.extend(re.findall(r"https?://[^\s<>\"']+", text))

    # Step 3: Deduplicate and yield only Udemy URLs.
    seen_in_msg: set[str] = set()
    for r in raw:
        url = clean_url(r)
        if is_udemy_url(url) and url not in seen_in_msg:
            seen_in_msg.add(url)
            yield url


def extract_direct_udemy_url(message) -> Optional[str]:
    """
    Return a direct Udemy course URL from a message.

    Checks buttons first (they are the most reliable source),
    then falls back to text/entity extraction.

    Args:
        message: A Telegram message object.

    Returns:
        A Udemy URL string, or None if no direct Udemy link was found.
    """
    # Buttons have higher priority because they are explicitly placed
    # by the channel admin and less likely to be irrelevant.
    url = extract_button_udemy_url(message)
    if url:
        return url

    # Fall back to the first Udemy URL found in text/entities.
    return next(extract_text_urls(message), None)


# ═══════════════════════════════════════════════════════════════════════════
# INDIRECT URL DETECTION
# ═══════════════════════════════════════════════════════════════════════════

def extract_indirect_enroll_url(message) -> Optional[str]:
    """
    Return a non-Udemy URL attached to an enrollment button or label.

    Such URLs typically redirect to Udemy through an intermediary website
    (e.g., coursenight.com, couponscorpion.com) and need to be resolved
    with a headless browser (Playwright) to get the final Udemy URL.

    The function checks:
    1. Inline buttons with enrollment labels and non-Udemy URLs.
    2. Text near enrollment keywords with non-Udemy URLs.

    Args:
        message: A Telegram message object.

    Returns:
        A non-Udemy HTTP URL that likely redirects to Udemy, or None.
    """
    # Step 1: Check inline buttons for enrollment-labelled non-Udemy URLs.
    markup = getattr(message, "reply_markup", None)
    for row in getattr(markup, "rows", []) or []:
        for button in getattr(row, "buttons", []) or []:
            label = getattr(button, "text", "") or ""
            url = _button_url(button)
            if (
                label_is_enroll(label)
                and url
                and is_http_url(url)
                and not is_udemy_url(url)
            ):
                return url

    # Step 2: Look for enrollment keywords followed by a URL in the text.
    text = getattr(message, "message", "") or ""
    match = re.search(
        r"(?:enroll|enroll now|enroll free|get free coupon|claim coupon)"
        r"[\s\S]{0,250}?(https?://[^\s<>\"']+)",
        text,
        flags=re.I,
    )
    if match:
        url = clean_url(match.group(1))
        if is_http_url(url) and not is_udemy_url(url):
            return url

    return None


def has_enroll_button(message) -> bool:
    """
    Detect an enrollment-labelled inline button regardless of URL presence.

    This is used to identify messages that *should* have a coupon URL
    but where the button's URL is inaccessible (callback buttons,
    missing URL field, etc.).

    Args:
        message: A Telegram message object.

    Returns:
        True if any button contains "enroll" in its label text.
    """
    markup = getattr(message, "reply_markup", None)
    for row in getattr(markup, "rows", []) or []:
        for button in getattr(row, "buttons", []) or []:
            if "enroll" in (getattr(button, "text", "") or "").lower():
                return True
    return False
