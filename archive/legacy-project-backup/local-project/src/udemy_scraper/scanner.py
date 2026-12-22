"""
scanner.py — Core scan loop and scan modes
=============================================

**What this module does:**
    Implements the three extraction modes:
    1. **Incremental** (default) — scans only messages newer than the
       high-water mark. This is the mode for daily scheduled runs.
    2. **Full** — scans the entire channel from oldest to newest.
       Used for the initial extraction or to rebuild the URL collection.
    3. **Fill-gaps** — detects and scans unprocessed historical ranges.

    Also implements:
    - The shared message iteration loop (``_scan_messages``).
    - Failed-message retry logic (``_retry_failed``).
    - Summary printing (``_print_summary``).

**Why it exists:**
    Keeping the scan logic separate from the CLI, checkpoint management,
    and message processing makes each piece independently testable.

**Who uses it:**
    ``cli.py`` dispatches to ``run_incremental``, ``run_full_scan``,
    or ``run_fill_gaps`` based on command-line arguments.

**Key design decisions:**
    - The high-water mark is ONLY advanced after a complete, UNLIMITED scan
      (no interruption by Ctrl+C and no --limit flag).
    - Unresolved enrollment buttons are tracked in failed_ids for retry.
    - Already-seen message IDs are skipped cheaply via set lookup.
    - Progress is saved every SAVE_INTERVAL messages.
    - Ctrl+C is handled gracefully: progress is saved before exit.
"""

from __future__ import annotations

import asyncio
import inspect
from typing import Dict, List, Optional, Set, Tuple

from telethon import TelegramClient
from telethon.errors import FloodWaitError, RPCError

from udemy_scraper.config import (
    API_HASH,
    API_ID,
    CHANNEL,
    LATEST_RUN_OUTPUT_FILE,
    SAVE_INTERVAL,
    SESSION_NAME,
    S_DUPLICATE,
    S_ERROR,
    S_INDIRECT,
    S_NO_LINK,
    S_SAVED,
    S_UNRESOLVED,
)
from udemy_scraper.checkpoint_manager import (
    Checkpoint,
    CheckpointPersistenceError,
    _cluster_ids_to_ranges,
    _consecutive_ids_to_ranges,
    _merge_ranges,
    compute_contiguous_hwm,
    save_checkpoint,
)
from udemy_scraper.gap_recovery import detect_gaps
from udemy_scraper.logger import log
from udemy_scraper.message_processor import make_stats, process_message
from udemy_scraper.telegram_client import connect
from udemy_scraper.url_resolver import resolve_pending


# ═══════════════════════════════════════════════════════════════════════════
# GRACEFUL SHUTDOWN FLAG
# ═══════════════════════════════════════════════════════════════════════════

_shutdown_requested: bool = False


def request_shutdown() -> None:
    """Called by the signal handler to request a graceful shutdown."""
    global _shutdown_requested
    _shutdown_requested = True


def is_shutdown_requested() -> bool:
    """Check whether a shutdown has been requested."""
    return _shutdown_requested


# ═══════════════════════════════════════════════════════════════════════════
# RANGE COVERAGE UTILITIES
# ═══════════════════════════════════════════════════════════════════════════

def _split_range_excluding_failed(
    start: int, end: int, failed_ids: Set[int]
) -> List[List[int]]:
    """
    Split the range [start, end] into contiguous sub-ranges that exclude any failed_ids.

    Ensures that any message ID with S_ERROR, S_UNRESOLVED, or unverified
    status is completely excluded from completed scanned coverage.

    Example:
        start=101, end=110, failed_ids={105}
        -> [[101, 104], [106, 110]]

        start=101, end=105, failed_ids={101}
        -> [[102, 105]]

        start=101, end=105, failed_ids={101, 102, 103, 104, 105}
        -> []
    """
    if start > end:
        return []

    failed_in_span = sorted(fid for fid in failed_ids if start <= fid <= end)
    if not failed_in_span:
        return [[start, end]]

    sub_ranges: List[List[int]] = []
    curr_start = start
    for fid in failed_in_span:
        if fid > curr_start:
            sub_ranges.append([curr_start, fid - 1])
        curr_start = fid + 1
    if curr_start <= end:
        sub_ranges.append([curr_start, end])
    return sub_ranges


