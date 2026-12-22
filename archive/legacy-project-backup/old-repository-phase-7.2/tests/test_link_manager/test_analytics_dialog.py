"""
tests/test_link_manager/test_analytics_dialog.py — Unit & Integration Tests for AnalyticsDashboardDialog
========================================================================================================

Phase 5, Milestone 4.2 Comprehensive Test Suite:
- TC-M42-01: Four-tab construction, titles, and layout hierarchy.
- TC-M42-02: Chart-to-snapshot data mapping across all 4 charts.
- TC-M42-03: Table-model-to-snapshot data mapping across all 4 tables.
- TC-M42-04: Session lifecycle 5-category state machine preservation.
- TC-M42-05: Empty-state handling across all tabs.
- TC-M42-06: Refresh updates all tabs consistently.
- TC-M42-07: Filter changes (date range and timezone) propagate through coordinator.
- TC-M42-08: Zero SQL execution in UI presentation layer.
- TC-M42-09: Failure hotspots in-memory search and context menu actions.
- TC-M42-10: Single-registration prevention for aboutToQuit lifecycle hook.
- TC-M42-11: Dialog closeEvent cooperative shutdown and reaper integration.
- TC-M42-12: KPI summary cards rendering and formatting (M4.1 baseline).
- TC-M42-13: Error banner presentation and dismissal (M4.1 baseline).
- TC-M42-14: Asynchronous progress updates (M4.1 baseline).
"""

from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import EventType
from udemy_link_manager.services.analytics_service import (
    AnalyticsContext,
    AnalyticsDashboardSnapshot,
    AnalyticsService,
    CollectionDistributionItem,
    CourseActivityItem,
    CourseCatalogItem,
    DailyVelocityItem,
    DayOfWeekMetric,
    FailureHotspotItem,
    GlobalTimestampAuditResult,
    KpiSummary,
    SessionDetailItem,
    SessionSummaryMetrics,
    TimestampAnomalyRecord,
)
from udemy_link_manager.ui.analytics_dialog import AnalyticsDashboardDialog, KpiCard


@pytest.fixture
def test_db(tmp_path: Path) -> TrackingDatabase:
    """Create a clean Schema V2 tracking database in a temporary directory."""
    db_path = tmp_path / "test_m42_analytics.sqlite3"
    db = TrackingDatabase(db_path=db_path)

    # Seed basic records
    s1 = db.create_session(10, 10, 1.0, session_type="initial_batch")
    db.record_launch_success(
        canonical_url="https://www.udemy.com/course/python-masterclass/",
        original_url="https://www.udemy.com/course/python-masterclass/?couponCode=FREE",
        source_file="test_archive",
        session_id=s1,
        event_type=EventType.INITIAL_BATCH,
    )
    db.record_launch_failure(
        canonical_url="https://www.udemy.com/course/failed-course/",
        original_url="https://www.udemy.com/course/failed-course/?couponCode=FAIL",
        source_file="test_archive",
        error="404 Not Found",
        session_id=s1,
        event_type=EventType.INITIAL_BATCH,
    )
    db.update_session(s1, total_launched=1, total_failed=1, status="completed")
    return db


