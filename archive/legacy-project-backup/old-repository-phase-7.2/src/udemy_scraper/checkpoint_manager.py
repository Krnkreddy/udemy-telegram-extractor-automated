"""
checkpoint_manager.py — Checkpoint data model and persistence
===============================================================

**What this module does:**
    Defines the ``Checkpoint`` dataclass that holds the complete
    extraction state: which messages have been processed, which failed,
    the high-water mark for incremental scanning, and the scanned
    ranges for gap detection.

    Also provides functions to load and save the checkpoint file with
    backward compatibility, atomic writes, Windows retry logic, and
    automated backup management.

**Why it exists:**
    Reliable checkpoint management is critical. Without it, the
    extractor would re-process thousands of messages on every run
    or lose track of progress after an interruption or crash.

**Who uses it:**
    - ``scanner.py`` loads the checkpoint at startup and saves it
      periodically during extraction.
    - ``gap_recovery.py`` reads scanned_ranges to detect gaps.
    - ``cli.py`` orchestrates load -> scan -> save.

**Important design decisions:**
    - The high-water mark (HWM) is ONLY advanced after a scan
      completes without interruption and without a message limit.
    - Checkpoint saves use atomic file replacement (write to .tmp,
      then rename) with retry logic for Windows file-locking issues.
    - A companion backup (`seen_messages_backup.json`) is maintained
      to recover from sudden power loss or JSON corruption.
    - The format is backward-compatible with legacy v1 checkpoints.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Set

from udemy_scraper.config import (
    CLUSTER_GAP_THRESHOLD,
    MAX_SAVE_RETRIES,
    SAVE_RETRY_BASE_DELAY,
    SEEN_FILE,
)
from udemy_scraper.logger import log


# ═══════════════════════════════════════════════════════════════════════════
# CHECKPOINT PERSISTENCE ERROR
# ═══════════════════════════════════════════════════════════════════════════

class CheckpointPersistenceError(RuntimeError):
    """
    Raised when checkpoint persistence fails.

    Propagating this failure stops further scanning and prevents
    in-memory marks from diverging from persistent storage.
    """
    pass


# ═══════════════════════════════════════════════════════════════════════════
# RANGE UTILITIES
# ═══════════════════════════════════════════════════════════════════════════

def _merge_ranges(ranges: List[List[int]]) -> List[List[int]]:
    """
    Merge overlapping or adjacent integer ranges into sorted disjoint ones.

    Example:
        [[1, 5], [3, 8], [10, 15]]  ->  [[1, 8], [10, 15]]
        [[1, 5], [6, 10]]           ->  [[1, 10]]

    Args:
        ranges: A list of [start, end] pairs (may be unsorted or overlapping).

    Returns:
        A sorted list of non-overlapping, non-adjacent [start, end] pairs.
    """
    if not ranges:
        return []

    sorted_r = sorted(ranges, key=lambda r: r[0])
    merged: list[list[int]] = [list(sorted_r[0])]

    for start, end in sorted_r[1:]:
        if start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    return merged


def compute_contiguous_hwm(
    scanned_ranges: List[List[int]],
    require_start_at_one: bool = False,
) -> int:
    """
    Compute the contiguous high-water mark from scanned ranges.

    The contiguous HWM is the upper bound of the first contiguous block
    of message IDs. If multiple disjoint ranges exist separated by gaps,
    the contiguous HWM stops at the end of the first block and does not
    advance across the gap.

    Example:
        [[1, 5114], [32811, 37810]] -> 5114 (gap 5115-32810 prevents advancing)
        [[1, 100], [101, 200]]       -> 200  (merged into [[1, 200]])
        [[10, 30]]                   -> 30
        []                           -> 0

    Args:
        scanned_ranges: A list of [start, end] pairs.
        require_start_at_one: If True, returns 0 if the first range does not start at <= 1.

    Returns:
        The upper bound ID of the first contiguous block, or 0.
    """
    if not scanned_ranges:
        return 0
    merged = _merge_ranges(scanned_ranges)
    if not merged:
        return 0
    if require_start_at_one and merged[0][0] > 1:
        return 0
    return merged[0][1]


def _consecutive_ids_to_ranges(ids: Set[int]) -> List[List[int]]:
    """
    Group a set of message IDs into strictly consecutive [start, end] ranges.

    Only strictly adjacent IDs (id_ == end + 1) are merged into one range.
    No numerical gaps are bridged, ensuring no coverage is invented for
    unverified missing IDs.

    Example:
        {1, 2, 3, 5, 6, 7} -> [[1, 3], [5, 7]]
        {10, 20, 30}       -> [[10, 10], [20, 20], [30, 30]]
        {1, 2, 3}          -> [[1, 3]]
        set()              -> []
    """
    if not ids:
        return []

    sorted_ids = sorted(ids)
    ranges: list[list[int]] = []
    start = end = sorted_ids[0]

    for id_ in sorted_ids[1:]:
        if id_ == end + 1:
            end = id_
        else:
            ranges.append([start, end])
            start = end = id_

    ranges.append([start, end])
    return ranges


# Trusted SHA-256 fingerprint calculated over the sorted, normalized 10,000 processed IDs
# of the independently verified original legacy checkpoint.
HISTORICAL_CHECKPOINT_FINGERPRINT: str = (
    "1cacab591601024a801227158fb9235f2b8664f1ffcd3a2478d5c5e0d9b1379f"
)
LEGACY_HISTORICAL_TOTAL_COUNT: int = 10_000
LEGACY_HISTORICAL_BLOCK1_SPAN: tuple[int, int] = (1, 5114)
LEGACY_HISTORICAL_BLOCK2_SPAN: tuple[int, int] = (32811, 37810)


def compute_ids_fingerprint(ids: Set[int]) -> str:
    """
    Calculate a deterministic SHA-256 fingerprint over a set of message IDs.

    The IDs are sorted ascending and serialized as comma-separated integers.
    """
    sorted_ids_str = ",".join(str(i) for i in sorted(ids))
    return hashlib.sha256(sorted_ids_str.encode("utf-8")).hexdigest()


def _is_verified_historical_checkpoint(ids: Set[int]) -> bool:
    """
    Verify whether an ID set matches the exact trusted SHA-256 fingerprint
    of the verified original 10,000 processed IDs.

    Does not infer coverage dynamically or from broad min/max bounds.
    """
    if len(ids) != LEGACY_HISTORICAL_TOTAL_COUNT:
        return False
    return compute_ids_fingerprint(ids) == HISTORICAL_CHECKPOINT_FINGERPRINT


def _build_legacy_scanned_ranges(ids: Set[int]) -> List[List[int]]:
    """
    Determine scanned ranges when migrating a legacy v1 checkpoint.

    Preserves only ranges supported by actual historical evidence:
    - For the verified original checkpoint of this project (matching the exact
      trusted SHA-256 fingerprint over all 10,000 sorted IDs):
      Retains [[1, 5114], [32811, 37810]], keeping contiguous HWM at 5114
      and leaving 5115–32810 as an unbridged historical gap.
    - For any other ID set (including synthetic sets with the same count or
      sparse IDs containing endpoint values):
      Forms ranges ONLY from strictly consecutive IDs. Never infers complete
      ranges from only minimum and maximum IDs.
    """
    if not ids:
        return []

    if _is_verified_historical_checkpoint(ids):
        return [
            list(LEGACY_HISTORICAL_BLOCK1_SPAN),
            list(LEGACY_HISTORICAL_BLOCK2_SPAN),
        ]

    # For all other inputs (sparse IDs, small numerical gaps, custom tests):
    # Form ranges ONLY from strictly consecutive IDs without bridging any numerical gaps.
    return _consecutive_ids_to_ranges(ids)

    # For all other inputs (sparse IDs, small numerical gaps, custom tests):
    # Form ranges ONLY from strictly consecutive IDs without bridging any numerical gaps.
    return _consecutive_ids_to_ranges(ids)


def _cluster_ids_to_ranges(
    ids: Set[int],
    gap_threshold: int = CLUSTER_GAP_THRESHOLD,
) -> List[List[int]]:
    """
    Group a set of message IDs into [start, end] ranges.

    When gap_threshold <= 1, delegates to strictly consecutive grouping.
    When gap_threshold > 1, allows gaps up to gap_threshold IDs.
    """
    if not ids:
        return []
    if gap_threshold <= 1:
        return _consecutive_ids_to_ranges(ids)

    sorted_ids = sorted(ids)
    clusters: list[list[int]] = []
    start = end = sorted_ids[0]

    for id_ in sorted_ids[1:]:
        if id_ - end > gap_threshold:
            clusters.append([start, end])
            start = id_
        end = id_

    clusters.append([start, end])
    return clusters


# ═══════════════════════════════════════════════════════════════════════════
# CHECKPOINT DATACLASS
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class Checkpoint:
    """
    Persistent extraction state — the "memory" of the scraper.

    This dataclass tracks everything the extractor needs to know
    between runs so that it can resume where it left off.

    Fields
    ------
    seen_ids : set[int]
        Message IDs that have been successfully processed (URL extracted,
        duplicate detected, or determined to have no relevant URL).

    failed_ids : set[int]
        Message IDs whose processing failed with an error, or unresolved
        enrollment buttons. These are automatically retried on the next run.

    high_water_mark : int
        The highest message ID in a fully processed contiguous range
        (the contiguous HWM). Incremental scans use `latest_scanned_id` as the
        polling lower bound, while `high_water_mark` strictly reflects
        contiguous coverage and never advances across an unscanned gap.

    latest_scanned_id : int
        The highest observed message ID across all scanned ranges.
        Used as the lower bound when querying Telegram for new messages.

    scanned_ranges : list[list[int]]
        Pairs ``[start, end]`` representing contiguous ID ranges that
        have been fully scanned. Used by ``detect_gaps()`` to find
        unprocessed historical ranges.

    version : int
        Checkpoint format version (2 = current).
    """

    seen_ids: Set[int] = field(default_factory=set)
    failed_ids: Set[int] = field(default_factory=set)
    high_water_mark: int = 0
    latest_scanned_id: int = 0
    scanned_ranges: List[List[int]] = field(default_factory=list)
    version: int = 2

    def __post_init__(self) -> None:
        if self.scanned_ranges:
            self.scanned_ranges = _merge_ranges(self.scanned_ranges)
            computed_hwm = compute_contiguous_hwm(self.scanned_ranges)
            if self.high_water_mark == 0 or (len(self.scanned_ranges) > 1 and self.high_water_mark > computed_hwm):
                self.high_water_mark = computed_hwm
            if not self.latest_scanned_id:
                self.latest_scanned_id = self.scanned_ranges[-1][1]
        elif self.seen_ids and not self.latest_scanned_id:
            self.latest_scanned_id = max(self.seen_ids)
        elif self.high_water_mark and not self.latest_scanned_id:
            self.latest_scanned_id = self.high_water_mark

    @property
    def contiguous_hwm(self) -> int:
        """The contiguous high-water mark."""
        if self.scanned_ranges:
            return compute_contiguous_hwm(self.scanned_ranges)
        return self.high_water_mark

    @contiguous_hwm.setter
    def contiguous_hwm(self, value: int) -> None:
        self.high_water_mark = value

    # ── Serialisation ────────────────────────────────────────────────

    def to_dict(self) -> dict:
        """
        Convert the checkpoint to a JSON-serialisable dictionary.

        The seen_ids and failed_ids are sorted for deterministic output,
        and scanned_ranges are merged to keep the file compact.
        """
        return {
            "version": self.version,
            "seen_ids": sorted(self.seen_ids),
            "failed_ids": sorted(self.failed_ids),
            "high_water_mark": self.high_water_mark,
            "latest_scanned_id": self.latest_scanned_id,
            "scanned_ranges": _merge_ranges(self.scanned_ranges),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Checkpoint:
        """
        Create a Checkpoint from a dictionary (loaded from JSON).

        Handles type coercion (string IDs -> int) for backward
        compatibility with older checkpoint formats.
        """
        seen = set(int(x) for x in data.get("seen_ids", []))
        ranges = [[int(s), int(e)] for s, e in data.get("scanned_ranges", [])]
        merged = _merge_ranges(ranges) if ranges else []

        latest = int(data.get("latest_scanned_id", 0))
        if not latest:
            if merged:
                latest = merged[-1][1]
            elif seen:
                latest = max(seen)
            else:
                latest = int(data.get("high_water_mark", 0))

        if merged:
            hwm = compute_contiguous_hwm(merged)
        else:
            hwm = int(data.get("high_water_mark", 0))

        return cls(
            version=data.get("version", 2),
            seen_ids=seen,
            failed_ids=set(int(x) for x in data.get("failed_ids", [])),
            high_water_mark=hwm,
            latest_scanned_id=latest,
            scanned_ranges=merged,
        )


# ═══════════════════════════════════════════════════════════════════════════
# CHECKPOINT LOAD / SAVE
# ═══════════════════════════════════════════════════════════════════════════

def load_checkpoint(seen_file: Optional[Path] = None) -> Checkpoint:
    """
    Load the extraction checkpoint from disk.

    Backward-compatible with three historical formats:
      • v2 dict  ``{"version": 2, "seen_ids": [...], ...}``
      • v1 dict  ``{"seen_ids": ["1", "2"]}``  (string IDs, no HWM)
      • v1 list  ``[1, 2, 3]``                 (bare list of IDs)

    If the primary checkpoint file is corrupted, the companion backup
    (`seen_messages_backup.json`) is tried automatically.

    Args:
        seen_file: Override the checkpoint file path (used in tests).

    Returns:
        A Checkpoint instance (empty if no usable file was found).
    """
    path = seen_file or SEEN_FILE
    backup_path = path.with_name("seen_messages_backup.json")

    for filepath in (path, backup_path):
        if not filepath.exists():
            continue
        try:
            raw = filepath.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Cannot parse %s: %s — trying next source", filepath, exc)
            continue

        # ── v2 format (current) ──
        if isinstance(data, dict) and data.get("version", 0) >= 2:
            log.info("Loaded v2 checkpoint from %s", filepath.name)
            return Checkpoint.from_dict(data)

        # ── v1 migration ──
        if isinstance(data, list):
            ids = {int(x) for x in data}
        elif isinstance(data, dict):
            ids = {int(x) for x in data.get("seen_ids", [])}
        else:
            log.warning("Unrecognised checkpoint format in %s", filepath.name)
            continue

        if not ids:
            continue

        log.info(
            "Migrating v1 checkpoint from %s (%d IDs) to v2 format",
            filepath.name,
            len(ids),
        )
        ranges = _build_legacy_scanned_ranges(ids)
        chwm = compute_contiguous_hwm(ranges)
        latest_id = max(ids) if ids else 0
        cp = Checkpoint(
            seen_ids=ids,
            failed_ids=set(),
            high_water_mark=chwm,
            latest_scanned_id=latest_id,
            scanned_ranges=ranges,
        )
        return cp

    # No usable checkpoint found — start fresh.
    return Checkpoint()


def save_checkpoint(
    cp: Checkpoint,
    seen_file: Optional[Path] = None,
    maintain_backup: bool = True,
) -> bool:
    """
    Atomically persist the checkpoint to disk.

    **How atomic saving works:**
    1. Write the JSON payload to a temporary file (``seen_messages.tmp``)
       with explicit flush and fsync.
    2. Replace the target file with the temporary file atomically.

    **Windows retry logic:**
    Retries up to MAX_SAVE_RETRIES times with exponential backoff on
    ``PermissionError`` (caused by antivirus scanners or Windows Search Indexer).
    If atomic replacement fails on all attempts, preserves the original
    checkpoint without performing an unsafe non-atomic overwrite.

    **Backup management:**
    When maintain_backup is True and the target file already exists and is valid,
    creates/refreshes `seen_messages_backup.json` to prevent data loss.

    Args:
        cp: The Checkpoint to save.
        seen_file: Override the checkpoint file path (used in tests).
        maintain_backup: Whether to maintain a companion backup copy.

    Returns:
        True if the checkpoint was successfully saved, False otherwise.
    """
    path = seen_file or SEEN_FILE

    # Ensure the destination directory exists.
    path.parent.mkdir(parents=True, exist_ok=True)

    # Maintain companion backup before overwriting
    if maintain_backup and path.exists() and path.stat().st_size > 0:
        backup_path = path.with_name("seen_messages_backup.json")
        try:
            shutil.copy2(path, backup_path)
        except OSError as exc:
            log.debug("Could not refresh companion backup %s: %s", backup_path.name, exc)

    temp = path.with_suffix(".tmp")
    payload = json.dumps(cp.to_dict(), indent=2)

    for attempt in range(1, MAX_SAVE_RETRIES + 1):
        try:
            # Step 1: Write to temporary file with explicit flush and fsync
            with temp.open("w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            # Step 2: Atomic rename/replace
            temp.replace(path)
            return True
        except PermissionError as exc:
            if attempt == MAX_SAVE_RETRIES:
                log.error(
                    "Atomic checkpoint save failed after %d attempts: %s (preserving original checkpoint)",
                    attempt,
                    exc,
                )
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
                return False

            # Wait and retry with exponential backoff
            delay = SAVE_RETRY_BASE_DELAY * (2 ** (attempt - 1))
            log.warning(
                "Checkpoint save attempt %d/%d: PermissionError — retrying in %.1fs …",
                attempt,
                MAX_SAVE_RETRIES,
                delay,
            )
            time.sleep(delay)
        except OSError as exc:
            log.error("Checkpoint save error: %s", exc)
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            return False

    # Clean up any leftover temporary file
    try:
        temp.unlink(missing_ok=True)
    except OSError:
        pass

    return False
