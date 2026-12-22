"""
url_utils.py — URL cleaning, validation, and classification
=============================================================

**What this module does:**
    Provides small helper functions to clean, validate, and classify
    URLs.  Every URL extracted from a Telegram message passes through
    these helpers before being saved or discarded.

**Why it exists:**
    URL handling logic is needed by many parts of the application
    (button extraction, text extraction, URL resolver, storage).
    Keeping it in one place avoids duplication and makes it easy
    to update the validation rules.

**Key functions:**
    clean_url()       — strip whitespace and trailing punctuation
    is_http_url()     — check if a string is a valid http/https URL
    is_udemy_url()    — check if a URL belongs to udemy.com
    label_is_enroll() — check if a button label suggests enrollment
"""

from __future__ import annotations

from urllib.parse import urlsplit

from udemy_scraper.config import ENROLL_LABELS


def clean_url(url: str) -> str:
    """
    Strip whitespace and trailing punctuation that is not part of the URL.

    Telegram messages sometimes include trailing characters like periods,
    commas, or quotes that are part of the surrounding text, not the URL.

    Args:
        url: The raw URL string (may be None).

    Returns:
        The cleaned URL string (empty string if input was None).
    """
    return (url or "").strip().rstrip(".,;!)]}>'\"\u200b")


def is_http_url(url: str) -> bool:
    """
    Return True for syntactically valid http:// or https:// URLs.

    This is a lightweight check — it does not verify that the domain
    exists or that the URL is reachable.

    Args:
        url: The URL string to validate.

    Returns:
        True if the URL has an http/https scheme and a hostname.
    """
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except (ValueError, TypeError):
        return False


def is_udemy_url(url: str) -> bool:
    """
    Return True if the URL belongs to udemy.com or a subdomain.

    Accepts:
        https://udemy.com/course/python/
        https://www.udemy.com/course/python/?couponCode=ABC
        https://business.udemy.com/request-demo/

    Rejects:
        https://fakeudemy.com/course/python/   (lookalike domain)
        https://evil.com/?redirect=udemy.com   (Udemy in query string)
        https://t.me/udemyzap                  (Telegram link)

    Args:
        url: The URL string to check.

    Returns:
        True if the hostname is udemy.com or ends with .udemy.com.
    """
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        return (
            parts.scheme in ("http", "https")
            and (host == "udemy.com" or host.endswith(".udemy.com"))
        )
    except (ValueError, TypeError):
        return False


def label_is_enroll(label: str) -> bool:
    """
    Return True when a button label suggests an enrollment action.

    The check is case-insensitive and looks for keywords like
    "enroll", "free", "coupon", "claim", "get course".

    Args:
        label: The button text (may be None).

    Returns:
        True if any enrollment keyword is found in the label.
    """
    lower = (label or "").lower()
    return any(word in lower for word in ENROLL_LABELS)