# ═══════════════════════════════════════════════════════════════════════════
# CORE SCAN LOOP
# ═══════════════════════════════════════════════════════════════════════════

async def _scan_messages(
    client: TelegramClient,
    entity,
    cp: Checkpoint,
    existing_urls: Set[str],
    stats: Dict[str, int],
    pending: List[Tuple[int, str]],
    *,
    iter_kwargs: dict,
    mode_label: str,
) -> bool:
    """
    Iterate over Telegram messages and process each one.

    This is the inner loop shared by all scan modes. It:
    1. Skips already-seen messages (fast O(1) set lookup).
    2. Calls ``process_message()`` for each new message.
    3. Updates the checkpoint and saves periodically.
    4. Respects the shutdown flag for graceful Ctrl+C handling.

    Args:
        client: Connected TelegramClient.
        entity: The Telegram channel entity.
        cp: The checkpoint (modified in place).
        existing_urls: Set of already-saved URLs.
        stats: Statistics counter (modified in place).
        pending: List to append indirect URLs to.
        iter_kwargs: Keyword arguments for ``client.iter_messages()``.
        mode_label: Human-readable label for log messages.

    Returns:
        True if the scan completed without interruption or early shutdown.
    """
    unsaved = 0
    scan_complete = True

    async for message in client.iter_messages(entity, **iter_kwargs):
        # Check for graceful shutdown (Ctrl+C).
        if _shutdown_requested:
            log.info("Shutdown requested — stopping %s", mode_label)
            scan_complete = False
            break

        # Skip empty or invalid messages.
        if not message or not message.id:
            continue

        msg_id: int = message.id

        # Skip messages that have already been processed.
        if msg_id in cp.seen_ids:
            continue

        stats["visited"] += 1

        # Process the message: extract URL, check for indirect links, etc.
        _, indirect_url, status = process_message(message, existing_urls)
        stats[status] += 1

        # Update the checkpoint based on the processing result.
        if status in (S_SAVED, S_DUPLICATE, S_NO_LINK):
            cp.seen_ids.add(msg_id)
            cp.failed_ids.discard(msg_id)
            unsaved += 1
        elif status == S_INDIRECT:
            # Treat indirect URLs as unresolved until resolution has completed successfully
            pending.append((msg_id, indirect_url))
            cp.failed_ids.add(msg_id)
            unsaved += 1
            log.info(
                "Queued indirect link (message %d): %s — tracked in failed_ids until resolved",
                msg_id,
                indirect_url,
            )
        elif status == S_UNRESOLVED:
            # Enroll button with no accessible URL.
            # Track in failed_ids so it is retried during future runs.
            log.warning("Unresolved enroll button (message %d) — tracked for retry", msg_id)
            cp.failed_ids.add(msg_id)
            unsaved += 1
        elif status == S_ERROR:
            # Processing failed — track for retry on the next run.
            cp.failed_ids.add(msg_id)
            unsaved += 1

        # Save checkpoint periodically to limit data loss on crash.
        if unsaved >= SAVE_INTERVAL:
            if not save_checkpoint(cp):
                log.error("Periodic checkpoint save failed — aborting scan to prevent state divergence!")
                scan_complete = False
                raise CheckpointPersistenceError("Periodic checkpoint save failed in message scan")
            unsaved = 0

        # Log progress every 500 messages.
        if stats["visited"] % 500 == 0:
            log.info("Progress: %d messages processed", stats["visited"])

    # Flush remaining unsaved progress.
    if unsaved > 0:
        if not save_checkpoint(cp):
            log.error("Final checkpoint flush failed — marking scan incomplete!")
            scan_complete = False
            raise CheckpointPersistenceError("Final checkpoint flush failed in message scan")

    return scan_complete


