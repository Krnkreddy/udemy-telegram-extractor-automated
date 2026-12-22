"""
tests/test_link_manager/test_session_history_ui.py
==================================================

Comprehensive tests for Phase 3:
1. Session history loading and pagination.
2. Session sorting and filtering.
3. Event inspection for a selected session.
4. Event filtering and URL search.
5. Correct handling of legacy summary events.
6. Copy and explicit browser-launch actions.
7. Reopen actions using existing BatchManager methods.
8. No automatic browser launch when selecting a session.
9. Worker reference cleanup.
10. Prevention of overlapping workers.
11. Stale signal protection.
12. Regression of normal unopened-only batches.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PySide6.QtWidgets import QApplication

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import (
    BatchSession,
    DashboardStats,
    EventType,
    LinkItem,
    LinkStatus,
    UrlOpeningEvent,
)
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.ui.main_window import MainWindow
from udemy_link_manager.ui.session_history_dialog import SessionHistoryDialog
from udemy_link_manager.ui.session_models import EventTableModel, SessionTableModel
from udemy_link_manager.workers.opening_worker import OpeningWorker


# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py


@pytest.fixture
def test_db(tmp_path):
    db_path = tmp_path / "test_history.sqlite3"
    return TrackingDatabase(db_path=db_path)


@pytest.fixture
def populated_db(test_db):
    """Seed test database with known sessions and events."""
    # Session 1: initial_batch, completed, 3 launched
    s1 = test_db.create_session(3, 3, 1.0, session_type="initial_batch")
    test_db.record_launch_success(
        canonical_url="https://www.udemy.com/course/course-1/",
        original_url="https://www.udemy.com/course/course-1/?couponCode=FREE1",
        source_file="test_archive",
        session_id=s1,
        event_type=EventType.INITIAL_BATCH,
    )
    test_db.record_launch_success(
        canonical_url="https://www.udemy.com/course/course-2/",
        original_url="https://www.udemy.com/course/course-2/?couponCode=FREE2",
        source_file="test_archive",
        session_id=s1,
        event_type=EventType.INITIAL_BATCH,
    )
    test_db.record_launch_failure(
        canonical_url="https://www.udemy.com/course/course-3/",
        original_url="https://www.udemy.com/course/course-3/?couponCode=FREE3",
        source_file="test_archive",
        error="Simulated Network Error",
        session_id=s1,
        event_type=EventType.INITIAL_BATCH,
    )
    test_db.update_session(s1, total_launched=2, total_failed=1, status="completed")

    # Session 2: retry_failed, completed, 1 launched
    s2 = test_db.create_session(1, 1, 1.0, session_type="retry_failed")
    test_db.record_launch_success(
        canonical_url="https://www.udemy.com/course/course-3/",
        original_url="https://www.udemy.com/course/course-3/?couponCode=FREE3",
        source_file="test_archive",
        session_id=s2,
        event_type=EventType.RETRY_FAILED,
    )
    test_db.update_session(s2, total_launched=1, total_failed=0, status="completed")

    # Session 3: reopen_session, stopped, 1 launched
    s3 = test_db.create_session(5, 5, 1.0, session_type="reopen_session")
    test_db.record_launch_success(
        canonical_url="https://www.udemy.com/course/course-4/",
        original_url="https://www.udemy.com/course/course-4/?couponCode=FREE4",
        source_file="test_archive",
        session_id=s3,
        event_type=EventType.REOPEN_SESSION,
    )
    test_db.update_session(s3, total_launched=1, total_failed=0, status="stopped")

    # Legacy Summary event (from migration)
    with test_db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO url_opening_events (
                session_id, canonical_url, original_url, opened_at,
                event_type, status, error_message, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                s1,
                "https://www.udemy.com/course/legacy-course/",
                "https://www.udemy.com/course/legacy-course/?couponCode=LEGACY",
                "2026-11-20T10:00:00+00:00",
                "legacy_summary",
                "legacy_summary",
                None,
                None,
            ),
        )

    return test_db


# -----------------------------------------------------------------------------
# Test Cases
# -----------------------------------------------------------------------------

class TestSessionHistoryUI:
    """Tests covering all 12 Phase 3 requirements."""

    def test_1_session_history_loading_and_pagination(self, qapp, populated_db):
        """Verify sessions are loaded and paginated accurately."""
        dlg = SessionHistoryDialog(db=populated_db)
        dlg._session_page_size = 2  # Set small page size to test pagination
        dlg._load_sessions()

        assert dlg.session_model.rowCount() == 2
        assert dlg._session_total_count == 3
        assert "Page 1 of 2 (3 sessions)" in dlg.lbl_sess_page.text()
        assert dlg.btn_sess_next.isEnabled() is True
        assert dlg.btn_sess_prev.isEnabled() is False

        # Go to next page
        dlg._on_session_next()
        assert dlg._session_page == 2
        assert dlg.session_model.rowCount() == 1
        assert dlg.btn_sess_next.isEnabled() is False
        assert dlg.btn_sess_prev.isEnabled() is True

        # Go back to previous page
        dlg._on_session_prev()
        assert dlg._session_page == 1
        assert dlg.session_model.rowCount() == 2

    def test_2_session_sorting_and_filtering(self, qapp, populated_db):
        """Verify newest-first sorting and filtering by session type and status."""
        dlg = SessionHistoryDialog(db=populated_db)
        dlg._load_sessions()

        # Default newest-first: Session 3, then 2, then 1
        sessions = dlg.session_model._sessions
        assert [s.session_id for s in sessions] == [3, 2, 1]

        # Filter by session_type = retry_failed
        idx = dlg.combo_session_type.findData("retry_failed")
        dlg.combo_session_type.setCurrentIndex(idx)
        assert dlg.session_model.rowCount() == 1
        assert dlg.session_model.get_session(0).session_type == "retry_failed"

        # Filter by status = stopped
        dlg.combo_session_type.setCurrentIndex(0)  # All types
        idx_status = dlg.combo_session_status.findData("stopped")
        dlg.combo_session_status.setCurrentIndex(idx_status)
        assert dlg.session_model.rowCount() == 1
        assert dlg.session_model.get_session(0).status == "stopped"

    def test_3_event_inspection_for_selected_session(self, qapp, populated_db):
        """Verify selecting a session displays only its associated events."""
        dlg = SessionHistoryDialog(db=populated_db)
        dlg._load_sessions()

        # Select Session 1 (which is at row 2 because newest-first: [3, 2, 1])
        dlg.session_table.selectRow(2)
        assert dlg._selected_session.session_id == 1

        # Session 1 has 3 normal events + 1 legacy event = 4 events
        assert dlg.event_model.rowCount() == 4
        urls = [dlg.event_model.get_event(r).canonical_url for r in range(dlg.event_model.rowCount())]
        assert "https://www.udemy.com/course/course-1/" in urls
        assert "https://www.udemy.com/course/course-2/" in urls
        assert "https://www.udemy.com/course/course-3/" in urls
        assert "https://www.udemy.com/course/legacy-course/" in urls

    def test_4_event_filtering_and_url_search(self, qapp, populated_db):
        """Verify URL search and event status/type filtering."""
        dlg = SessionHistoryDialog(db=populated_db)
        dlg._load_sessions()
        dlg.session_table.selectRow(2)  # Session 1 (4 events)

        # Search by URL substring
        dlg.txt_event_search.setText("course-3")
        assert dlg.event_model.rowCount() == 1
        assert "course-3" in dlg.event_model.get_event(0).original_url

        # Filter by status = launch_failed
        dlg.txt_event_search.clear()
        idx_fail = dlg.combo_event_status.findData("launch_failed")
        dlg.combo_event_status.setCurrentIndex(idx_fail)
        assert dlg.event_model.rowCount() == 1
        assert dlg.event_model.get_event(0).status == "launch_failed"
        assert dlg.event_model.get_event(0).error_message == "Simulated Network Error"

        # Reset filters
        dlg._reset_event_filters()
        assert dlg.event_model.rowCount() == 4

    def test_5_correct_handling_of_legacy_summary_events(self, qapp, populated_db):
        """Verify legacy summary events display truthful status without claiming page load."""
        dlg = SessionHistoryDialog(db=populated_db)
        dlg._load_sessions()
        dlg.session_table.selectRow(2)  # Session 1

        idx_legacy = dlg.combo_event_type.findData("legacy_summary")
        dlg.combo_event_type.setCurrentIndex(idx_legacy)
        assert dlg.event_model.rowCount() == 1

        model = dlg.event_model
        display_status = model.data(model.index(0, 2), Qt.ItemDataRole.DisplayRole)
        assert display_status == "Legacy Summary"
        assert "enrolled" not in display_status.lower()
        assert "page loaded" not in display_status.lower()

    def test_6_copy_and_explicit_browser_launch_actions(self, qapp, populated_db):
        """Verify clipboard copy and explicit browser launch."""
        mock_launcher = MockBrowserLauncher()
        dlg = SessionHistoryDialog(db=populated_db, launcher=mock_launcher)
        dlg._load_sessions()
        dlg.session_table.selectRow(2)  # Session 1

        # Select row 0 in event table
        dlg.event_table.selectRow(0)
        selected_event = dlg.event_model.get_event(0)

        # 1. Test Copy URL
        dlg._on_copy_selected_url()
        assert QApplication.clipboard().text() == selected_event.original_url

        # 2. Test Explicit Launch
        dlg._on_open_selected_in_browser()
        assert mock_launcher.launched_urls == [selected_event.original_url]

    def test_7_reopen_actions_using_batch_manager(self, qapp, populated_db, monkeypatch):
        """Verify reopening actions reuse BatchManager without duplicating logic."""
        # Auto-confirm message boxes in tests
        from PySide6.QtWidgets import QMessageBox
        monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)

        bm = BatchManager(populated_db)
        dlg = SessionHistoryDialog(db=populated_db, batch_manager=bm)
        dlg._load_sessions()

        emitted_reopens = []
        dlg.reopen_batch_requested.connect(lambda items, etype: emitted_reopens.append((items, etype)))

        # 1. Reopen Selected Session (Session 1)
        dlg.session_table.selectRow(2)  # Session 1
        dlg._on_reopen_selected_session()
        assert len(emitted_reopens) == 1
        items, etype = emitted_reopens[0]
        assert etype == EventType.REOPEN_SESSION.value
        assert len(items) == 4
        # Verify coupon code preservation
        assert any(it.coupon_code == "FREE1" for it in items)

        # 2. Retry Failed in Session (Session 1 has 1 failure)
        emitted_reopens.clear()
        dlg._on_retry_session_failed()
        assert len(emitted_reopens) == 1
        items, etype = emitted_reopens[0]
        assert etype == EventType.RETRY_FAILED.value
        assert len(items) == 1
        assert "course-3" in items[0].original_url

    def test_8_no_automatic_launch_when_selecting_session(self, qapp, populated_db):
        """Confirm selecting rows in history never launches URLs automatically."""
        mock_launcher = MockBrowserLauncher()
        dlg = SessionHistoryDialog(db=populated_db, launcher=mock_launcher)
        dlg._load_sessions()

        # Select every session in order
        for row in range(dlg.session_model.rowCount()):
            dlg.session_table.selectRow(row)
            qapp.processEvents()

        # Launcher must have ZERO launched URLs
        assert len(mock_launcher.launched_urls) == 0

    def test_9_worker_reference_cleanup(self, qapp, test_db):
        """Verify active_worker is cleared strictly after the worker finishes."""
        mock_launcher = MockBrowserLauncher()
        mgr = BatchManager(test_db)
        items = [
            LinkItem(1, "https://udemy.com/c1", "https://udemy.com/c1", "c1", None, LinkStatus.REMAINING, "src")
        ]

        worker = mgr.start_batch(items, delay_seconds=0.01, launcher=mock_launcher)

        # While running, active_worker is set and is_busy() is True
        assert mgr.active_worker is not None
        assert mgr.is_busy() is True

        # Wait for thread termination and process Qt event loop
        assert worker.wait(5000) is True
        qapp.processEvents()

        # After thread completes, active_worker is cleanly set to None
        assert mgr.active_worker is None
        assert mgr.is_busy() is False

    def test_10_prevention_of_overlapping_workers(self, qapp, test_db):
        """Verify attempting to start a second batch while active raises RuntimeError."""
        mock_launcher = MockBrowserLauncher()
        mgr = BatchManager(test_db)
        items = [
            LinkItem(1, "https://udemy.com/c1", "https://udemy.com/c1", "c1", None, LinkStatus.REMAINING, "src")
        ]

        worker = mgr.start_batch(items, delay_seconds=0.5, launcher=mock_launcher)
        try:
            assert mgr.is_busy() is True
            with pytest.raises(RuntimeError, match="already in progress"):
                mgr.start_batch(items, delay_seconds=0.01, launcher=mock_launcher)
        finally:
            worker.stop()
            worker.wait(5000)
            qapp.processEvents()

    def test_11_stale_signal_protection(self, qapp, test_db):
        """Verify stale callbacks from previous workers are ignored."""
        from PySide6.QtCore import QObject, Signal

        class MockWorkerWithSignal(QObject):
            link_launched = Signal(int, str, bool, str)
            def __init__(self, gen):
                super().__init__()
                self.worker_generation = gen

        win = MainWindow(db=test_db, launcher=MockBrowserLauncher())
        win._active_worker_gen = 2  # Current generation is 2

        # Create worker with older generation 1
        old_worker = MockWorkerWithSignal(gen=1)
        old_worker.link_launched.connect(win._on_worker_link_launched)

        # Emit stale signal
        old_worker.link_launched.emit(1, "https://udemy.com/stale", True, "OK")
        qapp.processEvents()

        # Ensure status bar was NOT updated with stale URL
        assert "stale" not in win.status_bar.currentMessage()

    def test_12_regression_normal_unopened_only_batches(self, qapp, test_db):
        """Verify normal batches strictly exclude opened/failed items."""
        mgr = BatchManager(test_db)
        items = [
            LinkItem(1, "https://udemy.com/c1", "https://udemy.com/c1", "c1", None, LinkStatus.REMAINING, "src"),
            LinkItem(2, "https://udemy.com/c2", "https://udemy.com/c2", "c2", None, LinkStatus.OPENED, "src"),
            LinkItem(3, "https://udemy.com/c3", "https://udemy.com/c3", "c3", None, LinkStatus.FAILED, "src"),
            LinkItem(4, "https://udemy.com/c4", "https://udemy.com/c4", "c4", None, LinkStatus.REMAINING, "src"),
        ]
        mgr.set_items(items, DashboardStats(total_valid=4, remaining=2, opened=1, failed=1))

        batch = mgr.get_next_batch(10)
        # Must ONLY contain items 1 and 4
        assert len(batch) == 2
        assert [it.index for it in batch] == [1, 4]
        assert all(it.status == LinkStatus.REMAINING for it in batch)
