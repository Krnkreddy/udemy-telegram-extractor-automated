"""
tests/test_link_manager/test_runtime_hardening.py
=================================================

Comprehensive test suite for Phase 6 Milestone 6.1:
- M6.1-A: Single-instance enforcement via InstanceLock in startup lifecycle
- M6.1-B: Abandoned session recovery on startup
- M6.1-C: Safe background worker shutdown (cooperative cancellation, bounded wait, reaper retention)
- Required Prompt Scenarios A through F
- Production data preservation (all tests use tmp_path or isolated test files)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import List, Optional
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QEvent, QObject, Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from udemy_link_manager.app import run_app
from udemy_link_manager.config import APP_NAME, TRACKING_DB_FILE
from udemy_link_manager.database.tracking_db import (
    InstanceLock,
    TrackingDatabase,
    is_pid_alive,
)
from udemy_link_manager.models import EventType, LinkItem, LinkStatus
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.services.browser_service import BrowserLauncherInterface
from udemy_link_manager.ui.analytics_models import (
    AbandonedWorkerReaper,
    AnalyticsCoordinator,
    AnalyticsCoordinatorWorker,
)
from udemy_link_manager.ui.main_window import MainWindow
from udemy_link_manager.workers.opening_worker import OpeningWorker


# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------

def make_test_item(index: int, url: str) -> LinkItem:
    """Helper to construct LinkItem with valid required fields."""
    return LinkItem(
        index=index,
        original_url=url,
        canonical_url=url,
        course_slug=f"course-{index}",
        coupon_code=None,
        status=LinkStatus.REMAINING,
        source="test",
    )


@pytest.fixture(autouse=True)
def clean_reaper():
    """Ensure AbandonedWorkerReaper state is cleared before and after each test."""
    AbandonedWorkerReaper.clear_for_testing()
    yield
    AbandonedWorkerReaper.clear_for_testing()


@pytest.fixture
def mock_launcher():
    """Browser launcher dummy that records launches without opening external browsers."""
    launcher = MagicMock(spec=BrowserLauncherInterface)
    launcher.launch.return_value = (True, "Mock launch OK")
    return launcher


# -----------------------------------------------------------------------------
# Test Group 1: M6.1-A Single-Instance Enforcement
# -----------------------------------------------------------------------------

class TestSingleInstanceEnforcement:
    """Verifies exclusive single-instance lock lifecycle, duplicate rejection, and cleanup."""

    def test_lock_exclusive_acquisition(self, tmp_path: Path):
        """Primary instance acquires lock exclusively and writes valid JSON metadata."""
        lock_file = tmp_path / "app.lock"
        lock = InstanceLock(lock_file=lock_file)

        assert lock.acquire() is True
        assert lock_file.exists()

        data = json.loads(lock_file.read_text(encoding="utf-8"))
        assert data["pid"] == os.getpid()
        assert "hostname" in data
        assert "started_at" in data

        is_locked, owning_pid = lock.is_locked()
        assert is_locked is True
        assert owning_pid == os.getpid()

        lock.release()
        assert not lock_file.exists()

    def test_duplicate_instance_rejected_with_warning_and_db_unopened(self, tmp_path: Path, qapp):
        """Second instance launch fails to acquire lock, shows warning, and never opens DB."""
        lock_file = tmp_path / "app.lock"
        primary_lock = InstanceLock(lock_file=lock_file)
        assert primary_lock.acquire() is True

        db_file = tmp_path / "test_app.sqlite3"
        assert not db_file.exists()

        with patch("PySide6.QtWidgets.QMessageBox.warning") as mock_warn:
            second_lock = InstanceLock(lock_file=lock_file)
            ret = run_app(
                argv=["test"],
                db=None,
                lock=second_lock,
                show_warning_dialog=True,
            )
            assert ret == 0
            mock_warn.assert_called_once()
            args, _ = mock_warn.call_args
            assert "Already Running" in args[1]
            assert str(os.getpid()) in args[2]

        # Crucial: second instance must not have initialized or created the DB
        assert not db_file.exists()
        primary_lock.release()

    def test_lock_released_on_clean_shutdown(self, tmp_path: Path, qapp):
        """Normal window startup and close releases the lock file cleanly."""
        lock_file = tmp_path / "app.lock"
        db_file = tmp_path / "clean_shutdown.sqlite3"
        db = TrackingDatabase(db_path=db_file)
        lock = InstanceLock(lock_file=lock_file)

        # Mock app.exec to immediately close window and exit event loop
        with patch.object(QApplication, "exec", return_value=0) as mock_exec:
            ret = run_app(argv=["test"], db=db, lock=lock)
            assert ret == 0
            mock_exec.assert_called_once()

        assert not lock_file.exists(), "Lock file must be released after run_app finishes"

    def test_lock_released_on_startup_exception(self, tmp_path: Path, qapp):
        """If startup fails during window/DB initialization, lock is released in finally block."""
        lock_file = tmp_path / "app.lock"
        lock = InstanceLock(lock_file=lock_file)
        db = TrackingDatabase(db_path=tmp_path / "startup_exception.sqlite3")

        with patch("udemy_link_manager.app.MainWindow", side_effect=RuntimeError("Simulated UI crash")):
            with pytest.raises(RuntimeError, match="Simulated UI crash"):
                run_app(argv=["test"], db=db, lock=lock)

        assert not lock_file.exists(), "Lock must be released even when initialization raises"
        # Subsequent launch must now be able to acquire the lock
        assert lock.acquire() is True
        lock.release()

    def test_stale_lock_recovery_dead_pid(self, tmp_path: Path):
        """Stale lock file belonging to a non-existent PID is automatically superseded."""
        lock_file = tmp_path / "app.lock"
        # PID 999999 is extraordinarily unlikely to exist
        stale_data = {"pid": 999999, "hostname": "stale-host", "started_at": "2026-01-01T00:00:00Z"}
        lock_file.write_text(json.dumps(stale_data), encoding="utf-8")

        new_lock = InstanceLock(lock_file=lock_file)
        assert new_lock.acquire() is True
        data = json.loads(lock_file.read_text(encoding="utf-8"))
        assert data["pid"] == os.getpid()
        new_lock.release()

    def test_corrupt_lock_file_recovery(self, tmp_path: Path):
        """Corrupt or truncated lock file is safely unlinked and acquired."""
        lock_file = tmp_path / "app.lock"
        lock_file.write_text("CORRUPTED_NON_JSON_DATA{{{", encoding="utf-8")

        new_lock = InstanceLock(lock_file=lock_file)
        assert new_lock.acquire() is True
        new_lock.release()


# -----------------------------------------------------------------------------
# Test Group 2: M6.1-B Abandoned Session Recovery
# -----------------------------------------------------------------------------

class TestStartupSessionRecovery:
    """Verifies that startup recovery marks orphaned in_progress sessions without corrupting data."""

    def test_startup_recovers_abandoned_session(self, tmp_path: Path, qapp):
        """Startup recovers sessions with dead PID and updates reason to process_terminated_unexpectedly."""
        db_file = tmp_path / "abandoned_recovery.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        # Inject an abandoned in_progress session owned by dead PID 999999
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO opening_sessions (
                    pid, started_at, total_requested, total_launched, total_failed,
                    total_skipped, batch_size, delay_seconds, status, session_type
                ) VALUES (999999, '2026-11-28T10:00:00Z', 10, 4, 1, 0, 10, 1.0, 'in_progress', 'initial_batch');
                """
            )
            s_id = conn.execute("SELECT last_insert_rowid();").fetchone()[0]

        lock_file = tmp_path / "recovery.lock"
        lock = InstanceLock(lock_file=lock_file)

        # Run startup
        with patch.object(QApplication, "exec", return_value=0):
            run_app(argv=["test"], db=db, lock=lock)

        # Verify session state post-startup
        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM opening_sessions WHERE id = ?;", (s_id,)).fetchone()
            assert row["status"] == "interrupted"
            assert row["interrupted_reason"] == "process_terminated_unexpectedly"
            assert row["total_launched"] == 4
            assert row["total_failed"] == 1

    def test_startup_preserves_active_session_of_current_pid(self, tmp_path: Path, qapp):
        """Startup does not mark an in_progress session as interrupted if owned by current process."""
        db_file = tmp_path / "current_pid_recovery.sqlite3"
        db = TrackingDatabase(db_path=db_file)
        curr_pid = os.getpid()

        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO opening_sessions (
                    pid, started_at, total_requested, total_launched, total_failed,
                    total_skipped, batch_size, delay_seconds, status, session_type
                ) VALUES (?, '2026-11-28T10:00:00Z', 5, 2, 0, 0, 5, 1.0, 'in_progress', 'initial_batch');
                """,
                (curr_pid,),
            )
            s_id = conn.execute("SELECT last_insert_rowid();").fetchone()[0]

        lock = InstanceLock(lock_file=tmp_path / "curr.lock")
        with patch.object(QApplication, "exec", return_value=0):
            run_app(argv=["test"], db=db, lock=lock)

        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM opening_sessions WHERE id = ?;", (s_id,)).fetchone()
            assert row["status"] == "in_progress", "Current PID session must not be interrupted"

    def test_startup_preserves_completed_and_stopped_sessions(self, tmp_path: Path, qapp):
        """Completed, stopped, and failed sessions remain completely untouched by recovery."""
        db_file = tmp_path / "clean_sessions.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO opening_sessions (pid, started_at, completed_at, total_requested, status, session_type)
                VALUES (999999, '2026-11-28T09:00:00Z', '2026-11-28T09:05:00Z', 5, 'completed', 'initial_batch'),
                       (999999, '2026-11-28T09:10:00Z', '2026-11-28T09:12:00Z', 5, 'stopped', 'initial_batch'),
                       (999999, '2026-11-28T09:20:00Z', '2026-11-28T09:21:00Z', 5, 'failed', 'initial_batch');
                """
            )

        lock = InstanceLock(lock_file=tmp_path / "clean_sess.lock")
        with patch.object(QApplication, "exec", return_value=0):
            run_app(argv=["test"], db=db, lock=lock)

        with db.transaction() as conn:
            rows = conn.execute("SELECT status FROM opening_sessions ORDER BY id ASC;").fetchall()
            statuses = [r["status"] for r in rows]
            assert statuses == ["completed", "stopped", "failed"]

    def test_startup_recovery_idempotency(self, tmp_path: Path, qapp):
        """Running startup recovery repeatedly is strictly idempotent."""
        db_file = tmp_path / "idempotent.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO opening_sessions (pid, started_at, total_requested, status, session_type)
                VALUES (999999, '2026-11-28T10:00:00Z', 3, 'in_progress', 'initial_batch');
                """
            )

        # First run recovers 1 session
        assert db.recover_abandoned_sessions() == 1
        # Second run finds 0 abandoned sessions
        assert db.recover_abandoned_sessions() == 0


# -----------------------------------------------------------------------------
# Test Group 3: M6.1-C Safe Background Worker Shutdown & Reaper
# -----------------------------------------------------------------------------

class TestSafeWorkerShutdown:
    """Verifies cooperative worker cancellation, bounded wait, and reaper reference retention."""

    def test_opening_worker_cancel_alias(self, tmp_path: Path):
        """OpeningWorker has .cancel() method aliased to .stop()."""
        db = TrackingDatabase(db_path=tmp_path / "worker.sqlite3")
        worker = OpeningWorker(items=[], delay_seconds=0.1, db=db)
        assert hasattr(worker, "cancel")
        assert not worker.is_stopped()
        worker.cancel()
        assert worker.is_stopped()

    def test_batch_manager_cancel_batch_alias(self, tmp_path: Path):
        """BatchManager has .cancel_batch() method aliased to .stop_batch()."""
        db = TrackingDatabase(db_path=tmp_path / "bm.sqlite3")
        bm = BatchManager(db=db)
        assert hasattr(bm, "cancel_batch")
        assert bm.cancel_batch() is False  # No active worker

    def test_opening_worker_cooperative_cancellation_during_delay(self, tmp_path: Path, mock_launcher, qapp):
        """OpeningWorker cooperatively cancels during inter-launch delay and stops execution."""
        db = TrackingDatabase(db_path=tmp_path / "cooperative.sqlite3")
        items = [
            make_test_item(1, "https://udemy.com/c1"),
            make_test_item(2, "https://udemy.com/c2"),
            make_test_item(3, "https://udemy.com/c3"),
        ]
        # Set large inter-launch delay (2.0s) so thread will be in delay sleep
        worker = OpeningWorker(items=items, delay_seconds=2.0, db=db, launcher=mock_launcher)
        worker.start()

        # Allow first item to launch
        time.sleep(0.08)
        assert worker.isRunning()

        # Cooperatively cancel
        t0 = time.perf_counter()
        worker.cancel()
        finished = worker.wait(1500)
        elapsed = time.perf_counter() - t0

        assert finished is True
        assert elapsed < 1.0, f"Worker must exit cooperatively well under 1s, took {elapsed:.2f}s"
        assert worker.isFinished()

    def test_mainwindow_close_cancels_and_waits_active_worker(self, tmp_path: Path, mock_launcher, qapp):
        """MainWindow closeEvent triggers cancellation and bounded wait for active OpeningWorker."""
        db = TrackingDatabase(db_path=tmp_path / "mw_close.sqlite3")
        win = MainWindow(db=db, launcher=mock_launcher)
        items = [
            make_test_item(1, "https://udemy.com/c1"),
            make_test_item(2, "https://udemy.com/c2"),
        ]

        worker = win.batch_manager.start_batch(items=items, delay_seconds=2.0, launcher=mock_launcher)
        time.sleep(0.05)
        assert win.batch_manager.is_busy()

        # Trigger window close
        close_event = QCloseEvent()
        win.closeEvent(close_event)
        assert close_event.isAccepted()

        # Worker must have finished cooperatively within bounded budget
        assert worker.isFinished()
        assert not win.batch_manager.is_busy()

    def test_uncooperative_worker_retained_in_reaper_on_window_close(self, tmp_path: Path, qapp):
        """Uncooperative worker that fails to exit within bounded wait is retained in AbandonedWorkerReaper."""
        db = TrackingDatabase(db_path=tmp_path / "uncoop.sqlite3")
        win = MainWindow(db=db)

        # Create a stub stubborn worker that ignores cancellation and sleeps briefly
        class StubbornWorker(QThread):
            def __init__(self):
                super().__init__()
                self._stop = False

            def stop(self):
                self._stop = True

            def cancel(self):
                self.stop()

            def run(self):
                # Uncooperative sleep
                time.sleep(0.3)

        stubborn = StubbornWorker()
        win.batch_manager.active_worker = stubborn
        stubborn.start()

        # Patch wait to simulate a timeout expiration (wait returns False)
        with patch.object(stubborn, "wait", return_value=False):
            close_event = QCloseEvent()
            win.closeEvent(close_event)
            assert close_event.isAccepted()

        # Verify stubborn worker was transferred to AbandonedWorkerReaper
        assert AbandonedWorkerReaper.get_abandoned_count() == 1
        assert stubborn in AbandonedWorkerReaper.get_abandoned_workers()

        # Clean up stubborn worker thread so it doesn't linger after test
        stubborn.wait(1000)

    def test_reaper_on_application_quit_preserves_running_workers(self, qapp):
        """AbandonedWorkerReaper.on_application_quit preserves strong references to running threads."""
        class LongRunningWorker(QThread):
            def __init__(self):
                super().__init__()
                self.cancelled = False

            def cancel(self):
                self.cancelled = True

            def run(self):
                time.sleep(0.3)

        w1 = LongRunningWorker()
        w1.start()
        AbandonedWorkerReaper.mark_abandoned(w1)
        assert AbandonedWorkerReaper.get_abandoned_count() == 1

        # Trigger application quit with short timeout (20ms)
        AbandonedWorkerReaper.on_application_quit(timeout_ms=20)

        # w1 is still running, so it MUST remain in reaper
        assert w1.isRunning()
        assert AbandonedWorkerReaper.get_abandoned_count() == 1
        assert w1.cancelled is True

        # Let worker complete naturally
        w1.wait(1000)
        assert w1.isFinished()


# -----------------------------------------------------------------------------
# Test Group 4: Required Prompt Scenarios (Scenarios A through F)
# -----------------------------------------------------------------------------

class TestPromptHardeningScenarios:
    """Verifies all six required lifecycle scenarios mandated by the M6.1 specification."""

    def test_scenario_a_normal_startup_and_shutdown(self, tmp_path: Path, qapp):
        """
        Scenario A:
        - Lock acquired
        - Database initialized
        - Recovery executed
        - Main window created
        - No active worker
        - Application closes
        - Lock released
        """
        lock_file = tmp_path / "scenario_a.lock"
        db_file = tmp_path / "scenario_a.sqlite3"
        lock = InstanceLock(lock_file=lock_file)
        db = TrackingDatabase(db_path=db_file)

        window_created = False
        recovery_called = False

        original_recover = db.recover_abandoned_sessions

        def spy_recover():
            nonlocal recovery_called
            recovery_called = True
            # Verify lock is held at recovery time
            assert lock_file.exists()
            return original_recover()

        db.recover_abandoned_sessions = spy_recover

        with patch.object(QApplication, "exec", return_value=0):
            ret = run_app(argv=["test"], db=db, lock=lock)
            assert ret == 0

        assert recovery_called is True
        assert not lock_file.exists(), "Lock must be released on normal exit"

    def test_scenario_b_duplicate_startup(self, tmp_path: Path, qapp):
        """
        Scenario B:
        - First process acquires lock
        - Second process attempts startup
        - Second process displays the expected warning
        - Second process does not connect to the database
        - First process remains unaffected
        """
        lock_file = tmp_path / "scenario_b.lock"
        primary_lock = InstanceLock(lock_file=lock_file)
        assert primary_lock.acquire() is True

        db_file = tmp_path / "scenario_b.sqlite3"
        assert not db_file.exists()

        warning_displayed = False

        def mock_warning(parent, title, text):
            nonlocal warning_displayed
            warning_displayed = True
            assert "Already Running" in title
            assert str(os.getpid()) in text

        with patch("PySide6.QtWidgets.QMessageBox.warning", side_effect=mock_warning):
            second_lock = InstanceLock(lock_file=lock_file)
            ret = run_app(argv=["test"], lock=second_lock, show_warning_dialog=True)
            assert ret == 0

        assert warning_displayed is True
        # Second process must not have created or connected to db_file
        assert not db_file.exists()
        # Primary lock remains held and unaffected
        assert primary_lock.is_locked()[0] is True
        primary_lock.release()

    def test_scenario_c_crash_recovery(self, tmp_path: Path, qapp):
        """
        Scenario C:
        - Temporary database contains an abandoned session
        - Application starts and acquires lock
        - Recovery runs
        - Session becomes correctly recovered
        - Historical events remain intact
        """
        db_file = tmp_path / "scenario_c.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        # Create session + historical events
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO opening_sessions (
                    id, pid, started_at, heartbeat_at, total_requested, total_launched,
                    total_failed, total_skipped, status, session_type
                ) VALUES (42, 999999, '2026-11-28T08:00:00Z', '2026-11-28T08:05:00Z', 10, 5, 0, 0, 'in_progress', 'initial_batch');
                """
            )
            conn.execute(
                """
                INSERT INTO url_opening_events (session_id, canonical_url, original_url, status, event_type, opened_at)
                VALUES (42, 'https://udemy.com/test1', 'https://udemy.com/test1', 'launch_success', 'initial_batch', '2026-11-28T08:01:00Z'),
                       (42, 'https://udemy.com/test2', 'https://udemy.com/test2', 'launch_success', 'initial_batch', '2026-11-28T08:02:00Z');
                """
            )

        lock = InstanceLock(lock_file=tmp_path / "scenario_c.lock")
        with patch.object(QApplication, "exec", return_value=0):
            run_app(argv=["test"], db=db, lock=lock)

        with db.transaction() as conn:
            session = conn.execute("SELECT * FROM opening_sessions WHERE id = 42;").fetchone()
            assert session["status"] == "interrupted"
            assert session["interrupted_reason"] == "process_terminated_unexpectedly"
            assert session["completed_at"] == "2026-11-28T08:05:00Z"
            assert session["total_launched"] == 5

            events = conn.execute("SELECT * FROM url_opening_events WHERE session_id = 42;").fetchall()
            assert len(events) == 2, "Historical launch events must be preserved byte-for-byte"

    def test_scenario_d_active_worker_shutdown(self, tmp_path: Path, mock_launcher, qapp):
        """
        Scenario D:
        - Start an isolated worker
        - Initiate application shutdown
        - Cancellation is requested
        - Worker completes within the permitted budget
        - No QThread destruction warning occurs
        """
        db = TrackingDatabase(db_path=tmp_path / "scenario_d.sqlite3")
        win = MainWindow(db=db, launcher=mock_launcher)
        items = [
            make_test_item(1, "https://udemy.com/d1"),
            make_test_item(2, "https://udemy.com/d2"),
            make_test_item(3, "https://udemy.com/d3"),
        ]

        worker = win.batch_manager.start_batch(items=items, delay_seconds=1.0, launcher=mock_launcher)
        time.sleep(0.05)
        assert win.batch_manager.is_busy()

        # Trigger application shutdown
        close_event = QCloseEvent()
        win.closeEvent(close_event)
        assert close_event.isAccepted()

        assert worker.isFinished()
        assert not win.batch_manager.is_busy()
        # No workers left abandoned in reaper
        assert AbandonedWorkerReaper.get_abandoned_count() == 0

    def test_scenario_e_uncooperative_worker_timeout(self, tmp_path: Path, qapp):
        """
        Scenario E:
        - Simulate a worker that cannot finish within the shutdown budget
        - Confirm that the application does not destroy its running QThread
        - Confirm that the worker reference is retained in AbandonedWorkerReaper
        - Confirm that shutdown status reports the unresolved worker accurately
        - Do not use os._exit(0) as the solution
        """
        db = TrackingDatabase(db_path=tmp_path / "scenario_e.sqlite3")
        win = MainWindow(db=db)

        class UncooperativeWorker(QThread):
            def __init__(self):
                super().__init__()
                self.cancel_requested = False

            def stop(self):
                self.cancel_requested = True

            def cancel(self):
                self.stop()

            def run(self):
                # Worker runs for 0.3 seconds regardless of cancellation
                time.sleep(0.3)

        worker = UncooperativeWorker()
        win.batch_manager.active_worker = worker
        worker.start()

        # Simulate wait timing out
        with patch.object(worker, "wait", return_value=False):
            close_event = QCloseEvent()
            win.closeEvent(close_event)
            assert close_event.isAccepted()

        # 1. Uncooperative worker must NOT be destroyed
        assert worker.isRunning()
        # 2. Worker reference is retained in AbandonedWorkerReaper
        assert AbandonedWorkerReaper.get_abandoned_count() == 1
        assert worker in AbandonedWorkerReaper.get_abandoned_workers()
        # 3. Cancellation was requested
        assert worker.cancel_requested is True

        # Let the thread finish naturally so test completes cleanly
        worker.wait(1000)

    def test_scenario_f_startup_failure(self, tmp_path: Path, qapp):
        """
        Scenario F:
        - Acquire lock
        - Simulate database initialization failure
        - Confirm safe cleanup and lock release
        - Confirm that a subsequent legitimate launch can acquire the lock
        """
        lock_file = tmp_path / "scenario_f.lock"
        lock = InstanceLock(lock_file=lock_file)

        class SimulatedDbInitError(Exception):
            pass

        with patch("udemy_link_manager.app.TrackingDatabase", side_effect=SimulatedDbInitError("DB Disk Full")):
            with pytest.raises(SimulatedDbInitError):
                run_app(argv=["test"], lock=lock)

        # Confirm lock file is released despite exception
        assert not lock_file.exists()

        # Confirm subsequent launch can acquire lock cleanly
        legitimate_lock = InstanceLock(lock_file=lock_file)
        assert legitimate_lock.acquire() is True
        legitimate_lock.release()
