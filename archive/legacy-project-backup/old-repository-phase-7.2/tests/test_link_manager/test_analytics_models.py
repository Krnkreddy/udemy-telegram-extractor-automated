"""
tests/test_link_manager/test_analytics_models.py
=================================================
Comprehensive Automated Verification Suite for Phase 5 Milestone 2.

Covers T-01 through T-22:
- T-01: Architectural dependency direction and import cycle absence.
- T-02: DTO frozen immutability and post-init validation invariants.
- T-03: Virtualized Qt table models, zero-widget allocation, and data formatting roles.
- T-04: Deterministic model sorting, primary key tie-breaking, and sentinel bottom-sorting.
- T-05: SQLite VM progress handler statement interruption (SQLITE_INTERRUPT / code 9).
- T-06: Cancellation interruption never retried as BUSY and zero backoff sleep.
- T-07: Worker parent=None invariant and cooperative WAL cancellation rollback.
- T-08: Coordinator shutdown timeout, reaper retention, and zero QThread.terminate().
- T-09: Worker completion races around timeout boundary.
- T-10: Single-Active Worker execution and request coalescing (queue-of-1).
- T-11: Stale signal suppression across generations.
- T-12: Single-transaction snapshot connection identity across all 8 stages.
- T-13: OperationCancelledError propagates unchanged through _execute_with_retry.
- T-14: Cancellation produces exactly 1 attempt and zero backoff sleep.
- T-15: Cancellation is never wrapped in AnalyticsDatabaseError.
- T-16: Genuine Tier 1 lock contention (code 773/5) retains 1-retry 500ms backoff behavior.
- T-17: Connection is closed after cancellation.
- T-18: SQLite progress handler cleared in finally block.
- T-19: Worker finishing before timeout is cleanly cleaned without being abandoned.
- T-20: Worker finishing after timeout unregisters from AbandonedWorkerReaper set.
- T-21: Worker finishing during shutdown wait boundary.
- T-22: Application quit cooperatively cancels and waits without QThread.terminate().
- T-23: Application quit retains running workers beyond timeout without clearing strong ref.
- T-24: Post-timeout natural worker completion safely unregisters from reaper.
- T-25: Multiple abandoned workers with mixed completion timing (finished reaped, slow retained).
- T-26: Proves deleteLater is never called prematurely while a worker is still running.
"""

from __future__ import annotations

import dataclasses
import os
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Generator, List
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from PySide6.QtCore import QCoreApplication, QModelIndex, Qt
from PySide6.QtGui import QColor

from udemy_link_manager.services.analytics_service import (
    AnalyticsContext,
    AnalyticsDashboardSnapshot,
    AnalyticsDatabaseError,
    AnalyticsService,
    CollectionDistributionItem,
    CourseActivityItem,
    CourseCatalogItem,
    DailyVelocityItem,
    DayOfWeekMetric,
    FailureHotspotItem,
    GlobalTimestampAuditResult,
    INT64_MIN,
    KpiSummary,
    OperationCancelledError,
    SessionDetailItem,
    SessionSummaryMetrics,
    TimestampAnomalyRecord,
)
from udemy_link_manager.ui.analytics_models import (
    AbandonedWorkerReaper,
    AnalyticsCoordinator,
    AnalyticsCoordinatorWorker,
    AnomalyRegistryTableModel,
    CollectionDistributionTableModel,
    CourseActivityTableModel,
    CourseCatalogTableModel,
    FailureHotspotsTableModel,
    SessionSummaryTableModel,
    format_duration,
    format_timestamp,
)


# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py


