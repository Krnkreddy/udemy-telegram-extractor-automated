"""
tests/test_link_manager/test_shutdown_race_and_resource_lifetime.py
===================================================================

Phase 6.1.3 / 6.1.4: Deterministic Shutdown Race Audit, Real Worker DB Cleanup,
Registration/Dispatch Safety & Real `run_app()` Process Preservation Tests.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from udemy_link_manager.database.tracking_db import InstanceLock, TrackingDatabase
from udemy_link_manager.models import EventType, LinkItem, LinkStatus
from udemy_link_manager.services.analytics_service import (
    AnalyticsContext,
    AnalyticsService,
    OperationCancelledError,
)
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.services.browser_service import (
    BrowserLauncherInterface,
    MockBrowserLauncher,
)
from udemy_link_manager.ui.analytics_models import (
    AbandonedWorkerReaper,
    AnalyticsCoordinator,
    AnalyticsCoordinatorWorker,
)
from udemy_link_manager.workers.opening_worker import OpeningWorker

HELPER_SCRIPT = Path(__file__).parent / "subprocess_lock_helper.py"


def _make_item(idx: int = 1) -> LinkItem:
    return LinkItem(
        index=idx,
        original_url=f"https://www.udemy.com/course/test-course-{idx}/?couponCode=FREE",
        canonical_url=f"https://www.udemy.com/course/test-course-{idx}/",
        course_slug=f"test-course-{idx}",
        coupon_code="FREE",
        status=LinkStatus.REMAINING,
        source="test",
    )


class ConnectionLifecycleTracker:
    """
    Transparent sqlite3.connect instrumentation tracking open, close, commit,
    rollback, SQL statements, progress_handler transitions, and post-marker activity.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.open_count: int = 0
        self.close_count: int = 0
        self.commit_count: int = 0
        self.rollback_count: int = 0
        self.sql_rollbacks: int = 0
        self.progress_handler_clears: int = 0
        self.active_ids: set[int] = set()
        self.events_after_marker: list[str] = []
        self._post_marker: bool = False
        self._orig_connect = sqlite3.connect

    def mark_worker_finished(self) -> None:
        with self._lock:
            self._post_marker = True

    @property
    def active_open_connections(self) -> int:
        with self._lock:
            return len(self.active_ids)

    def _record(self, event: str) -> None:
        with self._lock:
            if self._post_marker:
                self.events_after_marker.append(event)

    def connect(self, *args, **kwargs):
        real_conn = self._orig_connect(*args, **kwargs)
        tracker = self
        conn_id = id(real_conn)
        with self._lock:
            self.open_count += 1
            self.active_ids.add(conn_id)
            if self._post_marker:
                self.events_after_marker.append("connect")

        class _TrackedProxy:
            def __init__(self) -> None:
                object.__setattr__(self, "_closed", False)

            def __setattr__(self, name, value):
                if name == "_closed":
                    object.__setattr__(self, name, value)
                else:
                    setattr(real_conn, name, value)

            def execute(self, sql, *eargs, **ekwargs):
                sql_up = str(sql).strip().upper()
                if sql_up.startswith("ROLLBACK"):
                    with tracker._lock:
                        tracker.sql_rollbacks += 1
                tracker._record(f"execute:{sql_up[:24]}")
                return real_conn.execute(sql, *eargs, **ekwargs)

            def executemany(self, sql, *eargs, **ekwargs):
                tracker._record("executemany")
                return real_conn.executemany(sql, *eargs, **ekwargs)

            def cursor(self, *cargs, **ckwargs):
                real_cur = real_conn.cursor(*cargs, **ckwargs)

                class _TrackedCursor:
                    def execute(self, sql, *eargs, **ekwargs):
                        sql_up = str(sql).strip().upper()
                        if sql_up.startswith("ROLLBACK"):
                            with tracker._lock:
                                tracker.sql_rollbacks += 1
                        tracker._record(f"cursor.execute:{sql_up[:24]}")
                        return real_cur.execute(sql, *eargs, **ekwargs)

                    def __getattr__(self, item):
                        return getattr(real_cur, item)

                return _TrackedCursor()

            def commit(self):
                with tracker._lock:
                    tracker.commit_count += 1
                tracker._record("commit")
                return real_conn.commit()

            def rollback(self):
                with tracker._lock:
                    tracker.rollback_count += 1
                tracker._record("rollback")
                return real_conn.rollback()

            def set_progress_handler(self, handler, n):
                if handler is None and n == 0:
                    with tracker._lock:
                        tracker.progress_handler_clears += 1
                return real_conn.set_progress_handler(handler, n)

            def close(self):
                with tracker._lock:
                    if not self._closed:
                        object.__setattr__(self, "_closed", True)
                        tracker.close_count += 1
                        tracker.active_ids.discard(conn_id)
                tracker._record("close")
                return real_conn.close()

            def __enter__(self):
                real_conn.__enter__()
                return self

            def __exit__(self, exc_type, exc_val, exc_tb):
                return real_conn.__exit__(exc_type, exc_val, exc_tb)

            def __getattr__(self, item):
                return getattr(real_conn, item)

        return _TrackedProxy()