# ═══════════════════════════════════════════════════════════════════════════
# RETRY PREVIOUSLY FAILED MESSAGES
# ═══════════════════════════════════════════════════════════════════════════

async def _retry_failed(
    client: TelegramClient,
    entity,
    cp: Checkpoint,
    existing_urls: Set[str],
    stats: Dict[str, int],
    pending: List[Tuple[int, str]],
) -> None:
    """
    Re-process messages whose IDs are in ``cp.failed_ids``.

    Failed messages are fetched by ID using Telegram's ``get_messages``
    API (which accepts up to 100 IDs per call) and re-processed.

    - Deleted messages are silently moved from failed to seen.
    - Successfully processed messages are moved from failed to seen.
    - Messages that fail again stay in failed_ids.

    Args:
        client: Connected TelegramClient.
        entity: The Telegram channel entity.
        cp: The checkpoint (modified in place).
        existing_urls: Set of already-saved URLs.
        stats: Statistics counter (modified in place).
        pending: List to append indirect URLs to.
    """
    if not cp.failed_ids:
        return

    to_retry = sorted(cp.failed_ids)
    log.info("Retrying %d previously failed message(s) …", len(to_retry))

    candidate_seen = set(cp.seen_ids)
    candidate_failed = set(cp.failed_ids)
    candidate_ranges = [list(r) for r in cp.scanned_ranges]
    retried = recovered = 0

    # Telegram accepts up to 100 IDs per get_messages call.
    for i in range(0, len(to_retry), 100):
        batch_ids = to_retry[i : i + 100]
        try:
            messages = await client.get_messages(entity, ids=batch_ids)
        except RPCError as exc:
            log.warning("Could not fetch retry batch: %s", exc)
            continue

        for msg_id, message in zip(batch_ids, messages):
            retried += 1
            if message is None:
                # Message was confirmed deleted from Telegram (get_messages returned None)
                candidate_failed.discard(msg_id)
                candidate_seen.add(msg_id)
                candidate_ranges.append([msg_id, msg_id])
                recovered += 1
                continue

            _, indirect_url, status = process_message(message, existing_urls)

            if status in (S_SAVED, S_DUPLICATE, S_NO_LINK):
                candidate_seen.add(msg_id)
                candidate_failed.discard(msg_id)
                candidate_ranges.append([msg_id, msg_id])
                recovered += 1
                stats[status] += 1
            elif status == S_INDIRECT:
                pending.append((msg_id, indirect_url))
                candidate_failed.add(msg_id)
                stats[S_INDIRECT] += 1
            # S_ERROR / S_UNRESOLVED -> keep in candidate_failed

    if recovered > 0:
        candidate_ranges = _merge_ranges(candidate_ranges)
        candidate_hwm = compute_contiguous_hwm(candidate_ranges)
        candidate_latest = max(cp.latest_scanned_id, candidate_ranges[-1][1]) if candidate_ranges else cp.latest_scanned_id
    else:
        candidate_ranges = cp.scanned_ranges
        candidate_hwm = cp.high_water_mark
        candidate_latest = cp.latest_scanned_id

    if retried:
        candidate_cp = Checkpoint(
            version=cp.version,
            seen_ids=candidate_seen,
            failed_ids=candidate_failed,
            high_water_mark=candidate_hwm,
            latest_scanned_id=candidate_latest,
            scanned_ranges=candidate_ranges,
        )
        log.info("Retry complete: %d retried, %d recovered", retried, recovered)
        if not save_checkpoint(candidate_cp):
            log.error("Failed to save checkpoint during failed message retry!")
            raise CheckpointPersistenceError("Failed to save checkpoint during failed message retry")

        # Transactional update: mutate active checkpoint ONLY after persistence succeeded
        cp.seen_ids = candidate_seen
        cp.failed_ids = candidate_failed
        cp.high_water_mark = candidate_hwm
        cp.latest_scanned_id = candidate_latest
        cp.scanned_ranges = candidate_ranges


# ═══════════════════════════════════════════════════════════════════════════
# SUMMARY
# ═══════════════════════════════════════════════════════════════════════════