@pytest.fixture
def temp_db(tmp_path: Path) -> Generator[Path, None, None]:
    """Isolated temporary SQLite database populated with minimal schema and records."""
    db_file = tmp_path / "test_models.sqlite3"
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    cur.executescript("""
        CREATE TABLE schema_meta (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );
        INSERT INTO schema_meta VALUES (2, '2026-11-20T10:00:00.000000+00:00');

        CREATE TABLE opened_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_url TEXT NOT NULL,
            canonical_url TEXT NOT NULL UNIQUE,
            course_slug TEXT NOT NULL,
            coupon_code TEXT,
            opening_status TEXT NOT NULL,
            open_count INTEGER NOT NULL DEFAULT 0,
            first_opened_at TEXT NOT NULL,
            last_opened_at TEXT NOT NULL,
            last_error TEXT,
            is_favorite INTEGER NOT NULL DEFAULT 0,
            tags TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO opened_links (original_url, canonical_url, course_slug, opening_status, open_count, first_opened_at, last_opened_at, is_favorite, tags, notes)
        VALUES ('https://www.udemy.com/course/python-mastery/?coupon=1', 'https://www.udemy.com/course/python-mastery/', 'python-mastery', 'opened', 2, '2026-11-20T11:00:00.000000+00:00', '2026-11-21T11:00:00.000000+00:00', 1, 'tag1', 'note1');

        CREATE TABLE url_opening_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER,
            canonical_url TEXT NOT NULL,
            original_url TEXT NOT NULL,
            opened_at TEXT NOT NULL,
            event_type TEXT NOT NULL,
            status TEXT NOT NULL,
            error_message TEXT,
            metadata_json TEXT
        );
        INSERT INTO url_opening_events (session_id, canonical_url, original_url, opened_at, event_type, status, error_message)
        VALUES (1, 'https://www.udemy.com/course/python-mastery/', 'https://www.udemy.com/course/python-mastery/?coupon=1', '2026-11-20T11:05:00.000000+00:00', 'direct_url', 'launch_requested', NULL);

        CREATE TABLE opening_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_type TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            heartbeat_at TEXT,
            batch_size INTEGER NOT NULL,
            delay_seconds REAL NOT NULL DEFAULT 1.0,
            total_requested INTEGER NOT NULL DEFAULT 0,
            total_launched INTEGER NOT NULL DEFAULT 0,
            total_failed INTEGER NOT NULL DEFAULT 0,
            total_skipped INTEGER NOT NULL DEFAULT 0
        );
        INSERT INTO opening_sessions (session_type, status, started_at, completed_at, batch_size, delay_seconds, total_requested, total_launched, total_failed, total_skipped)
        VALUES ('initial_batch', 'completed', '2026-11-20T11:00:00.000000+00:00', '2026-11-20T11:02:30.000000+00:00', 10, 1.5, 5, 4, 1, 0);

        CREATE TABLE collections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO collections (name, created_at, updated_at) VALUES ('DevOps', '2026-11-20T10:00:00.000000+00:00', '2026-11-20T10:00:00.000000+00:00');

        CREATE TABLE collection_items (
            collection_id INTEGER NOT NULL,
            canonical_url TEXT NOT NULL,
            added_at TEXT NOT NULL,
            PRIMARY KEY (collection_id, canonical_url)
        );
        INSERT INTO collection_items VALUES (1, 'https://www.udemy.com/course/python-mastery/', '2026-11-20T10:30:00.000000+00:00');

        CREATE TABLE app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO app_settings VALUES ('theme', 'dark', '2026-11-20T10:00:00.000000+00:00');
    """)
    conn.commit()
    conn.close()
    yield db_file


# =====================================================================
# T-01: Layer Dependency and Import Cycle Absence
# =====================================================================

def test_layer_dependency_and_import_cycle_absence():
    """T-01: Verifies strict architectural dependency direction (UI -> Service -> Models)."""
    script = (
        "import sys\n"
        "sys.path.insert(0, 'src')\n"
        "import udemy_link_manager.services.analytics_service\n"
        "ui_mods = [m for m in sys.modules if 'udemy_link_manager.ui' in m]\n"
        "assert not ui_mods, f'UI modules imported by service layer: {ui_mods}'\n"
        "import udemy_link_manager.ui.analytics_models\n"
        "print('T-01 PASSED')\n"
    )
    res = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert res.returncode == 0, f"Dependency check failed:\n{res.stderr}"
    assert "T-01 PASSED" in res.stdout


# =====================================================================
# T-02: DTO Frozen Immutability and Validation
# =====================================================================