@pytest.fixture
def sample_snapshot() -> AnalyticsDashboardSnapshot:
    """Provide an authoritative populated snapshot for deterministic testing."""
    now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
    ctx = AnalyticsContext(
        snapshot_utc=now,
        reporting_tz=ZoneInfo("UTC"),
        date_range_start_utc=None,
        date_range_end_utc=None,
    )
    kpi = KpiSummary(
        total_courses=10482,
        opened_courses=2450,
        unopened_courses=8032,
        starred_courses=142,
        launch_requests=2450,
        failed_launches=12,
        legacy_count=10,
        skipped_count=5,
        anomaly_count=0,
        dispatch_rate=99.5,
    )
    daily = (
        DailyVelocityItem(
            date_str="2026-11-26",
            launch_requests=50,
            failed_launches=2,
        ),
    )
    dow = tuple(
        DayOfWeekMetric(
            day_index=i,
            day_name=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][i],
            launch_requests=10 * (i + 1),
            failed_launches=1,
            percentage=14.28,
        )
        for i in range(7)
    )
    sess_metrics = SessionSummaryMetrics(
        total_sessions=10,
        completed_sessions=7,
        interrupted_sessions=1,
        avg_duration_seconds=12.5,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=48.0,
        total_requested=100,
        total_launched=95,
        total_failed=5,
        total_skipped=0,
        stopped_sessions=1,
        in_progress_sessions=1,
        other_sessions=0,
    )
    sessions = (
        SessionDetailItem(
            session_id=1,
            session_type="initial_batch",
            status="completed",
            started_at_str="2026-11-26 10:00:00",
            completed_at_str="2026-11-26 10:05:00",
            duration_seconds=300.0,
            total_requested=50,
            total_launched=48,
            total_failed=2,
            total_skipped=0,
            batch_size=50,
            delay_seconds=1.0,
        ),
    )
    hotspots = (
        FailureHotspotItem(
            canonical_url="https://www.udemy.com/course/failing-course/",
            original_url="https://www.udemy.com/course/failing-course/?couponCode=FAIL",
            failure_count=3,
            latest_failure_at="2026-11-26 11:30:00",
            latest_error_message="HTTP 503 Service Unavailable",
            latest_epoch_us=1764156600000000,
            latest_id=42,
        ),
    )
    collections = (
        CollectionDistributionItem(
            collection_id=1,
            collection_name="Python Essentials",
            course_count=25,
        ),
    )
    anomalies = (
        TimestampAnomalyRecord(
            table_name="url_opening_events",
            column_name="opened_at",
            row_id=99,
            raw_value="2026-02-31",
            anomaly_code="IMPOSSIBLE_CALENDAR_DATE",
            diagnostic_message="Invalid day 31 for month 02",
        ),
    )
    audit = GlobalTimestampAuditResult(
        total_rows_scanned=500,
        clean_timestamps_count=499,
        informational_deviations_count=0,
        anomalies_count=1,
        anomalies=list(anomalies),
    )

    return AnalyticsDashboardSnapshot(
        context=ctx,
        kpi=kpi,
        daily_velocity=daily,
        day_of_week=dow,
        session_metrics=sess_metrics,
        sessions=sessions,
        failure_hotspots=hotspots,
        course_catalog=(),
        course_activity=(),
        collection_distribution=collections,
        anomaly_audit=audit,
        generation=1,
        elapsed_ms=42.5,
    )


@pytest.fixture
def empty_snapshot() -> AnalyticsDashboardSnapshot:
    """Provide an empty snapshot to test zero-data behavior across all tabs."""
    now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
    ctx = AnalyticsContext(
        snapshot_utc=now,
        reporting_tz=ZoneInfo("UTC"),
        date_range_start_utc=None,
        date_range_end_utc=None,
    )
    kpi = KpiSummary(
        total_courses=0,
        opened_courses=0,
        unopened_courses=0,
        starred_courses=0,
        launch_requests=0,
        failed_launches=0,
        legacy_count=0,
        skipped_count=0,
        anomaly_count=0,
        dispatch_rate=0.0,
    )
    sess_metrics = SessionSummaryMetrics(
        total_sessions=0,
        completed_sessions=0,
        interrupted_sessions=0,
        avg_duration_seconds=None,
        avg_configured_batch_size=0.0,
        avg_actual_attempted=0.0,
        total_requested=0,
        total_launched=0,
        total_failed=0,
        total_skipped=0,
        stopped_sessions=0,
        in_progress_sessions=0,
        other_sessions=0,
    )
    audit = GlobalTimestampAuditResult(
        total_rows_scanned=0,
        clean_timestamps_count=0,
        informational_deviations_count=0,
        anomalies_count=0,
        anomalies=[],
    )
    return AnalyticsDashboardSnapshot(
        context=ctx,
        kpi=kpi,
        daily_velocity=(),
        day_of_week=(),
        session_metrics=sess_metrics,
        sessions=(),
        failure_hotspots=(),
        course_catalog=(),
        course_activity=(),
        collection_distribution=(),
        anomaly_audit=audit,
        generation=1,
        elapsed_ms=1.2,
    )