def _print_summary(
    stats: Dict[str, int],
    existing_urls: Set[str],
    cp: Checkpoint,
) -> None:
    """Print a formatted summary of the extraction run."""
    log.info("═" * 55)
    log.info("FINAL SUMMARY")
    log.info("  visited:               %d", stats.get("visited", 0))
    log.info("  saved:                 %d", stats.get(S_SAVED, 0))
    log.info("  duplicates:            %d", stats.get(S_DUPLICATE, 0))
    log.info("  no_link:               %d", stats.get(S_NO_LINK, 0))
    log.info("  queued_for_resolution: %d", stats.get(S_INDIRECT, 0))
    log.info("  unresolved:            %d", stats.get(S_UNRESOLVED, 0))
    log.info("  errors:                %d", stats.get(S_ERROR, 0))
    log.info("  ─────────────────────────────")
    log.info("  new_urls_this_run:     %d", stats.get(S_SAVED, 0))
    log.info("  latest_run_file:       %s", LATEST_RUN_OUTPUT_FILE)
    log.info("  total_unique_urls:     %d", len(existing_urls))
    log.info("  high_water_mark:       %d", cp.high_water_mark)
    log.info("  seen_ids:              %d", len(cp.seen_ids))
    log.info("  failed_ids:            %d", len(cp.failed_ids))
    log.info("  scanned_ranges:        %s", _merge_ranges(cp.scanned_ranges))
    log.info("═" * 55)


# ═══════════════════════════════════════════════════════════════════════════
# SCAN MODES
# ═══════════════════════════════════════════════════════════════════════════

async def _acquire_client(
    client: Optional[TelegramClient],
) -> Tuple[TelegramClient, bool]:
    """Return ``(client, owns_client)``, connecting only when no client was handed in."""
    if client is not None:
        return client, False
    return await connect(SESSION_NAME, API_ID, API_HASH), True


async def _release_owned_client(client: Optional[TelegramClient], owns_client: bool) -> None:
    """Disconnect ``client`` strictly when owned by the scanner call itself."""
    if not owns_client or client is None:
        return
    disconnect_fn = getattr(client, "disconnect", None)
    if disconnect_fn is None:
        return
    result = disconnect_fn()
    if inspect.isawaitable(result):
        await result