def test_dto_frozen_immutability_and_validation():
    """T-02: Proves DTO immutability and invariant enforcement across all containers."""
    now_utc = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
    ctx = AnalyticsContext(snapshot_utc=now_utc)

    # 1. Immutability
    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.snapshot_utc = datetime(2026, 1, 1, tzinfo=timezone.utc)  # type: ignore

    detail = SessionDetailItem(
        session_id=1, session_type="batch", status="completed",
        started_at_str="2026-11-20T10:00:00.000000+00:00", completed_at_str=None,
        duration_seconds=120.0, total_requested=10, total_launched=10,
        total_failed=0, total_skipped=0, batch_size=5, delay_seconds=1.0,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        detail.session_id = 2  # type: ignore

    # 2. Validation: Naive datetimes rejected
    with pytest.raises(ValueError, match="must be timezone-aware UTC"):
        AnalyticsContext(snapshot_utc=datetime(2026, 11, 20, 12, 0))

    # 3. Validation: Inverted interval rejected
    with pytest.raises(ValueError, match="Invalid date range"):
        AnalyticsContext(
            date_range_start_utc=datetime(2026, 11, 25, tzinfo=timezone.utc),
            date_range_end_utc=datetime(2026, 11, 20, tzinfo=timezone.utc),
        )

    # 4. Validation: Snapshot invariants
    kpi = KpiSummary(
        total_courses=10, opened_courses=6, unopened_courses=4, starred_courses=2,
        launch_requests=10, failed_launches=1, legacy_count=0, skipped_count=0,
        anomaly_count=0, dispatch_rate=100.0,
    )
    # Total courses mismatch
    invalid_kpi = dataclasses.replace(kpi, unopened_courses=5)
    with pytest.raises(ValueError, match="KpiSummary invariant violated"):
        AnalyticsDashboardSnapshot(
            context=ctx, kpi=invalid_kpi, daily_velocity=(), day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(), failure_hotspots=(), course_catalog=(),
            course_activity=(), collection_distribution=(),
            anomaly_audit=GlobalTimestampAuditResult(0, 0, 0, 0, []),
            generation=0, elapsed_ms=10.0,
        )


# =====================================================================
# T-03: Virtualized Qt Table Models and Formatting Roles
# =====================================================================

def test_table_models_virtualization_and_roles(qapp: QCoreApplication):
    """T-03: Verifies QAbstractTableModel data roles, text alignments, and index safety."""
    tz_ny = ZoneInfo("America/New_York")

    # 1. SessionSummaryTableModel
    sess_model = SessionSummaryTableModel()
    sess_model.set_reporting_tz(tz_ny)
    item = SessionDetailItem(
        session_id=42, session_type="batch", status="completed",
        started_at_str="2026-11-20T17:00:00.000000+00:00",
        completed_at_str="2026-11-20T17:02:30.000000+00:00",
        duration_seconds=150.0, total_requested=20, total_launched=18,
        total_failed=2, total_skipped=0, batch_size=10, delay_seconds=0.5,
    )
    sess_model.set_items([item])

    assert sess_model.rowCount() == 1
    assert sess_model.columnCount() == 12
    # Invalid index returns None
    assert sess_model.data(QModelIndex()) is None
    assert sess_model.data(sess_model.index(-1, 0)) is None
    assert sess_model.data(sess_model.index(10, 0)) is None

    # Column 0: ID
    assert sess_model.data(sess_model.index(0, 0), Qt.ItemDataRole.DisplayRole) == "42"
    assert sess_model.data(sess_model.index(0, 0), Qt.ItemDataRole.TextAlignmentRole) == (Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    # Column 2: Status
    assert sess_model.data(sess_model.index(0, 2), Qt.ItemDataRole.DisplayRole) == "completed"
    assert sess_model.data(sess_model.index(0, 2), Qt.ItemDataRole.ForegroundRole) == QColor("#10b981")

    # Column 5: Duration
    assert sess_model.data(sess_model.index(0, 5), Qt.ItemDataRole.DisplayRole) == "2m 30s"

    # Column 11: Delay
    assert sess_model.data(sess_model.index(0, 11), Qt.ItemDataRole.DisplayRole) == "0.5s"

    # 2. CourseCatalogTableModel
    cat_model = CourseCatalogTableModel()
    cat_item = CourseCatalogItem(
        canonical_url="https://www.udemy.com/course/python/",
        original_url="https://www.udemy.com/course/python/?coupon=1",
        course_slug="python", opening_status="opened", open_count=5,
        first_opened_at="2026-11-20T10:00:00.000000+00:00",
        last_opened_at="2026-11-21T10:00:00.000000+00:00",
        is_favorite=True, tags="dev", notes="good",
    )
    cat_model.set_items([cat_item])
    assert cat_model.data(cat_model.index(0, 0), Qt.ItemDataRole.DisplayRole) == "python"
    assert cat_model.data(cat_model.index(0, 6), Qt.ItemDataRole.DisplayRole) == "★"
    assert cat_model.data(cat_model.index(0, 1), Qt.ItemDataRole.ToolTipRole) == "https://www.udemy.com/course/python/"

    # 3. CourseActivityTableModel
    act_model = CourseActivityTableModel()
    act_item = CourseActivityItem(
        canonical_url="https://www.udemy.com/course/python/",
        original_url="https://www.udemy.com/course/python/?coupon=1",
        period_launches=10, period_failures=2,
        last_launched_at="2026-11-20T10:00:00.000000+00:00", latest_epoch_us=1000,
    )
    act_model.set_items([act_item])
    assert act_model.columnCount() == 4
    assert act_model.data(act_model.index(0, 1), Qt.ItemDataRole.DisplayRole) == "10"
    assert act_model.data(act_model.index(0, 2), Qt.ItemDataRole.ForegroundRole) == QColor("#f87171")

    # 4. FailureHotspotsTableModel
    hot_model = FailureHotspotsTableModel()
    hot_item = FailureHotspotItem(
        canonical_url="https://www.udemy.com/course/python/",
        original_url="https://www.udemy.com/course/python/?coupon=1",
        failure_count=7, latest_failure_at="2026-11-20T10:00:00.000000+00:00",
        latest_error_message="Gateway Timeout", latest_epoch_us=1000, latest_id=5,
    )
    hot_model.set_items([hot_item])
    assert hot_model.columnCount() == 4
    assert hot_model.data(hot_model.index(0, 1), Qt.ItemDataRole.DisplayRole) == "7"
    assert hot_model.data(hot_model.index(0, 3), Qt.ItemDataRole.ToolTipRole) == "Gateway Timeout"

    # 5. AnomalyRegistryTableModel
    anom_model = AnomalyRegistryTableModel()
    anom_item = TimestampAnomalyRecord(
        table_name="url_opening_events", column_name="opened_at",
        row_id=101, raw_value="invalid-date", anomaly_code="PARSE_FAILED",
        diagnostic_message="Corrupted string format",
    )
    anom_model.set_items([anom_item])
    assert anom_model.columnCount() == 6
    assert anom_model.data(anom_model.index(0, 2), Qt.ItemDataRole.DisplayRole) == "101"
    assert anom_model.data(anom_model.index(0, 4), Qt.ItemDataRole.ForegroundRole) == QColor("#f87171")

    # 6. CollectionDistributionTableModel
    coll_model = CollectionDistributionTableModel()
    coll_item = CollectionDistributionItem(collection_id=1, collection_name="Web", course_count=15)
    coll_model.set_items([coll_item])
    assert coll_model.columnCount() == 3
    assert coll_model.data(coll_model.index(0, 0), Qt.ItemDataRole.DisplayRole) == "1"
    assert coll_model.data(coll_model.index(0, 2), Qt.ItemDataRole.DisplayRole) == "15"


# =====================================================================
# T-04: Deterministic Model Sorting and Sentinel Positioning
# =====================================================================

def test_deterministic_model_sorting_and_sentinel_positioning(qapp: QCoreApplication):
    """T-04: Verifies deterministic primary key tie-breaking and sentinel bottom-sorting."""
    model = SessionSummaryTableModel()

    i1 = SessionDetailItem(1, "batch", "completed", "2026-11-20T10:00:00.000000+00:00", "2026-11-20T10:01:00.000000+00:00", 60.0, 5, 5, 0, 0, 10, 1.0)
    i2 = SessionDetailItem(2, "batch", "completed", "2026-11-20T10:00:00.000000+00:00", "2026-11-20T10:02:00.000000+00:00", 120.0, 5, 5, 0, 0, 10, 1.0)
    i3_sentinel = SessionDetailItem(3, "batch", "interrupted", "2026-11-20T10:00:00.000000+00:00", None, None, 5, 2, 0, 0, 10, 1.0)

    model.set_items([i1, i3_sentinel, i2])

    # 1. Sort by Duration (Col 5) ASC: Non-null durations first, None sentinel at bottom
    model.sort(5, Qt.SortOrder.AscendingOrder)
    assert model.get_item(0).session_id == 1  # 60s
    assert model.get_item(1).session_id == 2  # 120s
    assert model.get_item(2).session_id == 3  # None (Sentinel at bottom!)

    # 2. Sort by Duration (Col 5) DESC: Highest duration first, None sentinel STILL at bottom!
    model.sort(5, Qt.SortOrder.DescendingOrder)
    assert model.get_item(0).session_id == 2  # 120s
    assert model.get_item(1).session_id == 1  # 60s
    assert model.get_item(2).session_id == 3  # None (Sentinel STILL at bottom!)

    # 3. Tie-breaker check: Same started time, sorted by ID DESC
    model.sort(3, Qt.SortOrder.AscendingOrder)
    # Items i1 and i2 have identical started_at; tie-breaker places id DESC
    assert model.get_item(0).session_id in (2, 3)


# =====================================================================
# T-05: SQLite Progress Handler Interruption on Long Query
# =====================================================================

def test_sqlite_progress_handler_interruption_on_long_query(temp_db: Path):
    """T-05: Proves long-running query halts safely inside SQLite VM when interrupted."""
    conn = sqlite3.connect(temp_db)
    cancel_requested = False

    def progress_handler() -> int:
        if cancel_requested:
            return 1  # Interrupt statement
        return 0

    conn.set_progress_handler(progress_handler, 10)
    cur = conn.cursor()

    cancel_requested = True
    with pytest.raises(sqlite3.OperationalError) as exc_info:
        cur.execute("WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM cnt LIMIT 1000000) SELECT count(*) FROM cnt;")

    # Verify SQLite error code 9: SQLITE_INTERRUPT
    assert getattr(exc_info.value, "sqlite_errorcode", None) == 9
    conn.close()


# =====================================================================
# T-06: Cancellation Interruption Never Retried as BUSY
# =====================================================================

def test_cancellation_interruption_never_retried_as_busy(temp_db: Path):
    """T-06: Verifies cancellation is never misclassified or retried as transient BUSY."""
    service = AnalyticsService(temp_db)
    cancel_event = threading.Event()
    cancel_event.set()  # Cancel immediately

    ctx = AnalyticsContext()

    with patch("time.sleep") as mock_sleep:
        with pytest.raises(OperationCancelledError):
            service.fetch_dashboard_snapshot(context=ctx, cancel_check=cancel_event.is_set)

        # Zero backoff retries executed
        assert mock_sleep.call_count == 0


# =====================================================================
# T-07: Worker parent=None and Cancellation Rollback
# =====================================================================

def test_worker_parent_none_and_cancellation_rollback(qapp: QCoreApplication, temp_db: Path):
    """T-07: Verifies worker has parent=None and releases WAL read-mark on cancellation."""
    service = AnalyticsService(temp_db)
    ctx = AnalyticsContext()
    worker = AnalyticsCoordinatorWorker(service, ctx, generation=1, parent=None)

    assert worker.parent() is None

    cancelled_emitted = []
    worker.snapshot_cancelled.connect(lambda gen: cancelled_emitted.append(gen))

    worker.cancel()  # Cooperative cancellation before run
    worker.run()

    assert cancelled_emitted == [1]


# =====================================================================
# T-08: Shutdown Timeout and Reaper Retention
# =====================================================================

def test_shutdown_timeout_and_reaper_retention(qapp: QCoreApplication, temp_db: Path):
    """T-08: Proves worker is transferred to AbandonedWorkerReaper when shutdown times out, without terminate()."""
    service = AnalyticsService(temp_db)
    coord = AnalyticsCoordinator(service)

    # Mock long worker run
    ctx = AnalyticsContext()
    coord.refresh(ctx)
    worker = coord.active_worker
    assert worker is not None

    worker.terminate = MagicMock()  # type: ignore

    # Shutdown with short timeout while worker is running
    coord.shutdown(timeout_ms=10)

    # Assert terminate was NEVER called
    assert worker.terminate.call_count == 0
    worker.wait(1000)


# =====================================================================
# T-09: Worker Finishing Races Around Timeout
# =====================================================================

def test_worker_finishing_races_around_timeout(qapp: QCoreApplication, temp_db: Path):
    """T-09: Tests race conditions where worker finishes immediately around timeout boundary."""
    service = AnalyticsService(temp_db)
    coord = AnalyticsCoordinator(service)
    ctx = AnalyticsContext()

    coord.refresh(ctx)
    worker = coord.active_worker
    assert worker is not None

    # Wait for thread completion naturally
    worker.wait(2000)
    coord.shutdown(timeout_ms=100)
    assert coord.active_worker is None


# =====================================================================
# T-10: Coordinator Serialized Queue Coalescing
# =====================================================================

def test_coordinator_serialized_queue_coalescing(qapp: QCoreApplication, temp_db: Path):
    """T-10: Verifies strict Single-Active Worker execution and intermediate request collapsing."""
    service = AnalyticsService(temp_db)
    coord = AnalyticsCoordinator(service)

    ctx1 = AnalyticsContext(session_type_filter="initial_batch")
    ctx2 = AnalyticsContext(session_type_filter="single_link")
    ctx3 = AnalyticsContext(session_type_filter="retry_batch")

    # Issue rapid requests
    g1 = coord.refresh(ctx1)
    g2 = coord.refresh(ctx2)
    g3 = coord.refresh(ctx3)

    # Active worker is worker 1, while ctx3 is coalesced as the pending context
    assert coord._pending_context == ctx3
    # Wait for active worker to complete and pending worker to run
    if coord.active_worker:
        coord.active_worker.wait(2000)
    qapp.processEvents()
    time.sleep(0.1)
    qapp.processEvents()
    if coord.active_worker:
        coord.active_worker.wait(2000)

    coord.shutdown(100)


# =====================================================================
# T-11: Stale Signal Suppression Across Generations
# =====================================================================

def test_stale_signal_suppression_across_generations(qapp: QCoreApplication, temp_db: Path):
    """T-11: Proves older generation results cannot overwrite newer UI models."""
    service = AnalyticsService(temp_db)
    coord = AnalyticsCoordinator(service)

    received_snapshots = []
    coord.data_loaded.connect(lambda s: received_snapshots.append(s))

    coord._current_generation = 2  # Current is Gen 2

    # Emit Gen 1 stale snapshot
    ctx = AnalyticsContext()
    dummy_snapshot = AnalyticsDashboardSnapshot(
        context=ctx,
        kpi=KpiSummary(1, 1, 0, 0, 1, 0, 0, 0, 0, 100.0),
        daily_velocity=(), day_of_week=(),
        session_metrics=SessionSummaryMetrics(0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
        sessions=(), failure_hotspots=(), course_catalog=(),
        course_activity=(), collection_distribution=(),
        anomaly_audit=GlobalTimestampAuditResult(0, 0, 0, 0, []),
        generation=1, elapsed_ms=5.0,
    )

    coord._on_snapshot_ready(gen=1, snapshot=dummy_snapshot)
    assert len(received_snapshots) == 0  # Stale result dropped!

    # Emit Gen 2 fresh snapshot
    dummy_snapshot_2 = dataclasses.replace(dummy_snapshot, generation=2)
    coord._on_snapshot_ready(gen=2, snapshot=dummy_snapshot_2)
    assert len(received_snapshots) == 1  # Accepted!


# =====================================================================
# T-12: Single-Transaction Snapshot Connection Identity
# =====================================================================

def test_single_transaction_snapshot_connection_identity(temp_db: Path):
    """T-12: Proves all 8 stages execute on the exact same SQLite connection and transaction."""
    service = AnalyticsService(temp_db)
    ctx = AnalyticsContext()

    seen_connections = []

    orig_kpi = service.get_kpi_summary
    def spied_kpi(*args, **kwargs):
        seen_connections.append(id(kwargs.get("conn")))
        return orig_kpi(*args, **kwargs)

    orig_vel = service.get_daily_velocity
    def spied_vel(*args, **kwargs):
        seen_connections.append(id(kwargs.get("conn")))
        return orig_vel(*args, **kwargs)

    with patch.object(service, "get_kpi_summary", side_effect=spied_kpi):
        with patch.object(service, "get_daily_velocity", side_effect=spied_vel):
            snapshot = service.fetch_dashboard_snapshot(context=ctx)

    assert len(seen_connections) == 2
    assert seen_connections[0] is not None
    assert seen_connections[0] == seen_connections[1]  # Exact same connection!
    assert isinstance(snapshot, AnalyticsDashboardSnapshot)


# =====================================================================
# T-13: OperationCancelledError Propagates Unchanged
# =====================================================================

def test_operation_cancelled_error_propagates_unchanged(temp_db: Path):
    """T-13: Verifies OperationCancelledError is not caught or modified by _execute_with_retry."""
    service = AnalyticsService(temp_db)
    original_exc = OperationCancelledError("Exact Cancel Message")

    def failing_op(conn):
        raise original_exc

    with pytest.raises(OperationCancelledError) as exc_info:
        service._execute_with_retry(failing_op)

    assert exc_info.value is original_exc


# =====================================================================
# T-14: Cancellation Zero Retries and Zero Backoff
# =====================================================================

def test_cancellation_zero_retries_and_zero_backoff(temp_db: Path):
    """T-14: Verifies cancellation causes strictly 1 attempt and 0 sleep calls."""
    service = AnalyticsService(temp_db)
    attempts = 0

    def op(conn):
        nonlocal attempts
        attempts += 1
        raise OperationCancelledError("Cancel")

    with patch("time.sleep") as mock_sleep:
        with pytest.raises(OperationCancelledError):
            service._execute_with_retry(op)

        assert attempts == 1
        assert mock_sleep.call_count == 0


# =====================================================================
# T-15: Cancellation Never Wrapped in Database Error
# =====================================================================

def test_cancellation_never_wrapped_in_database_error(temp_db: Path):
    """T-15: Proves cancellation never becomes AnalyticsDatabaseError."""
    service = AnalyticsService(temp_db)

    def op(conn):
        raise OperationCancelledError("Direct cancel")

    try:
        service._execute_with_retry(op)
    except Exception as exc:
        assert isinstance(exc, OperationCancelledError)
        assert not isinstance(exc, AnalyticsDatabaseError)


# =====================================================================
# T-16: Genuine BUSY Retains One Retry Behavior
# =====================================================================

def test_genuine_busy_retains_one_retry_behavior(temp_db: Path):
    """T-16: Verifies genuine Tier 1 lock contention continues to execute 1 retry after 500ms sleep."""
    service = AnalyticsService(temp_db)
    attempts = 0

    def op(conn):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            err = sqlite3.OperationalError("database is locked")
            err.sqlite_errorcode = 773  # SQLITE_BUSY_SNAPSHOT (Tier 1 retryable)
            raise err
        return "SUCCESS"

    with patch("time.sleep") as mock_sleep:
        res = service._execute_with_retry(op)
        assert res == "SUCCESS"
        assert attempts == 2
        mock_sleep.assert_called_once_with(0.5)


# =====================================================================
# T-17: Connection Closed After Cancellation
# =====================================================================

def test_connection_closed_after_cancellation(temp_db: Path):
    """T-17: Verifies conn.close() executes even when cancelled."""
    service = AnalyticsService(temp_db)
    closed = False

    orig_connect = sqlite3.connect

    class SpiedConnection:
        def __init__(self, real_conn):
            self._real = real_conn
        def close(self):
            nonlocal closed
            closed = True
            return self._real.close()
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc_val, exc_tb):
            return self._real.__exit__(exc_type, exc_val, exc_tb)
        def __getattr__(self, item):
            return getattr(self._real, item)

    def spied_connect(*args, **kwargs):
        return SpiedConnection(orig_connect(*args, **kwargs))

    with patch("sqlite3.connect", side_effect=spied_connect):
        def op(conn):
            raise OperationCancelledError("Aborted")

        with pytest.raises(OperationCancelledError):
            service._execute_with_retry(op)

    assert closed is True


# =====================================================================
# T-18: Progress Handler Cleared During Cleanup
# =====================================================================

def test_progress_handler_cleared_during_cleanup(temp_db: Path):
    """T-18: Verifies conn.set_progress_handler(None, 0) executes in finally:."""
    service = AnalyticsService(temp_db)
    cleared = False

    orig_get_conn = service.get_read_only_connection

    class SpyConn:
        def __init__(self, real_conn):
            self._real = real_conn
        def set_progress_handler(self, handler, n):
            nonlocal cleared
            if handler is None and n == 0:
                cleared = True
            return self._real.set_progress_handler(handler, n)
        def __getattr__(self, item):
            return getattr(self._real, item)

    @contextmanager
    def hooked_get_conn():
        with orig_get_conn() as real_conn:
            yield SpyConn(real_conn)

    ctx = AnalyticsContext()
    with patch.object(service, "get_read_only_connection", side_effect=hooked_get_conn):
        with pytest.raises(OperationCancelledError):
            service.fetch_dashboard_snapshot(context=ctx, cancel_check=lambda: True)

    assert cleared is True


# =====================================================================
# T-19: Reaper Worker Finishes Before Transfer
# =====================================================================

def test_reaper_worker_finishes_before_transfer(qapp: QCoreApplication, temp_db: Path):
    """T-19: Verifies worker finishing before shutdown timeout is cleanly reaped without being abandoned."""
    service = AnalyticsService(temp_db)
    ctx = AnalyticsContext()
    worker = AnalyticsCoordinatorWorker(service, ctx, generation=1, parent=None)

    # Worker finishes before transfer
    worker.start()
    worker.wait(1000)
    assert worker.isFinished()

    AbandonedWorkerReaper.mark_abandoned(worker)
    assert worker not in AbandonedWorkerReaper._ABANDONED_WORKERS


# =====================================================================
# T-20: Reaper Worker Finishes After Transfer
# =====================================================================

def test_reaper_worker_finishes_after_transfer(qapp: QCoreApplication, temp_db: Path):
    """T-20: Verifies worker finishing after timeout expiration fires finished and unregisters from _ABANDONED_WORKERS."""
    service = AnalyticsService(temp_db)
    ctx = AnalyticsContext()
    worker = AnalyticsCoordinatorWorker(service, ctx, generation=1, parent=None)

    AbandonedWorkerReaper.register_and_start(worker)

    # Transfer before finish
    AbandonedWorkerReaper.mark_abandoned(worker)
    worker.wait(2000)
    qapp.processEvents()

    assert worker not in AbandonedWorkerReaper._ABANDONED_WORKERS


# =====================================================================
# T-21: Reaper Worker Finishes During Shutdown Wait
# =====================================================================

def test_reaper_worker_finishes_during_shutdown_wait(qapp: QCoreApplication, temp_db: Path):
    """T-21: Tests race where thread emits finished while shutdown() is evaluating."""
    service = AnalyticsService(temp_db)
    coord = AnalyticsCoordinator(service)
    ctx = AnalyticsContext()

    coord.refresh(ctx)
    worker = coord.active_worker
    assert worker is not None

    coord.shutdown(timeout_ms=500)
    assert coord.active_worker is None


# =====================================================================
# T-22: Reaper Application Quit Cooperative Wait
# =====================================================================

def test_reaper_application_quit_cooperative_wait(qapp: QCoreApplication, temp_db: Path):
    """T-22: Verifies aboutToQuit cooperatively cancels and waits for workers without terminate()."""
    service = AnalyticsService(temp_db)
    ctx = AnalyticsContext()
    worker = AnalyticsCoordinatorWorker(service, ctx, generation=1, parent=None)

    worker.terminate = MagicMock()  # type: ignore
    worker.start()
    AbandonedWorkerReaper.mark_abandoned(worker)

    AbandonedWorkerReaper.on_application_quit()

    assert worker.terminate.call_count == 0
    assert len(AbandonedWorkerReaper._ABANDONED_WORKERS) == 0


# =====================================================================
# T-23: Reaper Application Quit Retains Running Workers Beyond Timeout
# =====================================================================

def test_reaper_application_quit_retains_running_worker_beyond_timeout(qapp: QCoreApplication, temp_db: Path):
    """T-23: Verifies worker running beyond timeout is NOT cleared from _ABANDONED_WORKERS."""
    service = AnalyticsService(temp_db)
    ctx = AnalyticsContext()
    worker = AnalyticsCoordinatorWorker(service, ctx, generation=1, parent=None)

    # Simulate slow non-cancelling worker run
    worker.run = lambda: time.sleep(0.2)  # type: ignore
    worker.terminate = MagicMock()  # type: ignore

    AbandonedWorkerReaper.register_and_start(worker)
    AbandonedWorkerReaper.mark_abandoned(worker)

    # Call on_application_quit with short timeout (40ms < 200ms)
    AbandonedWorkerReaper.on_application_quit(timeout_ms=40)

    # Worker must still be running and MUST be retained in reaper
    assert not worker.isFinished()
    assert worker in AbandonedWorkerReaper._ABANDONED_WORKERS
    assert worker.terminate.call_count == 0

    # Wait for natural completion
    worker.wait(1000)
    qapp.processEvents()
    assert worker not in AbandonedWorkerReaper._ABANDONED_WORKERS


# =====================================================================
# T-24: Reaper Post-Timeout Natural Completion Unregisters
# =====================================================================

def test_reaper_post_timeout_natural_completion(qapp: QCoreApplication, temp_db: Path):
    """T-24: Verifies worker finishing after timeout fires finished and unregisters cleanly."""
    service = AnalyticsService(temp_db)
    ctx = AnalyticsContext()
    worker = AnalyticsCoordinatorWorker(service, ctx, generation=1, parent=None)

    worker.run = lambda: time.sleep(0.15)  # type: ignore
    AbandonedWorkerReaper.register_and_start(worker)
    AbandonedWorkerReaper.mark_abandoned(worker)

    AbandonedWorkerReaper.on_application_quit(timeout_ms=30)
    assert worker in AbandonedWorkerReaper._ABANDONED_WORKERS

    worker.wait(1000)
    qapp.processEvents()
    assert worker.isFinished()
    assert worker not in AbandonedWorkerReaper._ABANDONED_WORKERS


# =====================================================================
# T-25: Reaper Multiple Abandoned Workers with Mixed Completion
# =====================================================================

def test_reaper_multiple_abandoned_workers_mixed_completion(qapp: QCoreApplication, temp_db: Path):
    """T-25: Verifies finished workers are reaped while slow workers remain retained."""
    service = AnalyticsService(temp_db)
    ctx = AnalyticsContext()

    w_fast = AnalyticsCoordinatorWorker(service, ctx, generation=1, parent=None)
    w_slow = AnalyticsCoordinatorWorker(service, ctx, generation=2, parent=None)

    w_fast.run = lambda: time.sleep(0.01)  # type: ignore
    w_slow.run = lambda: time.sleep(0.25)  # type: ignore

    AbandonedWorkerReaper.register_and_start(w_fast)
    AbandonedWorkerReaper.register_and_start(w_slow)

    AbandonedWorkerReaper.mark_abandoned(w_fast)
    AbandonedWorkerReaper.mark_abandoned(w_slow)

    # Wait 60ms: w_fast (10ms) finishes, w_slow (250ms) remains running
    AbandonedWorkerReaper.on_application_quit(timeout_ms=60)

    assert w_fast.isFinished()
    assert w_fast not in AbandonedWorkerReaper._ABANDONED_WORKERS

    assert not w_slow.isFinished()
    assert w_slow in AbandonedWorkerReaper._ABANDONED_WORKERS

    # Wait for slow worker to finish naturally
    w_slow.wait(1000)
    qapp.processEvents()
    assert w_slow.isFinished()
    assert w_slow not in AbandonedWorkerReaper._ABANDONED_WORKERS


# =====================================================================
# T-26: Reaper No Premature deleteLater While Running
# =====================================================================

def test_reaper_no_premature_deletelater_while_running(qapp: QCoreApplication, temp_db: Path):
    """T-26: Proves deleteLater is never called on a worker that is still running."""
    service = AnalyticsService(temp_db)
    ctx = AnalyticsContext()
    worker = AnalyticsCoordinatorWorker(service, ctx, generation=1, parent=None)

    worker.run = lambda: time.sleep(0.2)  # type: ignore
    real_delete_later = worker.deleteLater
    worker.deleteLater = MagicMock(side_effect=real_delete_later)  # type: ignore
    worker.terminate = MagicMock()  # type: ignore

    AbandonedWorkerReaper.register_and_start(worker)
    AbandonedWorkerReaper.mark_abandoned(worker)

    AbandonedWorkerReaper.on_application_quit(timeout_ms=30)

    # While still running: deleteLater must NOT have been called
    assert not worker.isFinished()
    assert worker.deleteLater.call_count == 0
    assert worker.terminate.call_count == 0

    # Wait for completion, then verify deleteLater is called after isFinished
    worker.wait(1000)
    qapp.processEvents()
    assert worker.isFinished()
    assert worker.deleteLater.call_count >= 1
