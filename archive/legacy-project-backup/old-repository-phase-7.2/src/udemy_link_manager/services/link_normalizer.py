"""
udemy_link_manager/services/link_normalizer.py — URL canonicalization
=====================================================================

Provides deterministic URL canonicalization so that course links
with differing whitespace, protocol, casing, or tracking parameters
map to the same canonical representation, while strictly preserving
coupon codes for browser launching.
"""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Tracking and analytics parameters to discard during canonicalization
TRACKING_PARAMS: set[str] = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "referralcode",
    "fbclid",
    "gclid",
    "source",
    "xref",
    "deal_code",
    "match_type",
    "user_token",
    "_ga",
    "_gl",
}


def extract_course_slug(url: str) -> str:
    """
    Extract the clean course slug from a Udemy URL path.

    Example:
        'https://www.udemy.com/course/python-bootcamp/?couponCode=FREE'
        -> 'python-bootcamp'
    """
    if not url:
        return ""
    try:
        parts = urlsplit(url)
        path = parts.path.strip("/")
        # If path starts with course/slug
        segments = [s for s in path.split("/") if s]
        if not segments:
            return ""
        if segments[0].lower() == "course" and len(segments) > 1:
            return segments[1]
        return segments[-1]
    except Exception:
        return ""


def extract_coupon_code(url: str) -> Optional[str]:
    """
    Extract the coupon code parameter from a Udemy URL if present.

    Preserves exact coupon code casing.
    """
    if not url:
        return None
    try:
        parts = urlsplit(url)
        params = parse_qsl(parts.query, keep_blank_values=True)
        for key, value in params:
            if key.lower() == "couponcode" and value.strip():
                return value.strip()
    except Exception:
        pass
    return None


def canonicalize_url(url: str) -> str:
    """
    Normalize a Udemy URL into a canonical form for identity & deduplication.

    Rules:
    - Standardize scheme to 'https'.
    - Standardize host to 'www.udemy.com'.
    - Standardize course path to lowercase with trailing slash: '/course/slug/'.
    - Preserve 'couponCode' (case-insensitive key, value preserved).
    - Discard tracking parameters (utm_*, ref, etc.).
    - Discard fragment (#...).
    - Deterministically sort remaining query parameters.

    Returns:
        The normalized canonical URL string.
    """
    if not url or not isinstance(url, str):
        return ""

    raw = url.strip()
    try:
        parts = urlsplit(raw)
    except Exception:
        return raw

    # Scheme
    scheme = "https"

    # Host
    host = (parts.hostname or "www.udemy.com").lower()
    if host in ("udemy.com", "www.udemy.com"):
        host = "www.udemy.com"

    # Path normalization
    path = parts.path or "/"
    # Collapse multiple consecutive slashes
    path = re.sub(r"/{2,}", "/", path)

    # Lowercase path segments for course paths
    segments = [s for s in path.split("/") if s]
    if segments and segments[0].lower() == "course":
        # /course/slug/
        slug = segments[1].lower() if len(segments) > 1 else ""
        rest = "/".join(s.lower() for s in segments[2:])
        if rest:
            normalized_path = f"/course/{slug}/{rest}/"
        elif slug:
            normalized_path = f"/course/{slug}/"
        else:
            normalized_path = "/course/"
    else:
        # Generic path
        normalized_path = "/" + "/".join(s.lower() for s in segments)
        if normalized_path != "/" and not normalized_path.endswith("/"):
            normalized_path += "/"

    # Query parameters
    kept_params: list[tuple[str, str]] = []
    if parts.query:
        raw_params = parse_qsl(parts.query, keep_blank_values=True)
        for key, val in raw_params:
            key_lower = key.lower()
            if key_lower in TRACKING_PARAMS:
                continue
            if key_lower == "couponcode":
                # Normalize key to standard casing, preserve coupon code value
                kept_params.append(("couponCode", val.strip()))
            else:
                kept_params.append((key, val.strip()))

    # Sort parameters deterministically
    kept_params.sort(key=lambda item: (item[0].lower(), item[1]))

    canonical_query = urlencode(kept_params)
    return urlunsplit((scheme, host, normalized_path, canonical_query, ""))
