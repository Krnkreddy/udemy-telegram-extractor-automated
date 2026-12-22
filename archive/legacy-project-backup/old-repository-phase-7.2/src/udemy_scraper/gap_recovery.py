"""
gap_recovery.py — Detect unscanned historical ID ranges
=========================================================

**What this module does:**
    Analyses the checkpoint's scanned_ranges and high_water_mark to
    find "gaps" — ranges of Telegram message IDs that have never been
    checked for coupon URLs.

**Why it exists:**
    The scraper's history may have gaps for several reasons:
    - The initial extraction only covered recent messages.
    - A previous scan was interrupted partway through.
    - The extractor was first run on a subset of the channel.

    Gap recovery lets you fill in those missing ranges without
    re-scanning the entire channel.

**Who uses it:**
    - ``scanner.py`` calls ``detect_gaps()`` in ``--fill-gaps`` mode
      to determine which ID ranges to fetch from Telegram.
    - ``cli.py`` dispatches to the fill-gaps scan mode.

**How it works:**
    1. Take the merged scanned_ranges (e.g., [[1, 5114], [32811, 37810]]).
    2. Compare against the full span [1 … high_water_mark].
    3. Return the holes (e.g., [(5115, 32810)]).
"""

from __future__ import annotations

from typing import List, Tuple

from udemy_scraper.checkpoint_manager import Checkpoint, _merge_ranges


def detect_gaps(cp: Checkpoint) -> List[Tuple[int, int]]:
    """
    Return unscanned ``(start, end)`` ID ranges across all scanned blocks.

    Compares the merged scanned_ranges against the channel span
    from ID 1 up to the highest scanned ID and returns the holes.

    Example:
        scanned_ranges = [[1, 5114], [32811, 37810]]
        high_water_mark = 5114, latest_scanned_id = 37810
        → gaps = [(5115, 32810)]

    Args:
        cp: The current Checkpoint.

    Returns:
        A list of (start, end) tuples representing unscanned ranges.
        Empty list if there are no gaps.
    """
    upper_bound = max(
        getattr(cp, "latest_scanned_id", 0),
        getattr(cp, "high_water_mark", 0),
    )

    # If there are no scanned ranges at all:
    if not cp.scanned_ranges:
        if upper_bound > 0:
            return [(1, upper_bound)]
        return []

    # Merge ranges to eliminate overlaps before comparing.
    merged = _merge_ranges(cp.scanned_ranges)
    gaps: list[tuple[int, int]] = []

    # Check if there's a gap before the first scanned range.
    # For example, if the first range starts at 500, IDs 1-499 are a gap.
    if merged[0][0] > 1:
        gaps.append((1, merged[0][0] - 1))

    # Check for gaps between consecutive scanned ranges.
    for i in range(len(merged) - 1):
        gap_start = merged[i][1] + 1
        gap_end = merged[i + 1][0] - 1
        if gap_start <= gap_end:
            gaps.append((gap_start, gap_end))

    # Check if there is an unprocessed tail gap up to the upper bound.
    if upper_bound > merged[-1][1]:
        gaps.append((merged[-1][1] + 1, upper_bound))

    return gaps