# =============================================================================
# 1. Registration, Start & Shutdown Race Elimination
# =============================================================================

class TestWorkerRegistrationStartAtomicity:
    """Verifies atomic registration/start and lock-free shutdown waits."""

    def test_legacy_split_registration_api_removed_from_public_surface(self):
        """Production and external code cannot call split register_before_start()."""
        assert not hasattr(AbandonedWorkerReaper, "register_before_start")
        assert hasattr(AbandonedWorkerReaper, "register_and_start")

    def test_registration_immediately_before_shutdown_begins(self, qapp):
        """Registering & starting right before drain_workers() cancels and finishes cleanly."""
        class FastWorker(QThread):
            def __init__(self):
                super().__init__()
                self.cancelled = False

            def cancel(self):
                self.cancelled = True

            def run(self):
                for _ in range(10):
                    if self.cancelled:
                        break
                    time.sleep(0.01)

        worker = FastWorker()
        AbandonedWorkerReaper.register_and_start(worker)
        assert AbandonedWorkerReaper.get_active_count() == 1

        clean = AbandonedWorkerReaper.drain_workers(timeout_ms=1000)
        assert clean is True
        assert AbandonedWorkerReaper.get_active_count() == 0
        assert worker.isFinished() is True

    def test_concurrent_registration_and_shutdown_attempts(self, qapp):
        """Deterministic Barrier(2) race between register_and_start and begin_shutdown."""
        for _ in range(5):
            AbandonedWorkerReaper.clear_for_testing()
            barrier = threading.Barrier(2)
            results: dict[str, object] = {"outcome": None, "error": None}

            class QuickWorker(QThread):
                def run(self):
                    time.sleep(0.02)

            worker = QuickWorker()

            def reg_thread():
                barrier.wait()
                try:
                    AbandonedWorkerReaper.register_and_start(worker)
                    results["outcome"] = "registered"
                except RuntimeError as exc:
                    results["outcome"] = "rejected"
                    results["error"] = str(exc)

            def shutdown_thread():
                barrier.wait()
                AbandonedWorkerReaper.begin_shutdown()

            t1 = threading.Thread(target=reg_thread)
            t2 = threading.Thread(target=shutdown_thread)
            t1.start()
            t2.start()
            t1.join(timeout=5.0)
            t2.join(timeout=5.0)

            assert AbandonedWorkerReaper.is_shutting_down() is True
            if results["outcome"] == "rejected":
                assert "application shutdown in progress" in str(results["error"])
                assert worker not in AbandonedWorkerReaper._ACTIVE_WORKERS
                assert not worker.isRunning()
            else:
                assert results["outcome"] == "registered"
                assert AbandonedWorkerReaper.drain_workers(timeout_ms=1000) is True
                assert worker.isFinished() is True

    def test_worker_start_failure_cleans_up_reaper_and_dispatchers(self, tmp_path: Path, qapp):
        """Failed start() unregisters reaper AND clears BatchManager / AnalyticsCoordinator state."""
        # A. Direct reaper failure cleanup
        class FailingWorker(QThread):
            def start(self, priority=None):
                raise RuntimeError("OS failed to allocate thread stack")

        failing = FailingWorker()
        with pytest.raises(RuntimeError, match="OS failed to allocate thread stack"):
            AbandonedWorkerReaper.register_and_start(failing)
        assert failing not in AbandonedWorkerReaper._ACTIVE_WORKERS
        assert AbandonedWorkerReaper.get_active_count() == 0

        # B. BatchManager.start_batch() clears active_worker on start failure
        db = TrackingDatabase(db_path=tmp_path / "bm_fail.sqlite3")
        bm = BatchManager(db=db)
        with patch.object(OpeningWorker, "start", side_effect=RuntimeError("Thread limit")):
            with pytest.raises(RuntimeError, match="Thread limit"):
                bm.start_batch([_make_item(1)], launcher=MockBrowserLauncher())
        assert bm.active_worker is None
        assert bm.is_busy() is False
        assert AbandonedWorkerReaper.get_active_count() == 0

        # C. AnalyticsCoordinator._dispatch_worker() clears _active_worker on start failure
        service = AnalyticsService(db_path=tmp_path / "coord_fail.sqlite3")
        coord = AnalyticsCoordinator(service=service)
        with patch.object(AnalyticsCoordinatorWorker, "start", side_effect=RuntimeError("Coord thread fail")):
            with pytest.raises(RuntimeError, match="Coord thread fail"):
                coord.refresh(AnalyticsContext())
        assert coord.active_worker is None
        assert AbandonedWorkerReaper.get_active_count() == 0

    def test_concurrent_batch_manager_and_coordinator_vs_drain(self, tmp_path: Path, qapp):
        """Races real production dispatchers against drain_workers() using Barrier(2)."""
        # A. BatchManager vs drain_workers
        db = TrackingDatabase(db_path=tmp_path / "bm_race.sqlite3")
        bm = BatchManager(db=db)
        barrier = threading.Barrier(2)
        outcome: dict[str, object] = {"worker": None, "err": None}

        def launch_batch():
            barrier.wait()
            try:
                outcome["worker"] = bm.start_batch([_make_item(1)], delay_seconds=0.05, launcher=MockBrowserLauncher())
            except RuntimeError as exc:
                outcome["err"] = str(exc)

        def trigger_drain():
            barrier.wait()
            AbandonedWorkerReaper.drain_workers(timeout_ms=1000)

        t1 = threading.Thread(target=launch_batch)
        t2 = threading.Thread(target=trigger_drain)
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)

        if outcome["err"] is not None:
            assert bm.active_worker is None
            assert AbandonedWorkerReaper.get_active_count() == 0
        else:
            w = outcome["worker"]
            assert isinstance(w, OpeningWorker)
            assert AbandonedWorkerReaper.drain_workers(timeout_ms=1500) is True
            assert w.isFinished() is True

        AbandonedWorkerReaper.clear_for_testing()

        # B. AnalyticsCoordinator vs drain_workers
        service = AnalyticsService(db_path=db.db_path)
        coord = AnalyticsCoordinator(service=service)
        barrier2 = threading.Barrier(2)
        coord_res: dict[str, int] = {}

        def launch_refresh():
            barrier2.wait()
            coord_res["gen"] = coord.refresh(AnalyticsContext())

        def trigger_drain2():
            barrier2.wait()
            AbandonedWorkerReaper.drain_workers(timeout_ms=1000)

        t3 = threading.Thread(target=launch_refresh)
        t4 = threading.Thread(target=trigger_drain2)
        t3.start()
        t4.start()
        t3.join(timeout=5.0)
        t4.join(timeout=5.0)

        if coord_res["gen"] == -1:
            assert coord.active_worker is None
        else:
            assert AbandonedWorkerReaper.drain_workers(timeout_ms=1500) is True
        coord.shutdown(timeout_ms=500)

    def test_drain_workers_does_not_hold_lock_across_blocking_wait(self, qapp):
        """
        Proves drain_workers() releases _LOCK before calling w.wait(), preventing
        lock contention/deadlocks with status probes or callbacks, and never discards active workers.
        """
        proceed = threading.Event()
        entered_run = threading.Event()

        class BlockingWorker(QThread):
            def cancel(self):
                pass

            def run(self):
                entered_run.set()
                proceed.wait(timeout=5.0)

        w = BlockingWorker()
        AbandonedWorkerReaper.register_and_start(w)
        assert entered_run.wait(timeout=2.0) is True

        drain_done = threading.Event()
        drain_result = []

        def run_drain():
            drain_result.append(AbandonedWorkerReaper.drain_workers(timeout_ms=600))
            drain_done.set()

        dt = threading.Thread(target=run_drain)
        dt.start()

        # Give drain_workers a moment to enter w.wait(600ms)
        time.sleep(0.05)

        # Acquire state methods on another thread while drain_workers is blocked in wait():
        # If drain_workers held _LOCK, this would block ~550ms instead of <50ms.
        t0 = time.perf_counter()
        assert AbandonedWorkerReaper.is_shutting_down() is True
        assert AbandonedWorkerReaper.has_active_workers() is True
        assert AbandonedWorkerReaper.get_active_count() == 1
        assert w in AbandonedWorkerReaper._ACTIVE_WORKERS
        probe_elapsed = time.perf_counter() - t0
        assert probe_elapsed < 0.15, f"Lock held during drain wait! Probe took {probe_elapsed:.3f}s"

        proceed.set()
        assert drain_done.wait(timeout=3.0) is True
        assert drain_result == [True]
        assert w.isFinished() is True


