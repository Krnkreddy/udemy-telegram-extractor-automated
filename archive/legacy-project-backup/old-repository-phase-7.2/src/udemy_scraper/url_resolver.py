"""
url_resolver.py — Playwright-based indirect URL resolution
============================================================

**What this module does:**
    Uses a headless Chromium browser (via Playwright) to follow
    redirect links from intermediary websites to their final
    Udemy destination URL.

**Why it exists:**
    Some Telegram messages contain "Enroll Free" buttons that link
    to sites like coursenight.com or couponscorpion.com rather than
    directly to Udemy.  These sites redirect to Udemy after a click.
    Since we cannot simulate clicks in the Telegram API, we open
    the URL in a headless browser and capture the final destination.

**Who uses it:**
    ``scanner.py`` calls ``resolve_pending()`` after each scan to
    resolve any indirect URLs that were queued during message processing.

**Dependencies:**
    Playwright is OPTIONAL.  If it is not installed, indirect URLs
    are logged as unresolvable and added to failed_ids for future retry.
"""

from __future__ import annotations

import asyncio
from typing import Dict, List, Optional, Set, Tuple

from udemy_scraper.config import (
    MAX_RESOLVE_RETRIES,
    NAV_TIMEOUT_MS,
    S_DUPLICATE,
    S_INDIRECT,
    S_SAVED,
    S_UNRESOLVED,
)
from udemy_scraper.checkpoint_manager import (
    Checkpoint,
    CheckpointPersistenceError,
    save_checkpoint,
)
from udemy_scraper.logger import log
from udemy_scraper.storage import save_url
from udemy_scraper.url_utils import clean_url, is_udemy_url


async def resolve_indirect_url(browser, source_url: str) -> Optional[str]:
    """
    Open a URL in a headless browser, follow redirects, and look for
    a Udemy destination URL.

    **How it works:**
    1. Navigate to the source URL.
    2. Wait for the page to load.
    3. Check if the final URL is a Udemy URL (redirect landed directly).
    4. If not, scan all anchor (<a>) tags on the page for Udemy links.
    5. Retry on transient errors.

    Args:
        browser: A Playwright browser instance (shared across calls).
        source_url: The non-Udemy URL to resolve.

    Returns:
        A Udemy URL string if found, or None.
    """
    page = await browser.new_page()
    try:
        for attempt in range(1, MAX_RESOLVE_RETRIES + 1):
            try:
                await page.goto(
                    source_url,
                    timeout=NAV_TIMEOUT_MS,
                    wait_until="domcontentloaded",
                )
                # Brief wait for any JavaScript redirects.
                await page.wait_for_timeout(500)

                # Check if the redirect landed on Udemy directly.
                if is_udemy_url(page.url):
                    return clean_url(page.url)

                # Scan on-page anchors for Udemy links.
                for anchor in await page.query_selector_all("a[href]"):
                    try:
                        href = clean_url(await anchor.get_attribute("href"))
                        if href and is_udemy_url(href):
                            return href
                    except Exception:
                        continue

            except Exception as exc:
                log.warning(
                    "Resolve attempt %d/%d for %s: %s",
                    attempt,
                    MAX_RESOLVE_RETRIES,
                    source_url,
                    exc,
                )
                await asyncio.sleep(0.5 * attempt)

        log.warning("Could not resolve indirect link: %s", source_url)
        return None
    finally:
        try:
            await page.close()
        except Exception:
            pass


async def resolve_pending(
    pending: List[Tuple[int, str]],
    cp: Checkpoint,
    existing_urls: Set[str],
    stats: Dict[str, int],
) -> None:
    """
    Launch Playwright and resolve all queued indirect enrollment URLs.

    This function is called after the main scan completes.  It processes
    each queued (message_id, source_url) pair:
    - On success: saves the resolved Udemy URL and marks the message as seen.
    - On failure: marks the message as failed for retry on the next run.

    If Playwright is not installed, all pending URLs are marked as
    unresolved and a helpful installation message is logged.

    Args:
        pending: List of (message_id, source_url) tuples.
        cp: The current Checkpoint (modified in place).
        existing_urls: Set of already-saved URLs.
        stats: Statistics counter (modified in place).
    """
    if not pending:
        return

    # Try to import Playwright.  It's optional — the scraper works
    # without it, just without indirect URL resolution.
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        log.error(
            "%d indirect link(s) found but Playwright is not installed.\n"
            "  Install:  py -m pip install playwright\n"
            "  Then:     py -m playwright install chromium",
            len(pending),
        )
        candidate_seen = set(cp.seen_ids)
        candidate_failed = set(cp.failed_ids)
        for msg_id, _ in pending:
            candidate_failed.add(msg_id)

        candidate_cp = Checkpoint(
            version=cp.version,
            seen_ids=candidate_seen,
            failed_ids=candidate_failed,
            high_water_mark=cp.high_water_mark,
            latest_scanned_id=cp.latest_scanned_id,
            scanned_ranges=list(cp.scanned_ranges),
        )

        if not save_checkpoint(candidate_cp):
            log.error(
                "Failed to save checkpoint after marking indirect URLs as failed due to missing Playwright!"
            )
            raise CheckpointPersistenceError(
                "Failed to save checkpoint after marking indirect URLs as failed due to missing Playwright"
            )

        cp.failed_ids = candidate_failed
        stats[S_UNRESOLVED] += len(pending)
        return

    log.info("Resolving %d indirect link(s) with Playwright …", len(pending))

    candidate_seen = set(cp.seen_ids)
    candidate_failed = set(cp.failed_ids)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=["--no-sandbox"])
        try:
            for msg_id, source_url in pending:
                resolved = await resolve_indirect_url(browser, source_url)
                if resolved:
                    try:
                        if save_url(resolved, existing_urls):
                            stats[S_SAVED] += 1
                        else:
                            stats[S_DUPLICATE] += 1
                        candidate_seen.add(msg_id)
                        candidate_failed.discard(msg_id)
                    except Exception as exc:
                        log.error("Failed to save resolved URL for message %d: %s", msg_id, exc)
                        stats[S_ERROR] += 1
                        candidate_failed.add(msg_id)
                else:
                    stats[S_UNRESOLVED] += 1
                    candidate_failed.add(msg_id)
        finally:
            await browser.close()

    candidate_cp = Checkpoint(
        version=cp.version,
        seen_ids=candidate_seen,
        failed_ids=candidate_failed,
        high_water_mark=cp.high_water_mark,
        latest_scanned_id=cp.latest_scanned_id,
        scanned_ranges=list(cp.scanned_ranges),
    )

    if not save_checkpoint(candidate_cp):
        log.error("Failed to save checkpoint after resolving indirect URLs!")
        raise CheckpointPersistenceError("Failed to save checkpoint after resolving indirect URLs")

    # Transactional update: mutate active checkpoint ONLY after persistence succeeded
    cp.seen_ids = candidate_seen
    cp.failed_ids = candidate_failed