async def run_incremental(
    cp: Checkpoint,
    existing_urls: Set[str],
    *,
    limit: Optional[int] = None,
    channel: Optional[str] = None,
    client: Optional[TelegramClient] = None,
) -> Checkpoint:
    """
    **Default mode** — scan messages newer than the high-water mark.

    **How it works:**
    1. Retry previously failed messages.
    2. Fetch messages with ``min_id=high_water_mark`` so Telegram
       only returns messages the extractor has not yet checked.
    3. Process each message (extract URL, save, track).
    4. On complete, UNLIMITED scan, advance the high-water mark.
    5. Resolve indirect URLs via Playwright.

    **Why HWM only advances on complete, unlimited scans:**
    If the scan is limited (--limit N) or interrupted (Ctrl+C), we cannot
    guarantee that all messages up to the highest ID were fetched. Leaving
    the HWM unchanged ensures subsequent runs re-query the range without
    skipping messages.

    Args:
        cp: The checkpoint.
        existing_urls: Set of already-saved URLs.
        limit: Maximum number of messages to scan (optional).
        channel: Override the target channel (optional).

    Returns:
        The updated Checkpoint.
    """
    target_channel = channel or CHANNEL
    stats = make_stats()
    pending: list[tuple[int, str]] = []
    scan_complete = False
    old_hwm = cp.high_water_mark

    log.info("═" * 55)
    log.info("INCREMENTAL SCAN")
    log.info("  high_water_mark: %d", cp.high_water_mark)
    log.info("  seen_ids: %d", len(cp.seen_ids))
    log.info("  failed_ids: %d", len(cp.failed_ids))
    log.info("  existing_urls: %d", len(existing_urls))
    if limit is not None:
        log.info("  limit: %d (HWM will NOT advance on limited scan)", limit)
    log.info("═" * 55)

    if cp.high_water_mark == 0:
        log.warning(
            "No checkpoint found — this run will scan ALL messages in @%s. "
            "Consider using --full for the initial extraction.",
            target_channel,
        )

    active_client, owns_client = await _acquire_client(client)
    try:
        entity = await active_client.get_entity(target_channel)

        # 1. Retry previously failed messages.
        await _retry_failed(active_client, entity, cp, existing_urls, stats, pending)

        # 2. Build iteration parameters.
        # Use latest_scanned_id (highest observed ID) as the lower bound for
        # incremental polling so historical gaps are NOT queried daily.
        poll_lower_bound = cp.latest_scanned_id or (
            cp.scanned_ranges[-1][1] if cp.scanned_ranges else cp.high_water_mark
        )
        iter_kwargs: dict = {}
        if poll_lower_bound > 0:
            iter_kwargs["min_id"] = poll_lower_bound
        if limit is not None:
            iter_kwargs["limit"] = limit

        old_hwm = cp.high_water_mark
        old_latest = poll_lower_bound

        # 3. Scan new messages.
        scan_complete = await _scan_messages(
            active_client, entity, cp, existing_urls, stats, pending,
            iter_kwargs=iter_kwargs,
            mode_label="incremental scan",
        )

    except FloodWaitError as exc:
        log.warning("Telegram flood wait: %d seconds", exc.seconds)
        await asyncio.sleep(exc.seconds + 1)
    except RPCError as exc:
        log.error("Telegram API error: %s", exc)
    finally:
        await _release_owned_client(active_client, owns_client)

    # 4. Resolve indirect URLs with Playwright (if any) BEFORE updating coverage
    await resolve_pending(pending, cp, existing_urls, stats)
    pending.clear()

    # 5. Update marks ONLY on complete, UNLIMITED scans.
    # Exclude failed/unresolved IDs from completed scanned ranges.
    if scan_complete and limit is None:
        new_visited = {mid for mid in (cp.seen_ids | cp.failed_ids) if mid > old_latest}
        if new_visited:
            new_max = max(new_visited)
            new_intervals = _split_range_excluding_failed(
                old_latest + 1 if old_latest > 0 else 1,
                new_max,
                cp.failed_ids,
            )
            candidate_ranges = _merge_ranges(cp.scanned_ranges + new_intervals)
            candidate_hwm = compute_contiguous_hwm(candidate_ranges)
            candidate_latest = max(cp.latest_scanned_id, new_max)

            # Persist candidate state BEFORE updating in-memory marks
            candidate_cp = Checkpoint(
                version=cp.version,
                seen_ids=cp.seen_ids,
                failed_ids=cp.failed_ids,
                high_water_mark=candidate_hwm,
                latest_scanned_id=candidate_latest,
                scanned_ranges=candidate_ranges,
            )
            if not save_checkpoint(candidate_cp):
                log.error("Failed to persist advanced checkpoint marks in incremental scan!")
                raise CheckpointPersistenceError(
                    "Failed to persist advanced checkpoint marks in incremental scan"
                )

            # Update memory state ONLY after persistence succeeded
            cp.scanned_ranges = candidate_ranges
            cp.high_water_mark = candidate_hwm
            cp.latest_scanned_id = candidate_latest
    elif limit is not None:
        log.info(
            "Scan was limited (--limit %d); high-water mark preserved at %d",
            limit,
            old_hwm,
        )

    # 6. Final checkpoint and summary.
    if not save_checkpoint(cp):
        log.error("Final checkpoint save failed in incremental scan!")
        raise CheckpointPersistenceError("Final checkpoint save failed in incremental scan")

    _print_summary(stats, existing_urls, cp)
    return cp


