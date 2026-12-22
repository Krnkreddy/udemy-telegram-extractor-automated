"""
storage.py — URL file persistence (append-only output)
========================================================

**What this module does:**
    Manages the ``udemy_links.txt`` output file where extracted
    Udemy coupon URLs are permanently stored.

**Why it exists:**
    The URL file is append-only — once a URL is written, it is never
    removed.  This module ensures:
    - Duplicate URLs are not written.
    - Each write is flushed and synced to disk immediately.
    - Non-Udemy URLs are rejected.

**Who uses it:**
    - ``message_processor.py`` calls ``save_url()`` for each
      extracted Udemy URL.
    - ``cli.py`` calls ``load_existing_urls()`` at startup to
      build the deduplication set.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Set

from udemy_scraper.config import LATEST_RUN_OUTPUT_FILE, OUTPUT_FILE
from udemy_scraper.logger import log
from udemy_scraper.url_utils import clean_url, is_udemy_url


def clear_latest_run_urls(latest_file: Optional[Path] = None) -> Path:
    """
    Clear the latest-run output file at the beginning of an execution.

    If the file does not exist, creates it as an empty file.
    If it exists, truncates it to 0 bytes with immediate flush and sync.

    Args:
        latest_file: Override the latest-run file path (used in tests).

    Returns:
        The Path to the cleared latest-run file.
    """
    path = latest_file or LATEST_RUN_OUTPUT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        f.flush()
        os.fsync(f.fileno())
    log.info("Cleared latest-run links file: %s", path)
    return path


def load_existing_urls(output_file: Optional[Path] = None) -> Set[str]:
    """
    Read all previously saved URLs into a set for fast duplicate look-up.

    The set is loaded once at startup and then kept in memory.
    New URLs are added to the set in ``save_url()`` so that the
    in-memory set always matches the file on disk.

    Args:
        output_file: Override the output file path (used in tests).

    Returns:
        A set of URL strings that have already been saved.
    """
    path = output_file or OUTPUT_FILE

    if not path.exists():
        return set()

    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def save_url(
    url: str,
    existing: Set[str],
    output_file: Optional[Path] = None,
    latest_output_file: Optional[Path] = None,
) -> bool:
    """
    Append a Udemy URL to the permanent archive and latest-run file unless already present.

    **How it works:**
    1. Clean the URL (strip whitespace and trailing punctuation).
    2. Check if it's a valid Udemy URL. If not, reject.
    3. Check if it's already in the ``existing`` set (permanent archive duplicates). If so, reject.
    4. If new, write to both the permanent archive (udemy_links.txt) and the latest-run
       file (latest_run_links.txt).
    5. Each write is immediately flushed and synced to disk (``os.fsync``).
    6. Only after persistence succeeds, update the in-memory ``existing`` set.

    Args:
        url: The URL to save.
        existing: The set of already-saved URLs (updated in place).
        output_file: Override the permanent archive output file path (used in tests).
        latest_output_file: Override the latest-run file path (used in tests).

    Returns:
        True if the URL was new and written to both files, False otherwise.
    """
    path = output_file or OUTPUT_FILE
    if latest_output_file is not None:
        latest_path = latest_output_file
    elif output_file is not None and output_file != OUTPUT_FILE:
        latest_path = output_file.parent / "latest_run_links.txt"
    else:
        latest_path = LATEST_RUN_OUTPUT_FILE

    url = clean_url(url)

    # Reject non-Udemy URLs.
    if not is_udemy_url(url):
        return False

    # Reject duplicates.
    if url in existing:
        return False

    # Ensure the directories exist.
    path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Append the URL to the permanent archive with immediate flush and sync.
    with path.open("a", encoding="utf-8") as f:
        f.write(url + "\n")
        f.flush()
        os.fsync(f.fileno())

    # 2. Append the URL to the latest-run file with immediate flush and sync.
    with latest_path.open("a", encoding="utf-8") as f_latest:
        f_latest.write(url + "\n")
        f_latest.flush()
        os.fsync(f_latest.fileno())

    # 3. Update the in-memory set so subsequent calls recognize this URL.
    existing.add(url)
    log.info("SAVED: %s", url)
    return True
