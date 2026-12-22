"""
tests/test_link_manager/test_reopening_engine.py
================================================

Comprehensive automated test suite for Phase 2:
1. Reopening an already-opened URL.
2. Reopening a selected group.
3. Reopening the last session with the exact original URLs.
4. Retrying failed links.
5. Reopening recently opened links.
6. Date-range filtering (Today, Yesterday, Last 7 Days, Custom).
7. Multiple openings producing multiple events.
8. Preserving previous failure events after a successful retry.
9. Correct session-to-event relationships.
10. Pause, resume, and stop during reopening.
11. Database failure handling.
12. Interrupted session recovery.
13. Concurrent database access.
14. Normal opening behavior remaining unchanged.
15. Mock browser testing without opening real browser tabs.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List

import pytest
from PySide6.QtCore import QCoreApplication

from udemy_link_manager.database.tracking_db import (
    TrackingDatabase,
    get_date_range_bounds,
)
from udemy_link_manager.models import (
    DashboardStats,
    EventType,
    LinkItem,
    LinkStatus,
)
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.workers.opening_worker import OpeningWorker


# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py


@pytest.fixture
def test_db(tmp_path):
    """Provides a fresh isolated TrackingDatabase instance in a temporary folder."""
    db_file = tmp_path / "test_reopen.sqlite3"
    return TrackingDatabase(db_path=db_file)


@pytest.fixture
def mock_launcher():
    """Provides a fresh mock browser launcher."""
    return MockBrowserLauncher()


def _make_item(idx: int, slug: str, status: LinkStatus = LinkStatus.REMAINING, coupon: str = "OCT26") -> LinkItem:
    canon = f"https://www.udemy.com/course/{slug}/"
    orig = f"https://www.udemy.com/course/{slug}/?couponCode={coupon}"
    return LinkItem(
        index=idx,
        original_url=orig,
        canonical_url=canon,
        course_slug=slug,
        coupon_code=coupon,
        status=status,
        source="Permanent Archive",
    )


class TestReopeningEngineCore:
    """Test suite covering all 15 Phase 2 requirements."""

    def test_reopen_already_opened_url_increments_count_and_creates_event(self, test_db, mock_launcher, qapp):
        """1. Reopening an already-opened URL creates a new event and increments open_count."""
        item = _make_item(1, "python-masterclass")
        manager = BatchManager(db=test_db)
        manager.set_items([item], DashboardStats(total_valid=1, remaining=1))

        # Initial launch
        worker1 = manager.start_batch([item], delay_seconds=0.1, launcher=mock_launcher)
        worker1.wait(5000)
        qapp.processEvents()

        assert item.status == LinkStatus.OPENED
        rec1 = test_db.get_opened_status(item.canonical_url)
        assert rec1["open_count"] == 1
        first_time = rec1["first_opened_at"]

        events1 = test_db.get_opening_events(canonical_url=item.canonical_url)
        assert len(events1) == 1
        assert events1[0].event_type == EventType.INITIAL_BATCH

        # Reopen same item via reopen_selected
        worker2 = manager.start_batch(
            [item],
            delay_seconds=0.1,
            event_type=EventType.REOPEN_SELECTED,
            launcher=mock_launcher,
        )
        worker2.wait(5000)
        qapp.processEvents()

        rec2 = test_db.get_opened_status(item.canonical_url)
        assert rec2["open_count"] == 2
        assert rec2["first_opened_at"] == first_time  # Preserved
        assert rec2["last_opened_at"] >= first_time

        events2 = test_db.get_opening_events(canonical_url=item.canonical_url)
        assert len(events2) == 2
        assert events2[0].event_type == EventType.REOPEN_SELECTED
        assert events2[1].event_type == EventType.INITIAL_BATCH

    def test_reopen_selected_group(self, test_db, mock_launcher, qapp):
        """2. Reopening a selected group launches regardless of status."""
        items = [
            _make_item(1, "course-a", status=LinkStatus.OPENED),
            _make_item(2, "course-b", status=LinkStatus.REMAINING),
            _make_item(3, "course-c", status=LinkStatus.FAILED),
        ]
        manager = BatchManager(db=test_db)
        manager.set_items(items, DashboardStats(total_valid=3, opened=1, remaining=1, failed=1))

        # Select items 1 and 3 (OPENED and FAILED)
        selected = manager.get_items_by_indices([0, 2])
        assert len(selected) == 2

        worker = manager.start_batch(
            selected,
            delay_seconds=0.1,
            event_type=EventType.REOPEN_SELECTED,
            launcher=mock_launcher,
        )
        worker.wait(5000)
        qapp.processEvents()

        assert selected[0].status == LinkStatus.OPENED
        assert selected[1].status == LinkStatus.OPENED
        assert len(mock_launcher.launched_urls) == 2

        events = test_db.get_opening_events(event_type=EventType.REOPEN_SELECTED)
        assert len(events) == 2

    def test_reopen_last_session_with_exact_original_urls(self, test_db, mock_launcher, qapp):
        """3. Reopen last session retrieves the exact original URLs excluding currently running session."""
        manager = BatchManager(db=test_db)

        items_s1 = [_make_item(1, "s1-a"), _make_item(2, "s1-b")]
        items_s2 = [_make_item(3, "s2-x", coupon="SAVE50"), _make_item(4, "s2-y", coupon="FREE100")]

        # Session 1
        w1 = manager.start_batch(items_s1, delay_seconds=0.1, launcher=mock_launcher)
        w1.wait(5000)
        qapp.processEvents()

        # Session 2
        w2 = manager.start_batch(items_s2, delay_seconds=0.1, launcher=mock_launcher)
        w2.wait(5000)
        qapp.processEvents()

        last_session = test_db.get_last_completed_or_stopped_session()
        assert last_session.session_id == w2.session_id

        # Retrieve last session items
        reopen_items = manager.get_last_session_items()
        assert len(reopen_items) == 2
        assert reopen_items[0].course_slug == "s2-x"
        assert reopen_items[0].coupon_code == "SAVE50"
        assert reopen_items[1].course_slug == "s2-y"
        assert reopen_items[1].coupon_code == "FREE100"

        # Launch reopen last session
        mock_launcher.clear()
        w3 = manager.start_batch(
            reopen_items,
            delay_seconds=0.1,
            event_type=EventType.REOPEN_SESSION,
            launcher=mock_launcher,
        )
        w3.wait(5000)
        qapp.processEvents()

        assert len(mock_launcher.launched_urls) == 2
        assert w3.session_id != w2.session_id

        s3 = test_db.get_session_by_id(w3.session_id)
        assert s3.session_type == EventType.REOPEN_SESSION.value
        assert s3.status == "completed"

    def test_retry_all_failed_links(self, test_db, mock_launcher, qapp):
        """4. Retrying failed links launches only failed links and preserves failure history."""
        manager = BatchManager(db=test_db)
        item1 = _make_item(1, "fail-then-succeed")
        item2 = _make_item(2, "permanent-success")

        # Configure launcher to fail item1
        mock_launcher.should_fail_urls.add(item1.original_url)

        w1 = manager.start_batch([item1, item2], delay_seconds=0.1, launcher=mock_launcher)
        w1.wait(5000)
        qapp.processEvents()

        assert item1.status == LinkStatus.FAILED
        assert item2.status == LinkStatus.OPENED
        assert test_db.get_failed_urls_count() == 1

        # Query failed items
        failed_items = manager.get_failed_items()
        assert len(failed_items) == 1
        assert failed_items[0].canonical_url == item1.canonical_url

        # Now fix simulated network error and retry failed
        mock_launcher.should_fail_urls.clear()
        mock_launcher.clear()

        w2 = manager.start_batch(
            failed_items,
            delay_seconds=0.1,
            event_type=EventType.RETRY_FAILED,
            launcher=mock_launcher,
        )
        w2.wait(5000)
        qapp.processEvents()

        assert len(mock_launcher.launched_urls) == 1
        assert failed_items[0].status == LinkStatus.OPENED
        assert test_db.get_failed_urls_count() == 0

        # Verify failure history preserved in events
        all_events = test_db.get_opening_events(canonical_url=item1.canonical_url)
        assert len(all_events) == 2
        assert all_events[0].status == "launch_requested"
        assert all_events[0].event_type == EventType.RETRY_FAILED
        assert all_events[1].status == "launch_failed"
        assert all_events[1].event_type == EventType.INITIAL_BATCH

    def test_reopen_recently_opened_links(self, test_db, mock_launcher, qapp):
        """5. Reopening recently opened links retrieves newest first."""
        manager = BatchManager(db=test_db)
        items = [_make_item(i, f"recent-{i}") for i in range(1, 6)]

        for it in items:
            test_db.record_launch_success(it.canonical_url, it.original_url, it.source)
            time.sleep(0.01)

        recent_3 = manager.get_recently_opened_items(limit=3)
        assert len(recent_3) == 3
        # Sorted newest first (recent-5, recent-4, recent-3)
        assert recent_3[0].course_slug == "recent-5"
        assert recent_3[1].course_slug == "recent-4"
        assert recent_3[2].course_slug == "recent-3"

        # Reopen them
        w = manager.start_batch(
            recent_3,
            delay_seconds=0.1,
            event_type=EventType.REOPEN_RECENT,
            launcher=mock_launcher,
        )
        w.wait(5000)
        qapp.processEvents()

        assert len(mock_launcher.launched_urls) == 3

    def test_date_range_filtering_and_bounds(self, test_db):
        """6. Date range filtering supports Today, Yesterday, Last 7 Days, and Custom."""
        now = datetime.now(timezone.utc)
        today_iso = now.isoformat()
        yesterday_iso = (now - timedelta(days=1)).isoformat()
        old_iso = (now - timedelta(days=10)).isoformat()

        # Seed events with known timestamps
        with test_db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO url_opening_events (canonical_url, original_url, opened_at, event_type, status)
                VALUES ('https://www.udemy.com/c/today/', 'https://www.udemy.com/c/today/', ?, 'initial_batch', 'launch_requested');
                """,
                (today_iso,),
            )
            conn.execute(
                """
                INSERT INTO url_opening_events (canonical_url, original_url, opened_at, event_type, status)
                VALUES ('https://www.udemy.com/c/yesterday/', 'https://www.udemy.com/c/yesterday/', ?, 'initial_batch', 'launch_requested');
                """,
                (yesterday_iso,),
            )
            conn.execute(
                """
                INSERT INTO url_opening_events (canonical_url, original_url, opened_at, event_type, status)
                VALUES ('https://www.udemy.com/c/old/', 'https://www.udemy.com/c/old/', ?, 'initial_batch', 'launch_requested');
                """,
                (old_iso,),
            )

        # Test bounds helper
        today_start, today_end = get_date_range_bounds("today")
        today_urls = test_db.get_urls_by_date_range(today_start, today_end)
        assert len(today_urls) == 1
        assert today_urls[0]["canonical_url"] == "https://www.udemy.com/c/today/"

        y_start, y_end = get_date_range_bounds("yesterday")
        y_urls = test_db.get_urls_by_date_range(y_start, y_end)
        assert len(y_urls) == 1
        assert y_urls[0]["canonical_url"] == "https://www.udemy.com/c/yesterday/"

        w_start, w_end = get_date_range_bounds("last_7_days")
        w_urls = test_db.get_urls_by_date_range(w_start, w_end)
        # Should contain today and yesterday, but not 10 days ago
        canons = [u["canonical_url"] for u in w_urls]
        assert "https://www.udemy.com/c/today/" in canons
        assert "https://www.udemy.com/c/yesterday/" in canons
        assert "https://www.udemy.com/c/old/" not in canons

    def test_multiple_openings_produce_multiple_events(self, test_db, mock_launcher, qapp):
        """7. Multiple openings produce multiple permanent event records."""
        item = _make_item(1, "triple-open")
        manager = BatchManager(db=test_db)

        for i in range(3):
            w = manager.start_batch(
                [item],
                delay_seconds=0.05,
                event_type=EventType.REOPEN_SELECTED,
                launcher=mock_launcher,
            )
            w.wait(5000)
            qapp.processEvents()

        events = test_db.get_opening_events(canonical_url=item.canonical_url)
        assert len(events) == 3
        rec = test_db.get_opened_status(item.canonical_url)
        assert rec["open_count"] == 3

    def test_preserve_previous_failure_events_after_successful_retry(self, test_db, mock_launcher, qapp):
        """8. Preserving previous failure events after a successful retry."""
        item = _make_item(1, "fail-fail-succeed")
        manager = BatchManager(db=test_db)

        # Attempt 1 fails
        mock_launcher.should_fail_urls.add(item.original_url)
        w1 = manager.start_batch([item], delay_seconds=0.05, launcher=mock_launcher)
        w1.wait(5000)
        qapp.processEvents()
        assert item.status == LinkStatus.FAILED

        # Attempt 2 fails again
        w2 = manager.start_batch([item], delay_seconds=0.05, launcher=mock_launcher)
        w2.wait(5000)
        qapp.processEvents()
        assert item.status == LinkStatus.FAILED

        # Attempt 3 succeeds
        mock_launcher.should_fail_urls.clear()
        w3 = manager.start_batch([item], delay_seconds=0.05, event_type=EventType.RETRY_FAILED, launcher=mock_launcher)
        w3.wait(5000)
        qapp.processEvents()
        assert item.status == LinkStatus.OPENED

        # Verify all 3 event records exist chronologically: 2 failures, 1 success
        events = test_db.get_opening_events(canonical_url=item.canonical_url)
        assert len(events) == 3
        assert events[0].status == "launch_requested"
        assert events[0].event_type == EventType.RETRY_FAILED
        assert events[1].status == "launch_failed"
        assert events[2].status == "launch_failed"

    def test_session_to_event_relationships(self, test_db, mock_launcher, qapp):
        """9. Correct session-to-event foreign key relationships."""
        manager = BatchManager(db=test_db)
        items_a = [_make_item(1, "session-a-1"), _make_item(2, "session-a-2")]
        items_b = [_make_item(3, "session-b-1"), _make_item(4, "session-b-2"), _make_item(5, "session-b-3")]

        wa = manager.start_batch(items_a, delay_seconds=0.05, launcher=mock_launcher)
        wa.wait(5000)
        qapp.processEvents()

        wb = manager.start_batch(items_b, delay_seconds=0.05, launcher=mock_launcher)
        wb.wait(5000)
        qapp.processEvents()

        # Check events by session
        events_a = test_db.get_opening_events(session_id=wa.session_id)
        assert len(events_a) == 2
        assert all(e.session_id == wa.session_id for e in events_a)

        events_b = test_db.get_opening_events(session_id=wb.session_id)
        assert len(events_b) == 3
        assert all(e.session_id == wb.session_id for e in events_b)

    def test_pause_resume_stop_during_reopening(self, test_db, mock_launcher, qapp):
        """10. Pause, resume, and stop responsiveness during reopening batch."""
        items = [_make_item(i, f"pacing-{i}") for i in range(1, 10)]
        worker = OpeningWorker(
            items=items,
            delay_seconds=1.0,
            event_type=EventType.REOPEN_SELECTED,
            db=test_db,
            launcher=mock_launcher,
        )

        worker.start()
        # Let first item launch
        time.sleep(0.1)

        # Pause
        worker.pause()
        assert worker.is_paused() is True

        # Resume
        worker.resume()
        assert worker.is_paused() is False

        # Stop
        worker.stop()
        worker.wait(5000)
        qapp.processEvents()

        assert worker.is_stopped() is True
        # Less than all 9 items should be launched
        assert len(mock_launcher.launched_urls) < 9

        # Stopped session metrics preserved
        session = test_db.get_last_session()
        assert session.status == "stopped"
        assert session.total_launched == len(mock_launcher.launched_urls)

    def test_database_failure_handling(self, tmp_path, mock_launcher, qapp):
        """11. Worker gracefully handles database write errors without crashing."""
        db_file = tmp_path / "readonly_fail.sqlite3"
        db = TrackingDatabase(db_path=db_file)
        item = _make_item(1, "db-fail-item")

        # Simulate broken DB by closing and making directory unwritable or injecting error
        worker = OpeningWorker(
            items=[item],
            delay_seconds=0.05,
            db=db,
            launcher=mock_launcher,
        )

        error_signals = []
        worker.error_occurred.connect(lambda msg: error_signals.append(msg))

        # Monkeypatch db.record_launch_success to simulate unexpected DB lock/error
        def _failing_record(*args, **kwargs):
            raise RuntimeError("Simulated SQLite lock timeout")

        db.record_launch_success = _failing_record

        worker.start()
        worker.wait(5000)
        qapp.processEvents()

        assert len(error_signals) > 0
        assert "Simulated SQLite lock timeout" in error_signals[0]

    def test_interrupted_session_recovery_retains_events(self, test_db):
        """12. Interrupted session recovery marks status without deleting events."""
        # Create abandoned session with dead PID
        dead_pid = 999999
        s_id = test_db.create_session(
            total_requested=5,
            batch_size=5,
            delay_seconds=1.0,
            pid=dead_pid,
            session_type=EventType.REOPEN_SESSION.value,
        )

        # Record 2 events before crash
        test_db.record_launch_success("https://www.udemy.com/c/c1/", "https://www.udemy.com/c/c1/", "s.txt", session_id=s_id)
        test_db.record_launch_success("https://www.udemy.com/c/c2/", "https://www.udemy.com/c/c2/", "s.txt", session_id=s_id)

        # Startup crash recovery
        recovered = test_db.recover_abandoned_sessions()
        assert recovered == 1

        session = test_db.get_session_by_id(s_id)
        assert session.status == "interrupted"
        assert session.interrupted_reason == "process_terminated_unexpectedly"

        # Events must remain intact
        events = test_db.get_opening_events(session_id=s_id)
        assert len(events) == 2

    def test_concurrent_database_access_wal(self, test_db):
        """13. Concurrent read/write threads operate safely without database locks."""
        errors: List[Exception] = []

        def _writer(thread_id: int):
            try:
                for i in range(10):
                    canon = f"https://www.udemy.com/course/thread-{thread_id}-{i}/"
                    test_db.record_launch_success(canon, canon, "t.txt")
                    time.sleep(0.005)
            except Exception as e:
                errors.append(e)

        def _reader():
            try:
                for _ in range(20):
                    _ = test_db.get_recently_opened_urls(limit=10)
                    _ = test_db.get_events_count()
                    time.sleep(0.005)
            except Exception as e:
                errors.append(e)

        threads = [
            threading.Thread(target=_writer, args=(1,)),
            threading.Thread(target=_writer, args=(2,)),
            threading.Thread(target=_reader),
        ]

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        is_ok, msgs = test_db.verify_database_integrity()
        assert is_ok is True
        assert msgs == ["ok"]

    def test_normal_opening_behavior_unchanged(self, test_db, mock_launcher, qapp):
        """14. Normal opening strictly excludes opened links; reopening explicitly supports them."""
        item1 = _make_item(1, "normal-opened", status=LinkStatus.OPENED)
        item2 = _make_item(2, "normal-remaining", status=LinkStatus.REMAINING)
        item3 = _make_item(3, "normal-remaining-2", status=LinkStatus.REMAINING)

        manager = BatchManager(db=test_db)
        manager.set_items([item1, item2, item3], DashboardStats(total_valid=3, opened=1, remaining=2))

        # Normal get_next_batch strictly returns unopened items
        normal_batch = manager.get_next_batch(2)
        assert len(normal_batch) == 2
        assert normal_batch[0].course_slug == "normal-remaining"
        assert normal_batch[1].course_slug == "normal-remaining-2"

        # Reopen batch explicitly retrieves opened items
        reopen_batch = manager.get_reopen_batch(2)
        assert len(reopen_batch) == 1
        assert reopen_batch[0].course_slug == "normal-opened"

    def test_mock_launcher_never_opens_real_browser_tabs(self, mock_launcher):
        """15. Verifies mock launcher records URLs in memory without system browser calls."""
        url = "https://www.udemy.com/course/completely-offline-test/"
        success, msg = mock_launcher.launch(url)
        assert success is True
        assert len(mock_launcher.launched_urls) == 1
        assert mock_launcher.launched_urls[0] == url
