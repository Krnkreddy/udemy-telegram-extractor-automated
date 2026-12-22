"""
udemy_link_manager/workers/opening_worker.py — Asynchronous batch opening worker
================================================================================

Executes browser launch operations in a dedicated background QThread, ensuring
the GUI remains completely responsive. Supports cooperative pause, resume, and
stop controls with configurable delays.
"""

from __future__ import annotations

import time
from typing import List, Optional

from PySide6.QtCore import QThread, Signal

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import EventType, LinkItem, LinkStatus
from udemy_link_manager.services.browser_service import (
    BrowserLauncherInterface,
    create_configured_launcher,
)


class OpeningWorker(QThread):
    """
    Background worker thread for launching links in controlled batches.

    Signals:
        link_launched(int index, str url, bool success, str message): Emitted after each launch attempt.
        progress_updated(int current, int total, float percentage): Emitted to update progress bar.
        batch_completed(int launched, int failed, str status): Emitted when batch finishes.
        batch_paused(): Emitted when pause takes effect.
        batch_resumed(): Emitted when execution resumes.
        batch_stopped(): Emitted when cancelled by user.
        error_occurred(str message): Emitted on unhandled thread errors.
    """

    link_launched = Signal(int, str, bool, str)
    progress_updated = Signal(int, int, float)
    batch_completed = Signal(int, int, str)
    batch_paused = Signal()
    batch_resumed = Signal()
    batch_stopped = Signal()
    error_occurred = Signal(str)

    def __init__(
        self,
        items: List[LinkItem],
        delay_seconds: float = 1.0,
        event_type: EventType = EventType.INITIAL_BATCH,
        db: Optional[TrackingDatabase] = None,
        launcher: Optional[BrowserLauncherInterface] = None,
        session_id: Optional[int] = None,
        parent: Optional[QThread] = None,
    ):
        super().__init__(parent)
        self.items = list(items)
        self.delay_seconds = max(0.1, delay_seconds)
        self.event_type = event_type
        self.db = db or TrackingDatabase()
        self.launcher = launcher or create_configured_launcher(db=self.db)
        self.session_id = session_id
        self.worker_generation: int = 0

        self._is_stopped = False
        self._is_paused = False

    def pause(self) -> None:
        """Pause the current batch without dropping remaining links."""
        self._is_paused = True
        self.batch_paused.emit()

    def resume(self) -> None:
        """Resume execution from paused state."""
        self._is_paused = False
        self.batch_resumed.emit()

    def stop(self) -> None:
        """Stop batch execution immediately."""
        self._is_stopped = True
        self._is_paused = False  # unblock if waiting in pause
        self.batch_stopped.emit()

    def cancel(self) -> None:
        """Alias for stop() to provide unified cooperative cancellation interface across workers."""
        self.stop()

    def is_paused(self) -> bool:
        return self._is_paused

    def is_stopped(self) -> bool:
        return self._is_stopped

    def run(self) -> None:
        """Main background loop."""
        total = len(self.items)
        if total == 0:
            self.batch_completed.emit(0, 0, "completed")
            return

        etype_str = self.event_type.value if isinstance(self.event_type, EventType) else str(self.event_type)

        if self.session_id is None:
            self.session_id = self.db.create_session(
                total_requested=total,
                batch_size=total,
                delay_seconds=self.delay_seconds,
                session_type=etype_str,
            )

        launched_count = 0
        failed_count = 0
        status_result = "completed"

        try:
            for idx, item in enumerate(self.items, start=1):
                # 1. Check stop condition
                if self._is_stopped:
                    status_result = "stopped"
                    break

                # 2. Check pause condition (wait cooperatively)
                while self._is_paused and not self._is_stopped:
                    self.msleep(100)

                if self._is_stopped:
                    status_result = "stopped"
                    break

                # Periodic session heartbeat
                if self.session_id:
                    self.db.heartbeat_session(self.session_id)

                # 3. Launch the link
                success, message = self.launcher.launch(item.original_url)

                if success:
                    launched_count += 1
                    item.status = LinkStatus.OPENED
                    item.error_message = None
                    self.db.record_launch_success(
                        canonical_url=item.canonical_url,
                        original_url=item.original_url,
                        source_file=item.source,
                        session_id=self.session_id,
                        event_type=self.event_type,
                    )
                else:
                    failed_count += 1
                    item.status = LinkStatus.FAILED
                    item.error_message = message
                    self.db.record_launch_failure(
                        canonical_url=item.canonical_url,
                        original_url=item.original_url,
                        source_file=item.source,
                        error=message,
                        session_id=self.session_id,
                        event_type=self.event_type,
                    )

                # Emit individual item completion
                self.link_launched.emit(item.index, item.original_url, success, message)

                # Emit batch progress
                pct = round((idx / total) * 100.0, 1)
                self.progress_updated.emit(idx, total, pct)

                # 4. Inter-launch delay (check stop/pause in 50ms increments for responsiveness)
                if idx < total and not self._is_stopped:
                    delay_ms = int(self.delay_seconds * 1000)
                    elapsed = 0
                    step_ms = 50
                    while elapsed < delay_ms and not self._is_stopped:
                        self.msleep(min(step_ms, delay_ms - elapsed))
                        elapsed += step_ms

            if self._is_stopped:
                status_result = "stopped"

        except Exception as exc:
            status_result = "failed"
            self.error_occurred.emit(str(exc))
        finally:
            if self.session_id:
                self.db.update_session(
                    session_id=self.session_id,
                    total_launched=launched_count,
                    total_failed=failed_count,
                    status=status_result,
                )
            self.batch_completed.emit(launched_count, failed_count, status_result)
