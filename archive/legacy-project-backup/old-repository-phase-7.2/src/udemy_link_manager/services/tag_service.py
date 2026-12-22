"""
udemy_link_manager/services/tag_service.py — Smart Tagging and normalization
=============================================================================

Provides whitespace normalization, deduplication, parsing, formatting, and merging
for course categorization tags without overwriting existing tags.
"""

from __future__ import annotations

import re
from typing import List, Set


def normalize_tag(tag: str) -> str:
    """
    Normalize a single tag: strip leading/trailing whitespace, collapse internal spaces,
    and remove leading hashes ('#') if present.
    """
    if not tag:
        return ""
    clean = tag.strip()
    if clean.startswith("#"):
        clean = clean[1:].strip()
    return " ".join(clean.split())


def parse_tags(tags_str: str) -> List[str]:
    """
    Parse a comma-separated tags string into a list of
    normalized, unique tags while preserving casing of first occurrence.
    Commas strictly separate tags; internal spaces belong to the tag.
    """
    if not tags_str:
        return []

    raw_tokens = tags_str.split(",")

    unique_tags: List[str] = []
    seen_lower: Set[str] = set()

    for token in raw_tokens:
        clean = normalize_tag(token)
        if clean:
            lowered = clean.lower()
            if lowered not in seen_lower:
                seen_lower.add(lowered)
                unique_tags.append(clean)

    return unique_tags


def format_tags(tags_list: List[str]) -> str:
    """Format a list of tags as a clean comma-separated string."""
    return ", ".join(t for t in tags_list if t)


def merge_tags(existing_tags_str: str, new_tags_str: str) -> str:
    """
    Merge newly added tags into existing tags string.
    Preserves all existing tags, avoids duplicates, and appends new tags.
    """
    existing = parse_tags(existing_tags_str)
    new_tags = parse_tags(new_tags_str)

    existing_lower = {t.lower() for t in existing}

    for tag in new_tags:
        if tag.lower() not in existing_lower:
            existing.append(tag)
            existing_lower.add(tag.lower())

    return format_tags(existing)


def remove_tags_from_string(existing_tags_str: str, tags_to_remove: List[str] | str) -> str:
    """
    Remove specified tags from existing tags string (case-insensitive).
    """
    existing = parse_tags(existing_tags_str)
    if isinstance(tags_to_remove, str):
        remove_list = parse_tags(tags_to_remove)
    else:
        remove_list = [normalize_tag(t) for t in tags_to_remove]

    remove_lower = {t.lower() for t in remove_list if t}
    remaining = [t for t in existing if t.lower() not in remove_lower]
    return format_tags(remaining)