async def run_full_scan(
    cp: Checkpoint,
    existing_urls: Set[str],
    *,
    limit: Optional[int] = None,
    channel: Optional[str] = None,
    client: Optional[TelegramClient] = None,
) -> Checkpoint:
    """
    **Full mode** — scan the entire channel from oldest to newest.

    Uses ``reverse=True`` so the scan proceeds in chronological order.
    Already-seen messages are skipped cheaply via set look-up.

    After a successful UNLIMITED full scan, scanned_ranges is rebuilt from
    the complete seen_ids set to ensure accuracy.

    Args:
        cp: The checkpoint.
        existing_urls: Set of already-saved URLs.
        limit: Maximum number of messages to scan (optional).
        channel: Override the target channel (optional).

    Returns:
        The updated Checkpoint.
    """
    target_channel = channel or CHANNEL
    stats = make_stats()
    pending: list[tuple[int, str]] = []
    scan_complete = False

    log.info("═" * 55)
    log.info("FULL HISTORICAL SCAN")
    log.info("  seen_ids: %d", len(cp.seen_ids))
    log.info("  failed_ids: %d", len(cp.failed_ids))
    log.info("  existing_urls: %d", len(existing_urls))
    if limit is not None:
        log.info("  limit: %d (partial full scan)", limit)
    log.info("═" * 55)

    active_client, owns_client = await _acquire_client(client)
    try:
        entity = await active_client.get_entity(target_channel)

        # Retry previously failed messages first.
        await _retry_failed(active_client, entity, cp, existing_urls, stats, pending)

        iter_kwargs: dict = {"reverse": True}
        if limit is not None:
            iter_kwargs["limit"] = limit

        scan_complete = await _scan_messages(
            active_client, entity, cp, existing_urls, stats, pending,
            iter_kwargs=iter_kwargs,
            mode_label="full scan",
        )

    except FloodWaitError as exc:
        log.warning("Telegram flood wait: %d seconds", exc.seconds)
        await asyncio.sleep(exc.seconds + 1)
    except RPCError as exc:
        log.error("Telegram API error: %s", exc)
    finally:
        await _release_owned_client(active_client, owns_client)

    # Resolve any queued indirect URLs BEFORE calculating full coverage
    await resolve_pending(pending, cp, existing_urls, stats)
    pending.clear()

    # After a successful, UNLIMITED full scan, update coverage
    if scan_complete and limit is None and cp.seen_ids:
        # Rebuild scanned_ranges from strictly consecutive seen_ids
        candidate_ranges = _merge_ranges(_consecutive_ids_to_ranges(cp.seen_ids))
        candidate_hwm = compute_contiguous_hwm(candidate_ranges)
        candidate_latest = max(cp.seen_ids)

        candidate_cp = Checkpoint(
            version=cp.version,
            seen_ids=cp.seen_ids,
            failed_ids=cp.failed_ids,
            high_water_mark=candidate_hwm,
            latest_scanned_id=candidate_latest,
            scanned_ranges=candidate_ranges,
        )
        if not save_checkpoint(candidate_cp):
            log.error("Failed to persist checkpoint after full scan!")
            raise CheckpointPersistenceError("Failed to persist checkpoint after full scan")

        cp.scanned_ranges = candidate_ranges
        cp.high_water_mark = candidate_hwm
        cp.latest_scanned_id = candidate_latest
    elif limit is not None:
        log.info("Full scan was limited (--limit %d); scanned_ranges not fully overwritten", limit)

    # Final checkpoint save and summary
    if not save_checkpoint(cp):
        log.error("Final checkpoint save failed in full scan!")
        raise CheckpointPersistenceError("Final checkpoint save failed in full scan")

    _print_summary(stats, existing_urls, cp)
    return cp


