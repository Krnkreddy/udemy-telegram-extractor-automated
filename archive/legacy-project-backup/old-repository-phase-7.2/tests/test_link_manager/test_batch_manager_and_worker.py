"""
tests/test_link_manager/test_batch_manager_and_worker.py
========================================================

Tests batch sizing (10, 20, 30, custom, remaining), background worker execution,
pause/resume/stop controls, mock browser launching, and prevention of reopening.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import DashboardStats, LinkItem, LinkStatus
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.workers.opening_worker import OpeningWorker


# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py


@pytest.fixture
def test_db(tmp_path):
    return TrackingDatabase(db_path=tmp_path / "batch_test.sqlite3")


@pytest.fixture
def sample_items():
    """Generate 50 sample LinkItem instances."""
    items = []
    for i in range(1, 51):
        items.append(
            LinkItem(
                index=i,
                original_url=f"https://www.udemy.com/course/course-{i}/?couponCode=FREE",
                canonical_url=f"https://www.udemy.com/course/course-{i}/?couponCode=FREE",
                course_slug=f"course-{i}",
                coupon_code="FREE",
                status=LinkStatus.REMAINING,
                source="test_source",
            )
        )
    return items


class TestBatchManager:
    """Tests for BatchManager selection and status management."""

    def test_get_next_batch_sizes(self, sample_items, test_db):
        mgr = BatchManager(test_db)
        mgr.set_items(sample_items, DashboardStats(total_valid=50, remaining=50))

        # 10 links
        b10 = mgr.get_next_batch(10)
        assert len(b10) == 10
        assert b10[0].index == 1
        assert b10[9].index == 10

        # 20 links
        b20 = mgr.get_next_batch(20)
        assert len(b20) == 20

        # 30 links
        b30 = mgr.get_next_batch(30)
        assert len(b30) == 30

        # Custom size: 15
        b15 = mgr.get_next_batch(15)
        assert len(b15) == 15

        # Remaining links (50)
        b_rem = mgr.get_eligible_remaining()
        assert len(b_rem) == 50

    def test_prevention_of_automatic_reopening(self, sample_items, test_db):
        mgr = BatchManager(test_db)
        mgr.set_items(sample_items, DashboardStats(total_valid=50, remaining=50))

        # Simulate opening first 10 items
        b1 = mgr.get_next_batch(10)
        for it in b1:
            mgr.update_item_status(it, LinkStatus.OPENED)

        # Next batch must strictly start from item 11!
        b2 = mgr.get_next_batch(10)
        assert len(b2) == 10
        assert b2[0].index == 11
        assert b2[9].index == 20

        # Remaining should now be 40
        assert len(mgr.get_eligible_remaining()) == 40


class TestOpeningWorker:
    """Tests for OpeningWorker execution and signal dispatch."""

    def test_worker_launches_batch_and_persists_to_db(self, qapp, sample_items, test_db):
        mock_launcher = MockBrowserLauncher()
        batch_items = sample_items[:5]

        worker = OpeningWorker(
            items=batch_items,
            delay_seconds=0.01,
            db=test_db,
            launcher=mock_launcher,
        )

        completed_results = []
        worker.batch_completed.connect(lambda l, f, s: completed_results.append((l, f, s)))

        worker.start()
        assert worker.wait(5000) is True
        qapp.processEvents()

        # Check mock launcher launched 5 URLs
        assert len(mock_launcher.launched_urls) == 5
        assert completed_results == [(5, 0, "completed")]

        # Check items were updated in memory and DB
        for it in batch_items:
            assert it.status == LinkStatus.OPENED
            rec = test_db.get_opened_status(it.canonical_url)
            assert rec is not None
            assert rec["opening_status"] == "launch_requested"

    def test_worker_handles_and_records_failures(self, qapp, sample_items, test_db):
        fail_url = sample_items[0].original_url
        mock_launcher = MockBrowserLauncher(should_fail_urls={fail_url})

        worker = OpeningWorker(
            items=sample_items[:3],
            delay_seconds=0.01,
            db=test_db,
            launcher=mock_launcher,
        )

        completed_results = []
        worker.batch_completed.connect(lambda l, f, s: completed_results.append((l, f, s)))

        worker.start()
        assert worker.wait(5000) is True
        qapp.processEvents()

        # 2 succeeded, 1 failed
        assert completed_results == [(2, 1, "completed")]
        assert sample_items[0].status == LinkStatus.FAILED

        # Check failed status in DB
        rec = test_db.get_opened_status(sample_items[0].canonical_url)
        assert rec is not None
        assert rec["opening_status"] == "launch_failed"

    def test_worker_stop_cancels_subsequent_links(self, qapp, sample_items, test_db):
        mock_launcher = MockBrowserLauncher()
        # 10 items with slightly larger delay so we can stop mid-flight
        worker = OpeningWorker(
            items=sample_items[:10],
            delay_seconds=0.2,
            db=test_db,
            launcher=mock_launcher,
        )

        worker.start()
        # Wait a tiny bit and stop
        worker.msleep(50)
        worker.stop()
        assert worker.wait(5000) is True

        # Should have stopped early
        assert len(mock_launcher.launched_urls) < 10
        assert worker.is_stopped() is True
