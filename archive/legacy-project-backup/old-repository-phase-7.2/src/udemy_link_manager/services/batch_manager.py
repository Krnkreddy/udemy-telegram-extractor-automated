"""
udemy_link_manager/services/batch_manager.py — Batch coordination service
=========================================================================

Orchestrates batch selection, validation of eligible links, and execution
of background workers while keeping dashboard statistics synchronized.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from udemy_link_manager.database.tracking_db import TrackingDatabase, get_date_range_bounds
from udemy_link_manager.models import DashboardStats, EventType, LinkItem, LinkStatus, UrlOpeningEvent
from udemy_link_manager.services.browser_service import BrowserLauncherInterface
from udemy_link_manager.services.link_normalizer import (
    canonicalize_url,
    extract_coupon_code,
    extract_course_slug,
)
from udemy_link_manager.workers.opening_worker import OpeningWorker


class BatchManager:
    """Manages link batching and background launch lifecycle."""

    def __init__(self, db: Optional[TrackingDatabase] = None):
        self.db = db or TrackingDatabase()
        self.items: List[LinkItem] = []
        self.stats = DashboardStats()
        self.active_worker: Optional[OpeningWorker] = None
        self._worker_generation: int = 0

    @property
    def worker_generation(self) -> int:
        """Current monotonically increasing worker generation identifier."""
        return self._worker_generation

    def set_items(self, items: List[LinkItem], stats: DashboardStats) -> None:
        """Replace current items and stats (e.g. after loading a source)."""
        self.items = list(items)
        self.stats = stats

    def get_eligible_remaining(self) -> List[LinkItem]:
        """Return all links currently eligible for batch opening."""
        return [item for item in self.items if item.is_eligible_for_batch]

    def get_next_batch(self, count: int) -> List[LinkItem]:
        """
        Return up to `count` eligible unopened links.

        If count is less than 1, returns empty list.
        """
        if count <= 0:
            return []
        eligible = self.get_eligible_remaining()
        return eligible[:count]

    def get_items_by_indices(self, row_indices: List[int]) -> List[LinkItem]:
        """Return items matching the specified row indices."""
        result: List[LinkItem] = []
        for idx in row_indices:
            if 0 <= idx < len(self.items):
                result.append(self.items[idx])
        return result

    def start_batch(
        self,
        items: List[LinkItem],
        delay_seconds: float = 1.0,
        event_type: EventType = EventType.INITIAL_BATCH,
        launcher: Optional[BrowserLauncherInterface] = None,
    ) -> OpeningWorker:
        """
        Instantiate and start an OpeningWorker for the given items.

        Raises RuntimeError if a batch is already active.
        """
        if self.is_busy():
            raise RuntimeError("A batch operation is already in progress.")

        from udemy_link_manager.ui.analytics_models import AbandonedWorkerReaper
        if AbandonedWorkerReaper.is_shutting_down():
            raise RuntimeError("Cannot start batch: application shutdown in progress.")

        self._worker_generation += 1
        current_gen = self._worker_generation

        worker = OpeningWorker(
            items=items,
            delay_seconds=delay_seconds,
            event_type=event_type,
            db=self.db,
            launcher=launcher,
        )
        worker.worker_generation = current_gen

        def _on_worker_finished(w: OpeningWorker = worker, gen: int = current_gen) -> None:
            # Safe cleanup: only clear if active_worker is still this exact worker instance,
            # it has actually finished running, and generation matches
            if not w.isRunning() and self.active_worker is w and self._worker_generation == gen:
                self.active_worker = None

        worker.finished.connect(_on_worker_finished)
        self.active_worker = worker
        try:
            AbandonedWorkerReaper.register_and_start(worker)
        except Exception:
            if self.active_worker is worker:
                self.active_worker = None
            raise
        return worker

    # -------------------------------------------------------------------------
    # Reopening Engine Workflows
    # -------------------------------------------------------------------------

    def get_session_items(self, session_id: int) -> List[LinkItem]:
        """
        Retrieve LinkItem instances for all courses launched in a specific session ID.
        """
        url_records = self.db.get_session_urls(session_id)
        return self._url_records_to_items(url_records)

    def get_session_failed_items(self, session_id: int) -> List[LinkItem]:
        """
        Retrieve LinkItem instances for courses that failed specifically in session_id.
        """
        events = self.db.get_opening_events(session_id=session_id, status="launch_failed", limit=1000)
        return self.get_items_for_events(events)

    def get_items_for_events(self, events: List[UrlOpeningEvent]) -> List[LinkItem]:
        """
        Convert UrlOpeningEvent records into LinkItem instances ready for reopening.
        """
        records = [
            {
                "canonical_url": e.canonical_url,
                "original_url": e.original_url,
                "opening_status": e.status,
                "error_message": e.error_message,
            }
            for e in events
        ]
        return self._url_records_to_items(records)

    def get_last_session_items(self) -> List[LinkItem]:
        """
        Retrieve LinkItem instances for all courses launched in the most recent
        completed or stopped session.
        """
        session = self.db.get_last_completed_or_stopped_session()
        if not session:
            return []
        url_records = self.db.get_session_urls(session.session_id)
        return self._url_records_to_items(url_records)

    def get_failed_items(self, limit: int = 100) -> List[LinkItem]:
        """Retrieve LinkItem instances for courses whose last attempt failed."""
        failed_records = self.db.get_failed_urls(limit=limit)
        return self._url_records_to_items(failed_records)

    def get_recently_opened_items(self, limit: int = 50) -> List[LinkItem]:
        """Retrieve LinkItem instances for recently opened courses (newest first)."""
        recent_records = self.db.get_recently_opened_urls(limit=limit)
        return self._url_records_to_items(recent_records)

    def get_items_by_date_range(
        self,
        range_type: str,
        custom_start: Optional[str] = None,
        custom_end: Optional[str] = None,
        limit: int = 100,
    ) -> List[LinkItem]:
        """Retrieve LinkItem instances for courses opened within date range."""
        start_date, end_date = get_date_range_bounds(range_type, custom_start, custom_end)
        records = self.db.get_urls_by_date_range(start_date, end_date, limit=limit)
        return self._url_records_to_items(records)

    def get_reopen_batch(
        self,
        count: int,
        from_items: Optional[List[LinkItem]] = None,
    ) -> List[LinkItem]:
        """
        Return up to `count` items eligible for reopening.
        Unlike get_next_batch, this is NOT restricted to unopened REMAINING links.
        """
        if count <= 0:
            return []
        candidates = from_items if from_items is not None else [
            it for it in self.items if it.status == LinkStatus.OPENED
        ]
        return candidates[:count]

    def _url_records_to_items(self, records: List[Dict[str, Any]]) -> List[LinkItem]:
        """
        Convert raw database URL dictionaries into fully-hydrated LinkItem instances.
        Cross-references currently loaded self.items to preserve course slugs and metadata.
        """
        items_by_canon = {it.canonical_url: it for it in self.items}
        result: List[LinkItem] = []

        for idx, rec in enumerate(records, start=1):
            canon = rec.get("canonical_url", "")
            orig = rec.get("original_url") or canon

            if canon in items_by_canon:
                loaded = items_by_canon[canon]
                result.append(
                    LinkItem(
                        index=idx,
                        original_url=loaded.original_url,
                        canonical_url=loaded.canonical_url,
                        course_slug=loaded.course_slug,
                        coupon_code=loaded.coupon_code,
                        status=loaded.status,
                        source=loaded.source,
                        first_opened_at=loaded.first_opened_at,
                        last_opened_at=loaded.last_opened_at,
                        error_message=loaded.error_message,
                        is_favorite=loaded.is_favorite,
                        tags=loaded.tags,
                        notes=loaded.notes,
                    )
                )
            else:
                slug = extract_course_slug(canon)
                coupon = extract_coupon_code(orig)
                status_str = rec.get("opening_status") or rec.get("launch_status") or "opened"
                status_val = LinkStatus.FAILED if status_str == "launch_failed" else LinkStatus.OPENED

                result.append(
                    LinkItem(
                        index=idx,
                        original_url=orig,
                        canonical_url=canon,
                        course_slug=slug,
                        coupon_code=coupon,
                        status=status_val,
                        source=rec.get("source_file", "Database History"),
                        first_opened_at=rec.get("first_opened_at"),
                        last_opened_at=rec.get("last_opened_at") or rec.get("opened_at"),
                        error_message=rec.get("error_message") or rec.get("last_error"),
                        is_favorite=bool(rec.get("is_favorite", 0)),
                        tags=rec.get("tags", ""),
                    )
                )

        return result

    def pause_batch(self) -> bool:
        """Pause the active batch if running."""
        if self.active_worker and self.active_worker.isRunning():
            self.active_worker.pause()
            return True
        return False

    def resume_batch(self) -> bool:
        """Resume the active batch if paused."""
        if self.active_worker and self.active_worker.isRunning():
            self.active_worker.resume()
            return True
        return False

    def stop_batch(self) -> bool:
        """Stop the active batch immediately."""
        if self.active_worker and self.active_worker.isRunning():
            self.active_worker.stop()
            return True
        return False

    def cancel_batch(self) -> bool:
        """Alias for stop_batch() to provide unified cancellation interface."""
        return self.stop_batch()

    def is_busy(self) -> bool:
        """True if a background worker is actively running."""
        return bool(self.active_worker and self.active_worker.isRunning())

    def update_item_status(
        self,
        item: LinkItem,
        new_status: LinkStatus,
        error_message: Optional[str] = None,
    ) -> None:
        """Update an item's status and refresh aggregate stats."""
        old_status = item.status
        if old_status == new_status:
            return

        # Decrement old counter
        if old_status == LinkStatus.OPENED:
            self.stats.opened = max(0, self.stats.opened - 1)
        elif old_status == LinkStatus.REMAINING:
            self.stats.remaining = max(0, self.stats.remaining - 1)
        elif old_status == LinkStatus.SKIPPED:
            self.stats.skipped = max(0, self.stats.skipped - 1)
        elif old_status == LinkStatus.FAILED:
            self.stats.failed = max(0, self.stats.failed - 1)

        # Apply new status
        item.status = new_status
        item.error_message = error_message

        # Increment new counter
        if new_status == LinkStatus.OPENED:
            self.stats.opened += 1
        elif new_status == LinkStatus.REMAINING:
            self.stats.remaining += 1
        elif new_status == LinkStatus.SKIPPED:
            self.stats.skipped += 1
        elif new_status == LinkStatus.FAILED:
            self.stats.failed += 1