async def run_fill_gaps(
    cp: Checkpoint,
    existing_urls: Set[str],
    *,
    channel: Optional[str] = None,
    client: Optional[TelegramClient] = None,
) -> Checkpoint:
    """
    **Gap-recovery mode** — scan unprocessed ID ranges between scanned blocks.

    Each gap is queried with ``min_id`` / ``max_id`` so that only the
    missing range is fetched from Telegram. Once a gap is completely
    scanned, it is recorded in ``scanned_ranges``, leaving any uncompleted
    gaps discoverable for subsequent runs.

    Args:
        cp: The checkpoint.
        existing_urls: Set of already-saved URLs.
        channel: Override the target channel (optional).

    Returns:
        The updated Checkpoint.
    """
    target_channel = channel or CHANNEL
    gaps = detect_gaps(cp)

    if not gaps:
        log.info("No gaps detected.")
        log.info("  scanned_ranges: %s", _merge_ranges(cp.scanned_ranges))
        log.info("  high_water_mark: %d", cp.high_water_mark)
        return cp

    total_ids = sum(e - s + 1 for s, e in gaps)
    log.info("═" * 55)
    log.info("GAP RECOVERY")
    log.info("  %d gap(s) covering ~%d message IDs", len(gaps), total_ids)
    for start, end in gaps:
        log.info("    gap %d – %d  (%d IDs)", start, end, end - start + 1)
    log.info("  seen_ids: %d", len(cp.seen_ids))
    log.info("  existing_urls: %d", len(existing_urls))
    log.info("═" * 55)

    stats = make_stats()
    pending: list[tuple[int, str]] = []

    active_client, owns_client = await _acquire_client(client)
    try:
        entity = await active_client.get_entity(target_channel)

        for gap_start, gap_end in gaps:
            if _shutdown_requested:
                break

            log.info("Scanning gap %d – %d …", gap_start, gap_end)

            gap_complete = await _scan_messages(
                active_client, entity, cp, existing_urls, stats, pending,
                iter_kwargs={
                    "min_id": gap_start - 1,
                    "max_id": gap_end + 1,
                    "reverse": True,
                },
                mode_label=f"gap {gap_start}–{gap_end}",
            )

            # Resolve any indirect URLs queued for this gap before recording coverage
            await resolve_pending(pending, cp, existing_urls, stats)
            pending.clear()

            # Record range ONLY when fully completed without interruption.
            # Exclude any failed or unresolved IDs from completed coverage.
            if gap_complete and not _shutdown_requested:
                completed_intervals = _split_range_excluding_failed(
                    gap_start, gap_end, cp.failed_ids
                )
                if completed_intervals:
                    candidate_ranges = _merge_ranges(cp.scanned_ranges + completed_intervals)
                    candidate_hwm = compute_contiguous_hwm(candidate_ranges)
                    candidate_latest = max(cp.latest_scanned_id, candidate_ranges[-1][1])

                    candidate_cp = Checkpoint(
                        version=cp.version,
                        seen_ids=cp.seen_ids,
                        failed_ids=cp.failed_ids,
                        high_water_mark=candidate_hwm,
                        latest_scanned_id=candidate_latest,
                        scanned_ranges=candidate_ranges,
                    )
                    if not save_checkpoint(candidate_cp):
                        log.error("Failed to persist checkpoint for gap %d–%d!", gap_start, gap_end)
                        raise CheckpointPersistenceError(
                            f"Failed to persist checkpoint for gap {gap_start}–{gap_end}"
                        )

                    cp.scanned_ranges = candidate_ranges
                    cp.high_water_mark = candidate_hwm
                    cp.latest_scanned_id = candidate_latest
                    log.info(
                        "Gap %d–%d processed; contiguous HWM is now %d",
                        gap_start,
                        gap_end,
                        cp.high_water_mark,
                    )
            elif not gap_complete:
                log.warning("Gap %d–%d interrupted — range not marked complete", gap_start, gap_end)

    except FloodWaitError as exc:
        log.warning("Telegram flood wait: %d seconds", exc.seconds)
        await asyncio.sleep(exc.seconds + 1)
    except RPCError as exc:
        log.error("Telegram API error: %s", exc)
    finally:
        await _release_owned_client(active_client, owns_client)

    if not save_checkpoint(cp):
        log.error("Final checkpoint save failed in gap recovery!")
        raise CheckpointPersistenceError("Final checkpoint save failed in gap recovery")

    _print_summary(stats, existing_urls, cp)
    return cp
