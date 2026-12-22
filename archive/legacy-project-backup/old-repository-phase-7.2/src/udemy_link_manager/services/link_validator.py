"""
udemy_link_manager/services/link_validator.py — URL validation
==============================================================

Validates that URLs are legitimate Udemy course URLs and rejects
malformed, unsupported, or suspicious URLs.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from udemy_link_manager.config import APPROVED_UDEMY_DOMAINS


def is_valid_udemy_url(url: str) -> bool:
    """Return True if the URL is a syntactically valid Udemy course URL."""
    valid, _ = validate_udemy_url(url)
    return valid


def validate_udemy_url(url: str) -> tuple[bool, str]:
    """
    Validate a URL string for Udemy course opening.

    Returns:
        (True, "") if valid.
        (False, reason_description) if invalid.
    """
    if not url or not isinstance(url, str):
        return False, "Empty or non-string URL"

    clean = url.strip()
    if not clean:
        return False, "Empty URL"

    try:
        parts = urlsplit(clean)
    except (ValueError, TypeError) as exc:
        return False, f"URL parse error: {exc}"

    if parts.scheme not in ("http", "https"):
        return False, f"Unsupported scheme: '{parts.scheme}' (only http/https allowed)"

    hostname = (parts.hostname or "").lower()
    if not hostname:
        return False, "Missing hostname in URL"

    # Reject lookalikes like fakeudemy.com or evil.com/?redirect=udemy.com
    is_approved_host = (
        hostname in APPROVED_UDEMY_DOMAINS
        or hostname.endswith(".udemy.com")
    )
    if not is_approved_host:
        return False, f"Non-Udemy domain: '{hostname}'"

    path = parts.path or ""
    # Udemy courses typically reside under /course/... or direct slugs
    # We require a non-empty path
    if not path or path == "/":
        return False, "URL points to root domain without course path"

    return True, ""
