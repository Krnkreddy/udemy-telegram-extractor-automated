"""
udemy_link_manager/services/link_loader.py — Safe link source loading
=====================================================================

Loads course URLs from text files (permanent archive, latest run, or custom files)
without modifying the source files, performs duplicate detection, validates URLs,
and cross-references against the persistent tracking database.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from udemy_link_manager.config import LATEST_RUN_FILE, PERMANENT_ARCHIVE_FILE
from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import DashboardStats, LinkItem, LinkStatus
from udemy_link_manager.services.link_normalizer import (
    canonicalize_url,
    extract_coupon_code,
    extract_course_slug,
)
from udemy_link_manager.services.link_validator import validate_udemy_url


class SourceLoadError(Exception):
    """Raised when a URL source file cannot be read or validated safely."""


class LinkLoader:
    """Loads and parses Udemy course URLs from designated sources."""

    def __init__(self, db: Optional[TrackingDatabase] = None):
        self.db = db or TrackingDatabase()

    def load_from_path(
        self,
        file_path: Path,
        source_name: Optional[str] = None,
    ) -> Tuple[List[LinkItem], DashboardStats]:
        """
        Load URLs from a single file path without modifying it.

        Args:
            file_path: Absolute or relative Path to the .txt file.
            source_name: Optional label for the source (e.g. 'permanent', 'latest_run').

        Returns:
            Tuple of (list of LinkItems, DashboardStats aggregate).
        """
        source_label = source_name or file_path.name
        if not file_path.exists():
            return [], DashboardStats()

        try:
            content = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            # Fallback with error handling for legacy encoding
            content = file_path.read_text(encoding="utf-8", errors="replace")

        lines = [line.strip() for line in content.splitlines() if line.strip()]
        return self._process_raw_lines(lines, source_label)

    def load_permanent_archive(self) -> Tuple[List[LinkItem], DashboardStats]:
        """Load links from the permanent archive (udemy_links.txt)."""
        return self.load_from_path(PERMANENT_ARCHIVE_FILE, source_name="Permanent Archive")

    def load_latest_run(self) -> Tuple[List[LinkItem], DashboardStats]:
        """Load links from the latest-run file (latest_run_links.txt)."""
        return self.load_from_path(LATEST_RUN_FILE, source_name="Latest Run")

    def load_combined(self) -> Tuple[List[LinkItem], DashboardStats]:
        """
        Load links from both permanent archive and latest-run files,
        deduplicating across them without modifying either file.
        """
        lines: List[str] = []
        if PERMANENT_ARCHIVE_FILE.exists():
            try:
                p_content = PERMANENT_ARCHIVE_FILE.read_text(encoding="utf-8")
                lines.extend(line.strip() for line in p_content.splitlines() if line.strip())
            except Exception:
                pass

        if LATEST_RUN_FILE.exists():
            try:
                l_content = LATEST_RUN_FILE.read_text(encoding="utf-8")
                lines.extend(line.strip() for line in l_content.splitlines() if line.strip())
            except Exception:
                pass

        return self._process_raw_lines(lines, source_label="Combined (Archive + Latest)")

    @staticmethod
    def _read_lines_strict(file_path: Path) -> List[str]:
        """
        Read non-empty UTF-8 lines strictly without altering the source file.

        Raises SourceLoadError if missing, unreadable, binary, or invalid UTF-8.
        """
        if not file_path.exists():
            raise SourceLoadError(f"Source file not found: {file_path}")
        if not file_path.is_file():
            raise SourceLoadError(f"Source path is not a file: {file_path}")
        try:
            raw_bytes = file_path.read_bytes()
        except OSError as exc:
            raise SourceLoadError(f"Could not read '{file_path.name}': {exc}") from exc

        if b"\x00" in raw_bytes:
            raise SourceLoadError(f"Source file '{file_path.name}' contains binary/corrupted bytes.")

        try:
            content = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise SourceLoadError(f"Source file '{file_path.name}' is not valid UTF-8 text: {exc}") from exc

        return [line.strip() for line in content.splitlines() if line.strip()]

    def load_source_snapshot(
        self,
        source_type: str,
        custom_path: Optional[Path] = None,
    ) -> Tuple[List[LinkItem], DashboardStats]:
        """
        Validate and build a fresh snapshot for safe user-triggered reload without
        mutating existing in-memory models, source files, or tracking DB records.
        """
        if source_type == "permanent":
            lines = self._read_lines_strict(PERMANENT_ARCHIVE_FILE)
            return self._process_raw_lines(lines, source_label="Permanent Archive")
        if source_type == "latest_run":
            lines = self._read_lines_strict(LATEST_RUN_FILE)
            return self._process_raw_lines(lines, source_label="Latest Run")
        if source_type == "combined":
            if not PERMANENT_ARCHIVE_FILE.exists() and not LATEST_RUN_FILE.exists():
                raise SourceLoadError("Neither permanent archive nor latest-run file exists.")
            lines: List[str] = []
            if PERMANENT_ARCHIVE_FILE.exists():
                lines.extend(self._read_lines_strict(PERMANENT_ARCHIVE_FILE))
            if LATEST_RUN_FILE.exists():
                lines.extend(self._read_lines_strict(LATEST_RUN_FILE))
            return self._process_raw_lines(lines, source_label="Combined (Archive + Latest)")
        if source_type == "custom" and custom_path is not None:
            lines = self._read_lines_strict(custom_path)
            return self._process_raw_lines(lines, source_label=custom_path.name)
        raise SourceLoadError(f"No readable source path configured for '{source_type}'.")

    def _process_raw_lines(
        self,
        lines: List[str],
        source_label: str,
    ) -> Tuple[List[LinkItem], DashboardStats]:
        """Process and classify raw URL strings against the tracking DB."""
        tracking_map = self.db.get_all_opened_map()

        items: List[LinkItem] = []
        seen_in_load: set[str] = set()

        stats = DashboardStats()

        for idx, raw_url in enumerate(lines, start=1):
            is_valid, reason = validate_udemy_url(raw_url)
            if not is_valid:
                item = LinkItem(
                    index=idx,
                    original_url=raw_url,
                    canonical_url=raw_url,
                    course_slug=extract_course_slug(raw_url),
                    coupon_code=extract_coupon_code(raw_url),
                    status=LinkStatus.INVALID,
                    source=source_label,
                    error_message=reason,
                )
                items.append(item)
                stats.invalid += 1
                continue

            canonical = canonicalize_url(raw_url)

            # Check duplicate within this loaded source
            if canonical in seen_in_load:
                item = LinkItem(
                    index=idx,
                    original_url=raw_url,
                    canonical_url=canonical,
                    course_slug=extract_course_slug(raw_url),
                    coupon_code=extract_coupon_code(raw_url),
                    status=LinkStatus.DUPLICATE,
                    source=source_label,
                    error_message="Duplicate in current source",
                )
                items.append(item)
                stats.duplicates += 1
                continue

            seen_in_load.add(canonical)
            stats.total_valid += 1

            # Check persistent tracking database
            tracked_record = tracking_map.get(canonical)
            if tracked_record:
                op_status = tracked_record.get("opening_status", "")
                first_opened = tracked_record.get("first_opened_at")
                last_opened = tracked_record.get("last_opened_at")
                last_error = tracked_record.get("last_error")
                is_fav = bool(tracked_record.get("is_favorite", 0))
                tags_val = tracked_record.get("tags") or ""
                notes_val = tracked_record.get("notes") or ""

                if is_fav:
                    stats.favorites += 1

                if op_status == "launch_requested":
                    status = LinkStatus.OPENED
                    stats.opened += 1
                elif op_status == "skipped":
                    status = LinkStatus.SKIPPED
                    stats.skipped += 1
                elif op_status == "launch_failed":
                    status = LinkStatus.FAILED
                    stats.failed += 1
                else:
                    status = LinkStatus.REMAINING
                    stats.remaining += 1

                item = LinkItem(
                    index=idx,
                    original_url=raw_url,
                    canonical_url=canonical,
                    course_slug=extract_course_slug(raw_url),
                    coupon_code=extract_coupon_code(raw_url),
                    status=status,
                    source=source_label,
                    first_opened_at=first_opened if first_opened else None,
                    last_opened_at=last_opened if last_opened else None,
                    error_message=last_error,
                    is_favorite=is_fav,
                    tags=tags_val,
                    notes=notes_val,
                )
            else:
                item = LinkItem(
                    index=idx,
                    original_url=raw_url,
                    canonical_url=canonical,
                    course_slug=extract_course_slug(raw_url),
                    coupon_code=extract_coupon_code(raw_url),
                    status=LinkStatus.REMAINING,
                    source=source_label,
                )
                stats.remaining += 1

            items.append(item)

        return items, stats