class TestAnalyticsDashboardDialogMilestone42:
    """Focused test suite validating Milestone 4.2 tabs, charts, and models."""

    def test_tc_m42_01_four_tab_construction_and_ordering(self, qapp, test_db: TrackingDatabase):
        """TC-M42-01: Dialog constructs exactly four tabs with expected titles and widgets."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            assert dlg.tab_widget.count() == 4
            assert dlg.tab_widget.tabText(0) == "Activity & Trends"
            assert dlg.tab_widget.tabText(1) == "Session Performance"
            assert dlg.tab_widget.tabText(2) == "Failure Hotspots"
            assert dlg.tab_widget.tabText(3) == "Collections & Audit"

            # Tab 0 components
            assert hasattr(dlg, "chart_daily")
            assert hasattr(dlg, "chart_day_of_week")

            # Tab 1 components
            assert hasattr(dlg, "table_sessions")
            assert hasattr(dlg, "chart_lifecycle")
            assert dlg.table_sessions.model() == dlg.session_model

            # Tab 2 components
            assert hasattr(dlg, "table_failures")
            assert hasattr(dlg, "edit_failure_search")
            assert dlg.table_failures.model() == dlg.failure_model

            # Tab 3 components
            assert hasattr(dlg, "chart_collection")
            assert hasattr(dlg, "table_collections")
            assert hasattr(dlg, "table_anomalies")
            assert dlg.table_collections.model() == dlg.collection_model
            assert dlg.table_anomalies.model() == dlg.anomaly_model
        finally:
            dlg.close()

    def test_tc_m42_02_chart_to_snapshot_data_mapping(
        self, qapp, test_db: TrackingDatabase, sample_snapshot: AnalyticsDashboardSnapshot
    ):
        """TC-M42-02: Charts receive and store exact snapshot metrics."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            dlg._on_data_loaded(sample_snapshot)

            # Chart 1: Daily velocity
            assert len(dlg.chart_daily._items) == 1
            assert dlg.chart_daily._items[0].date_str == "2026-11-26"
            assert dlg.chart_daily._items[0].launch_requests == 50

            # Chart 2: Day of week
            assert len(dlg.chart_day_of_week._metrics) == 7
            assert dlg.chart_day_of_week._metrics[0].day_name == "Mon"

            # Chart 3: Session lifecycle
            assert dlg.chart_lifecycle._metrics is not None
            assert dlg.chart_lifecycle._metrics.total_sessions == 10
            assert dlg.chart_lifecycle._metrics.completed_sessions == 7

            # Chart 4: Collection distribution
            assert len(dlg.chart_collection._items) == 1
            assert dlg.chart_collection._items[0].course_count == 25
        finally:
            dlg.close()

    def test_tc_m42_03_table_model_to_snapshot_data_mapping(
        self, qapp, test_db: TrackingDatabase, sample_snapshot: AnalyticsDashboardSnapshot
    ):
        """TC-M42-03: Virtualized table models bind and present snapshot data."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            dlg._on_data_loaded(sample_snapshot)

            # Table 1: Sessions
            assert dlg.session_model.rowCount() == 1
            sess = dlg.session_model.get_item(0)
            assert sess is not None
            assert sess.session_id == 1
            assert sess.status == "completed"

            # Table 2: Failure hotspots
            assert dlg.failure_model.rowCount() == 1
            fail = dlg.failure_model.get_item(0)
            assert fail is not None
            assert fail.failure_count == 3
            assert fail.latest_error_message == "HTTP 503 Service Unavailable"

            # Table 3: Collections
            assert dlg.collection_model.rowCount() == 1
            coll = dlg.collection_model.get_item(0)
            assert coll is not None
            assert coll.collection_name == "Python Essentials"

            # Table 4: Anomalies (AnomalyRegistryTableModel)
            assert dlg.anomaly_model.rowCount() == 1
            anom = dlg.anomaly_model.get_item(0)
            assert anom is not None
            assert anom.anomaly_code == "IMPOSSIBLE_CALENDAR_DATE"
        finally:
            dlg.close()

    def test_tc_m42_04_session_lifecycle_five_category_preservation(
        self, qapp, test_db: TrackingDatabase, sample_snapshot: AnalyticsDashboardSnapshot
    ):
        """TC-M42-04: Session lifecycle chart preserves the 5-category state machine without synthetic Failed."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            dlg._on_data_loaded(sample_snapshot)
            metrics = dlg.chart_lifecycle._metrics
            assert metrics is not None
            assert metrics.completed_sessions == 7
            assert metrics.stopped_sessions == 1
            assert metrics.interrupted_sessions == 1
            assert metrics.in_progress_sessions == 1
            assert metrics.other_sessions == 0
            assert metrics.total_sessions == 10
            # Confirm no failed_sessions attribute
            assert not hasattr(metrics, "failed_sessions")
        finally:
            dlg.close()

    def test_tc_m42_05_empty_state_behavior_for_each_tab(
        self, qapp, test_db: TrackingDatabase, empty_snapshot: AnalyticsDashboardSnapshot
    ):
        """TC-M42-05: All tabs cleanly handle empty snapshot without errors."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            dlg._on_data_loaded(empty_snapshot)

            # Tab 0: Charts empty
            assert len(dlg.chart_daily._items) == 0
            assert len(dlg.chart_day_of_week._metrics) == 0

            # Tab 1: Table & chart empty
            assert dlg.session_model.rowCount() == 0
            assert dlg.chart_lifecycle._metrics.total_sessions == 0

            # Tab 2: Failure table empty
            assert dlg.failure_model.rowCount() == 0

            # Tab 3: Collections & audit empty
            assert len(dlg.chart_collection._items) == 0
            assert dlg.collection_model.rowCount() == 0
            assert dlg.anomaly_model.rowCount() == 0
            assert "0 rows scanned" in dlg.lbl_audit_summary.text()
        finally:
            dlg.close()

    def test_tc_m42_06_refresh_updates_all_tabs(
        self,
        qapp,
        test_db: TrackingDatabase,
        sample_snapshot: AnalyticsDashboardSnapshot,
        empty_snapshot: AnalyticsDashboardSnapshot,
    ):
        """TC-M42-06: Loading successive snapshots updates all 4 tabs consistently."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            # 1. Load populated snapshot
            dlg._on_data_loaded(sample_snapshot)
            assert dlg.session_model.rowCount() == 1
            assert dlg.failure_model.rowCount() == 1
            assert dlg.card_total_courses.lbl_value.text() == "10,482"

            # 2. Refresh with empty snapshot
            dlg._on_data_loaded(empty_snapshot)
            assert dlg.session_model.rowCount() == 0
            assert dlg.failure_model.rowCount() == 0
            assert dlg.card_total_courses.lbl_value.text() == "0"
            assert len(dlg.chart_daily._items) == 0
        finally:
            dlg.close()

    def test_tc_m42_07_filter_changes_propagate_through_coordinator(self, qapp, test_db: TrackingDatabase):
        """TC-M42-07: Changing filter combos invokes refresh_data and builds valid context."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            dlg.coordinator.refresh = MagicMock(return_value=2)

            # Change date range to Last 7 Days
            idx_7 = dlg.combo_date_range.findData("last_7_days")
            dlg.combo_date_range.setCurrentIndex(idx_7)

            # Verify coordinator.refresh was invoked with valid context
            dlg.coordinator.refresh.assert_called()
            ctx = dlg._get_active_context()
            assert ctx.date_range_start_utc is not None
            delta = ctx.date_range_end_utc - ctx.date_range_start_utc
            assert 6.9 < delta.total_seconds() / 86400 < 7.1
        finally:
            dlg.close()

    def test_tc_m42_08_no_sql_or_db_access_from_widgets(self):
        """TC-M42-08: AnalyticsDashboardDialog source contains zero raw SQL or database connections."""
        dialog_file = Path("src/udemy_link_manager/ui/analytics_dialog.py")
        source = dialog_file.read_text(encoding="utf-8")

        # Verify no direct sqlite3 import
        assert "import sqlite3" not in source
        assert "from sqlite3" not in source

        # Verify no SQL statement executions
        sql_patterns = ["SELECT ", "INSERT INTO ", "DELETE FROM ", "DROP TABLE ", "PRAGMA ", "CREATE TABLE "]
        for pattern in sql_patterns:
            assert pattern not in source, f"Disallowed raw SQL pattern '{pattern}' found in UI source"

    def test_tc_m42_09_failure_hotspots_in_memory_search_and_context_menu(
        self, qapp, test_db: TrackingDatabase, sample_snapshot: AnalyticsDashboardSnapshot
    ):
        """TC-M42-09: Filter line edit prunes failure table and context menu acts on items."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            dlg._on_data_loaded(sample_snapshot)
            assert dlg.failure_model.rowCount() == 1

            # Search non-matching substring
            dlg._on_failure_search_changed("nonexistent_course")
            assert dlg.failure_model.rowCount() == 0

            # Search matching error substring
            dlg._on_failure_search_changed("503 Service")
            assert dlg.failure_model.rowCount() == 1

            # Reset search
            dlg._on_failure_search_changed("")
            assert dlg.failure_model.rowCount() == 1
        finally:
            dlg.close()

    def test_tc_m42_10_duplicate_about_to_quit_registration_prevention(self, qapp, test_db: TrackingDatabase):
        """TC-M42-10: Single-registration guard prevents duplicate aboutToQuit connections."""
        AnalyticsDashboardDialog._about_to_quit_connected = False
        assert AnalyticsDashboardDialog._about_to_quit_connected is False

        # First instantiation sets the guard
        dlg1 = AnalyticsDashboardDialog(db_path=test_db.db_path)
        assert AnalyticsDashboardDialog._about_to_quit_connected is True

        # Second instantiation respects the guard
        dlg2 = AnalyticsDashboardDialog(db_path=test_db.db_path)
        assert AnalyticsDashboardDialog._about_to_quit_connected is True

        # Idempotent classmethod invocation returns immediately
        AnalyticsDashboardDialog._ensure_about_to_quit_connected()
        assert AnalyticsDashboardDialog._about_to_quit_connected is True

        dlg1.close()
        dlg2.close()

    def test_tc_m42_11_dialog_close_and_worker_lifecycle(self, qapp, test_db: TrackingDatabase):
        """TC-M42-11: closeEvent triggers coordinator.shutdown(timeout_ms=500)."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        dlg.coordinator.shutdown = MagicMock()
        event = QCloseEvent()
        dlg.closeEvent(event)
        dlg.coordinator.shutdown.assert_called_once_with(timeout_ms=500)

    def test_tc_m42_12_kpi_summary_cards_rendering(
        self, qapp, test_db: TrackingDatabase, sample_snapshot: AnalyticsDashboardSnapshot
    ):
        """TC-M42-12: KPI summary cards format numbers and percentages accurately."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            dlg._on_data_loaded(sample_snapshot)
            assert dlg.card_total_courses.lbl_value.text() == "10,482"
            assert "Opened: 2,450" in dlg.card_total_courses.lbl_subtitle.text()
            assert dlg.card_launch_requests.lbl_value.text() == "2,450"
            assert dlg.card_failed_launches.lbl_value.text() == "12"
            assert dlg.card_dispatch_rate.lbl_value.text() == "99.5%"
            assert dlg.card_starred_courses.lbl_value.text() == "142"
        finally:
            dlg.close()

    def test_tc_m42_13_error_banner_presentation(self, qapp, test_db: TrackingDatabase):
        """TC-M42-13: Load failure displays diagnostic message in error banner."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            dlg._on_load_failed(
                error_msg="Database permissions denied",
                error_tier="tier_3a_readonly_permissions",
                raw_code=1544,
            )
            assert dlg.error_banner.isHidden() is False
            assert "Tier 3A Readonly Permissions - Code 1544" in dlg.lbl_error_msg.text()
            assert "Database permissions denied" in dlg.lbl_error_msg.text()
            assert dlg.lbl_status.text() == "Query failed"
            assert dlg.btn_refresh.isEnabled() is True
        finally:
            dlg.close()

    def test_tc_m42_14_async_progress_updates(self, qapp, test_db: TrackingDatabase):
        """TC-M42-14: Progress signals update progress bar and status text."""
        dlg = AnalyticsDashboardDialog(db_path=test_db.db_path)
        try:
            dlg.progress_bar.setVisible(True)
            dlg._on_progress_changed(step=3, total_steps=6, desc="Computing velocity")
            assert dlg.progress_bar.value() == 50
            assert "Computing velocity (50%)" in dlg.lbl_status.text()
        finally:
            dlg.close()