# =============================================================================
# 2. Real Production Worker DB Connection Lifecycle & Cancellation Cleanup
# =============================================================================

class TestProductionWorkerDatabaseLifecycle:
    """Proves real OpeningWorker & AnalyticsCoordinatorWorker DB cleanup and rollback."""

    def test_opening_worker_normal_completion_closes_connections_before_finished(self, tmp_path: Path, qapp):
        db = TrackingDatabase(db_path=tmp_path / "open_normal.sqlite3")
        items = [_make_item(1), _make_item(2)]
        tracker = ConnectionLifecycleTracker()
        finished_state: dict[str, object] = {}
        done_evt = threading.Event()

        with patch("sqlite3.connect", side_effect=tracker.connect):
            worker = OpeningWorker(
                items=items,
                delay_seconds=0.01,
                db=db,
                launcher=MockBrowserLauncher(),
            )

            def on_finished():
                finished_state["is_finished"] = worker.isFinished()
                finished_state["open_count"] = tracker.open_count
                finished_state["close_count"] = tracker.close_count
                finished_state["active_conns"] = tracker.active_open_connections
                finished_state["commits"] = tracker.commit_count
                tracker.mark_worker_finished()
                done_evt.set()

            worker.finished.connect(on_finished)
            AbandonedWorkerReaper.register_and_start(worker)

            t0 = time.time()
            while not done_evt.is_set() and (time.time() - t0 < 5.0):
                qapp.processEvents()
                time.sleep(0.01)

        assert done_evt.is_set() is True
        assert finished_state["is_finished"] is True
        assert finished_state["open_count"] >= 4
        assert finished_state["close_count"] == finished_state["open_count"]
        assert finished_state["active_conns"] == 0
        assert finished_state["commits"] >= 4
        assert tracker.events_after_marker == []

    def test_analytics_worker_normal_completion_closes_connections_before_finished(self, tmp_path: Path, qapp):
        db = TrackingDatabase(db_path=tmp_path / "analytics_normal.sqlite3")
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO opened_links (
                    canonical_url, original_url, source_file,
                    first_opened_at, last_opened_at, opening_status,
                    open_count, is_favorite, tags, notes
                ) VALUES (
                    'https://www.udemy.com/course/a/',
                    'https://www.udemy.com/course/a/?coupon=1',
                    'test_source',
                    '2026-11-20T11:00:00+00:00',
                    '2026-11-20T11:00:00+00:00',
                    'opened',
                    1,
                    0,
                    '',
                    ''
                );
                """
            )
            conn.execute(
                """
                INSERT INTO url_opening_events (
                    canonical_url, original_url, opened_at, event_type, status
                ) VALUES (
                    'https://www.udemy.com/course/a/',
                    'https://www.udemy.com/course/a/?coupon=1',
                    '2026-11-20T11:00:00+00:00',
                    'initial_batch',
                    'launch_requested'
                );
                """
            )

        tracker = ConnectionLifecycleTracker()
        service = AnalyticsService(db_path=db.db_path)
        coord = AnalyticsCoordinator(service=service)
        loaded = []
        failed = []
        done_evt = threading.Event()
        finished_snapshot: dict[str, object] = {}

        with patch("sqlite3.connect", side_effect=tracker.connect):
            coord.data_loaded.connect(lambda snap: loaded.append(snap))
            coord.load_failed.connect(lambda m, t, c: failed.append((m, t, c)))
            coord.refresh(AnalyticsContext())
            worker = coord.active_worker
            assert worker is not None

            def on_finished():
                finished_snapshot["is_finished"] = worker.isFinished()
                finished_snapshot["open"] = tracker.open_count
                finished_snapshot["close"] = tracker.close_count
                finished_snapshot["active"] = tracker.active_open_connections
                finished_snapshot["clears"] = tracker.progress_handler_clears
                tracker.mark_worker_finished()
                done_evt.set()

            worker.finished.connect(on_finished)
            t0 = time.time()
            while (not done_evt.is_set() or (not loaded and not failed)) and (time.time() - t0 < 5.0):
                qapp.processEvents()
                time.sleep(0.01)

        assert done_evt.is_set() is True
        assert failed == []
        assert len(loaded) == 1
        assert finished_snapshot["is_finished"] is True
        assert finished_snapshot["open"] >= 1
        assert finished_snapshot["close"] == finished_snapshot["open"]
        assert finished_snapshot["active"] == 0
        assert finished_snapshot["clears"] >= 1
        assert tracker.events_after_marker == []
        coord.shutdown(timeout_ms=500)

    def test_analytics_worker_exception_rolls_back_and_closes_connections(self, tmp_path: Path, qapp):
        """Non-retryable DB exception mid-snapshot executes ROLLBACK, clears progress handler, closes connection."""
        db = TrackingDatabase(db_path=tmp_path / "analytics_exc.sqlite3")
        tracker = ConnectionLifecycleTracker()
        service = AnalyticsService(db_path=db.db_path)

        def broken_daily(*args, **kwargs):
            err = sqlite3.DatabaseError("database disk image is malformed")
            err.sqlite_errorcode = 11  # SQLITE_CORRUPT (Tier 7, non-retryable)
            raise err

        failed_events: list[tuple[str, str, int]] = []
        done_evt = threading.Event()
        finished_state: dict[str, object] = {}

        with patch("sqlite3.connect", side_effect=tracker.connect), patch.object(
            service, "get_daily_velocity", side_effect=broken_daily
        ):
            worker = AnalyticsCoordinatorWorker(service=service, context=AnalyticsContext(), generation=1)
            worker.snapshot_failed.connect(lambda g, msg, tier, code: failed_events.append((msg, tier, code)))

            def on_finished():
                finished_state["is_finished"] = worker.isFinished()
                finished_state["open"] = tracker.open_count
                finished_state["close"] = tracker.close_count
                finished_state["active"] = tracker.active_open_connections
                finished_state["sql_rollbacks"] = tracker.sql_rollbacks
                finished_state["clears"] = tracker.progress_handler_clears
                tracker.mark_worker_finished()
                done_evt.set()

            worker.finished.connect(on_finished)
            AbandonedWorkerReaper.register_and_start(worker)

            t0 = time.time()
            while (not done_evt.is_set() or not failed_events) and (time.time() - t0 < 5.0):
                qapp.processEvents()
                time.sleep(0.01)

        assert done_evt.is_set() is True
        assert len(failed_events) == 1
        assert failed_events[0][2] == 11
        assert finished_state["is_finished"] is True
        assert finished_state["open"] >= 1
        assert finished_state["close"] == finished_state["open"]
        assert finished_state["active"] == 0
        assert finished_state["sql_rollbacks"] >= 1
        assert finished_state["clears"] >= 1
        assert tracker.events_after_marker == []

    def test_opening_worker_exception_rolls_back_and_closes_connections(self, tmp_path: Path, qapp):
        db = TrackingDatabase(db_path=tmp_path / "open_exc.sqlite3")
        # Inject real SQLite mid-transaction ABORT trigger after opened_links insert
        with db.transaction() as conn:
            conn.execute(
                """
                CREATE TRIGGER abort_event_insert BEFORE INSERT ON url_opening_events
                BEGIN
                    SELECT RAISE(ABORT, 'Injected mid-transaction DB failure');
                END;
                """
            )

        tracker = ConnectionLifecycleTracker()
        errors: list[str] = []
        done_evt = threading.Event()
        finished_state: dict[str, object] = {}

        with patch("sqlite3.connect", side_effect=tracker.connect):
            worker = OpeningWorker(
                items=[_make_item(1)],
                delay_seconds=0.01,
                db=db,
                launcher=MockBrowserLauncher(),
            )
            worker.error_occurred.connect(lambda msg: errors.append(msg))

            def on_finished():
                finished_state["is_finished"] = worker.isFinished()
                finished_state["open"] = tracker.open_count
                finished_state["close"] = tracker.close_count
                finished_state["active"] = tracker.active_open_connections
                finished_state["rollbacks"] = tracker.rollback_count
                tracker.mark_worker_finished()
                done_evt.set()

            worker.finished.connect(on_finished)
            AbandonedWorkerReaper.register_and_start(worker)

            t0 = time.time()
            while not done_evt.is_set() and (time.time() - t0 < 5.0):
                qapp.processEvents()
                time.sleep(0.01)

        assert done_evt.is_set() is True
        assert len(errors) == 1
        assert "Injected mid-transaction DB failure" in errors[0]
        assert finished_state["is_finished"] is True
        assert finished_state["rollbacks"] >= 1
        assert finished_state["open"] >= 2
        assert finished_state["close"] == finished_state["open"]
        assert finished_state["active"] == 0
        assert tracker.events_after_marker == []

        # Verify rolled back: opened_links MUST have 0 rows despite first INSERT before trigger abort
        with db.transaction() as conn:
            opened_cnt = conn.execute("SELECT COUNT(*) FROM opened_links;").fetchone()[0]
            sess = conn.execute("SELECT status FROM opening_sessions ORDER BY id DESC LIMIT 1;").fetchone()
        assert opened_cnt == 0
        assert sess is not None and sess["status"] == "failed"

    def test_opening_worker_cancellation_during_batch_closes_connections_safely(self, tmp_path: Path, qapp):
        """Cancels real OpeningWorker mid-batch and proves DB session update + connection closure."""
        db = TrackingDatabase(db_path=tmp_path / "open_cancel.sqlite3")
        item1_launching = threading.Event()
        allow_item1_return = threading.Event()

        class CoordinatedLauncher(BrowserLauncherInterface):
            def __init__(self) -> None:
                self.launched: list[str] = []

            def launch(self, url: str) -> tuple[bool, str]:
                self.launched.append(url)
                if len(self.launched) == 1:
                    item1_launching.set()
                    allow_item1_return.wait(timeout=5.0)
                return True, "OK"

        launcher = CoordinatedLauncher()
        tracker = ConnectionLifecycleTracker()
        done_evt = threading.Event()
        finished_state: dict[str, object] = {}

        with patch("sqlite3.connect", side_effect=tracker.connect):
            worker = OpeningWorker(
                items=[_make_item(1), _make_item(2), _make_item(3)],
                delay_seconds=0.2,
                db=db,
                launcher=launcher,
            )

            def on_finished():
                finished_state["is_finished"] = worker.isFinished()
                finished_state["open"] = tracker.open_count
                finished_state["close"] = tracker.close_count
                finished_state["active"] = tracker.active_open_connections
                tracker.mark_worker_finished()
                done_evt.set()

            worker.finished.connect(on_finished)
            AbandonedWorkerReaper.register_and_start(worker)

            # Wait deterministically until item 1 launch is in flight, then cancel worker
            assert item1_launching.wait(timeout=3.0) is True
            worker.cancel()
            allow_item1_return.set()

            t0 = time.time()
            while not done_evt.is_set() and (time.time() - t0 < 5.0):
                qapp.processEvents()
                time.sleep(0.01)

        assert done_evt.is_set() is True
        assert finished_state["is_finished"] is True
        assert len(launcher.launched) == 1
        assert finished_state["close"] == finished_state["open"]
        assert finished_state["active"] == 0
        assert tracker.events_after_marker == []

        with db.transaction() as conn:
            sess = conn.execute("SELECT status, total_launched FROM opening_sessions ORDER BY id DESC LIMIT 1;").fetchone()
        assert sess is not None
        assert sess["status"] == "stopped"
        assert sess["total_launched"] == 1

    def test_analytics_worker_cancellation_during_query_rolls_back_and_closes(self, tmp_path: Path, qapp):
        """
        Cancels real AnalyticsCoordinatorWorker mid-snapshot while SQLite transaction is pinned;
        proves ROLLBACK, progress_handler cleanup, connection closure, and snapshot_cancelled.
        """
        db = TrackingDatabase(db_path=tmp_path / "analytics_cancel.sqlite3")
        tracker = ConnectionLifecycleTracker()
        service = AnalyticsService(db_path=db.db_path)

        entered_stage2 = threading.Event()
        cancel_issued = threading.Event()
        orig_daily = service.get_daily_velocity

        def gated_daily(*args, **kwargs):
            entered_stage2.set()
            cancel_issued.wait(timeout=5.0)
            return orig_daily(*args, **kwargs)

        cancelled_gens: list[int] = []
        done_evt = threading.Event()
        finished_state: dict[str, object] = {}

        with patch("sqlite3.connect", side_effect=tracker.connect), patch.object(
            service, "get_daily_velocity", side_effect=gated_daily
        ):
            worker = AnalyticsCoordinatorWorker(service=service, context=AnalyticsContext(), generation=1)
            worker.snapshot_cancelled.connect(lambda g: cancelled_gens.append(g))

            def on_finished():
                finished_state["is_finished"] = worker.isFinished()
                finished_state["open"] = tracker.open_count
                finished_state["close"] = tracker.close_count
                finished_state["active"] = tracker.active_open_connections
                finished_state["sql_rollbacks"] = tracker.sql_rollbacks
                finished_state["clears"] = tracker.progress_handler_clears
                tracker.mark_worker_finished()
                done_evt.set()

            worker.finished.connect(on_finished)
            AbandonedWorkerReaper.register_and_start(worker)

            assert entered_stage2.wait(timeout=3.0) is True
            worker.cancel()
            cancel_issued.set()

            t0 = time.time()
            while not done_evt.is_set() and (time.time() - t0 < 5.0):
                qapp.processEvents()
                time.sleep(0.01)

        assert done_evt.is_set() is True
        assert cancelled_gens == [1]
        assert finished_state["is_finished"] is True
        assert finished_state["open"] >= 1
        assert finished_state["close"] == finished_state["open"]
        assert finished_state["active"] == 0
        assert finished_state["sql_rollbacks"] >= 1
        assert finished_state["clears"] >= 1
        assert tracker.events_after_marker == []

    def test_reaper_retains_active_worker_across_drain_and_releases_after_finish(self, tmp_path: Path, qapp):
        """Real OpeningWorker is NOT discarded during drain timeout; reaped only after isFinished()."""
        db = TrackingDatabase(db_path=tmp_path / "reaper_retain.sqlite3")
        in_launch = threading.Event()
        allow_finish = threading.Event()

        class BlockingLauncher(BrowserLauncherInterface):
            def launch(self, url: str) -> tuple[bool, str]:
                in_launch.set()
                allow_finish.wait(timeout=5.0)
                return True, "OK"

        class NonCancellingWorker(OpeningWorker):
            def stop(self) -> None:
                pass  # Wait for current launch gate

        worker = NonCancellingWorker(
            items=[_make_item(1)],
            delay_seconds=0.05,
            db=db,
            launcher=BlockingLauncher(),
        )
        real_delete = worker.deleteLater
        worker.deleteLater = MagicMock(side_effect=real_delete)  # type: ignore

        AbandonedWorkerReaper.register_and_start(worker)
        assert in_launch.wait(timeout=3.0) is True

        # Drain expires -> worker MUST stay tracked and deleteLater MUST NOT run
        assert AbandonedWorkerReaper.drain_workers(timeout_ms=30) is False
        assert worker.isFinished() is False
        assert worker in AbandonedWorkerReaper._ACTIVE_WORKERS
        assert worker.deleteLater.call_count == 0

        AbandonedWorkerReaper.mark_abandoned(worker)
        assert worker in AbandonedWorkerReaper._ABANDONED_WORKERS

        # Release worker to complete naturally
        allow_finish.set()
        assert worker.wait(3000) is True
        for _ in range(50):
            qapp.processEvents()
            if worker not in AbandonedWorkerReaper._ACTIVE_WORKERS:
                break
            time.sleep(0.01)

        assert worker.isFinished() is True
        assert worker not in AbandonedWorkerReaper._ACTIVE_WORKERS
        assert worker not in AbandonedWorkerReaper._ABANDONED_WORKERS
        assert worker.deleteLater.call_count >= 1


# =============================================================================
# 3. Finite Timeout Safety, Real run_app(), Launcher & Cross-Process Lock
# =============================================================================

class TestProcessPreservationAndFiniteTimeoutSafety:
    """Proves real `run_app()` and `open_link_manager.py` preservation across finite timeouts."""

    def test_wait_for_all_workers_finite_timeout_warns_and_keeps_waiting(self, qapp, capsys):
        """wait_for_all_workers(timeout_ms=50) warns after 50ms but keeps blocking until finish."""
        proceed = threading.Event()
        started = threading.Event()

        class GatedWorker(QThread):
            def run(self):
                started.set()
                proceed.wait(timeout=5.0)

        w = GatedWorker()
        AbandonedWorkerReaper.register_and_start(w)
        assert started.wait(timeout=2.0) is True

        # Release worker only after 0.22s (well beyond 50ms threshold)
        releaser = threading.Timer(0.22, proceed.set)
        releaser.start()

        t0 = time.perf_counter()
        completed = AbandonedWorkerReaper.wait_for_all_workers(poll_interval_ms=20, timeout_ms=50)
        elapsed = time.perf_counter() - t0
        releaser.join(timeout=2.0)

        err = capsys.readouterr().err
        assert completed is True
        assert elapsed >= 0.18, f"wait_for_all_workers exited too early ({elapsed:.3f}s) before worker finished!"
        assert "Preservation wait threshold (50ms) exceeded" in err
        assert w.isFinished() is True
        assert AbandonedWorkerReaper.get_active_count() == 0

    @pytest.mark.parametrize("use_launcher", [False, True], ids=["run_app_direct", "open_link_manager_entry"])
    def test_real_run_app_preservation_holds_lock_past_finite_timeout_until_worker_completes(
        self, tmp_path: Path, use_launcher: bool
    ):
        """
        Real subprocess exercising `run_app()` (and `open_link_manager.main()`) with
        finite `max_shutdown_wait_ms=100` while a real OpeningWorker writes to SQLite:
        1. Protected OpeningWorker is active inside Process A.
        2. `app.exec()` returns -> drain_workers(50ms) expires.
        3. Finite `max_shutdown_wait_ms=100ms` expires and emits stderr warning.
        4. Process A does NOT exit (`poll() is None`).
        5. Independent Process B fails to acquire `.oslock` while warning has fired.
        6. Parent releases worker gate; worker finishes DB writes & closes handles.
        7. Process A releases lock cleanly and exits 0.
        8. Independent Process B now acquires `.oslock`.
        """
        lock_file = tmp_path / "real_pres.lock"
        db_file = tmp_path / "real_pres.sqlite3"
        ready_file = tmp_path / "ready.txt"
        active_file = tmp_path / "active.txt"
        release_file = tmp_path / "release.txt"
        finished_file = tmp_path / "finished.txt"

        cmd = [
            sys.executable,
            str(HELPER_SCRIPT),
            "run_real_app_preservation",
            str(lock_file),
            str(db_file),
            "50",
            "100",
            str(ready_file),
            str(active_file),
            str(release_file),
            str(finished_file),
        ]
        if use_launcher:
            cmd.append("launcher")

        p_a = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        stderr_lines: list[str] = []
        warned_evt = threading.Event()

        def _read_stderr():
            assert p_a.stderr is not None
            for line in p_a.stderr:
                stderr_lines.append(line)
                if "Preservation wait threshold (100ms) exceeded" in line:
                    warned_evt.set()

        reader = threading.Thread(target=_read_stderr, daemon=True)
        reader.start()

        try:
            # 1. Wait for Process A & OpeningWorker active in SQLite launch
            t0 = time.time()
            while not ready_file.exists() or not active_file.exists():
                if p_a.poll() is not None:
                    raise RuntimeError(f"Process A exited early with {p_a.returncode}: {''.join(stderr_lines)}")
                if time.time() - t0 > 25.0:
                    raise TimeoutError(f"Timed out waiting for Process A worker startup: {''.join(stderr_lines)}")
                time.sleep(0.02)

            # 2. Wait deterministically until finite 100ms timeout expires and logs warning
            assert warned_evt.wait(timeout=8.0) is True, (
                f"Expected finite timeout warning diagnostic on stderr; got: {''.join(stderr_lines)}"
            )

            # 3. Process A MUST remain alive holding kernel lock
            assert p_a.poll() is None, "Process A terminated prematurely upon finite timeout!"

            # 4. Second independent process MUST fail to acquire lock
            p_b_blocked = subprocess.run(
                [sys.executable, str(HELPER_SCRIPT), "try_acquire", str(lock_file)],
                capture_output=True,
                text=True,
                timeout=10.0,
            )
            assert p_b_blocked.returncode == 1
            assert "FAILED" in p_b_blocked.stdout

            # 5. Allow protected OpeningWorker to complete its DB writes & close
            release_file.write_text("GO", encoding="utf-8")

            # 6. Process A exits cleanly with code 0 after worker completes
            ret_a = p_a.wait(timeout=10.0)
            reader.join(timeout=2.0)
            assert ret_a == 0, f"Process A exited with {ret_a}: {''.join(stderr_lines)}"
            assert finished_file.exists() is True

            # Verify DB persisted cleanly
            verify_db = TrackingDatabase(db_path=db_file)
            rec = verify_db.get_opened_status("https://www.udemy.com/course/preservation-test/")
            assert rec is not None and rec["opening_status"] == "launch_requested"

            # 7. Independent Process B can NOW acquire the lock
            p_b_after = subprocess.run(
                [sys.executable, str(HELPER_SCRIPT), "try_acquire", str(lock_file)],
                capture_output=True,
                text=True,
                timeout=10.0,
            )
            assert p_b_after.returncode == 0
            assert "ACQUIRED" in p_b_after.stdout
        finally:
            release_file.write_text("GO", encoding="utf-8")
            if p_a.poll() is None:
                p_a.kill()
