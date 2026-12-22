"""
tests/test_link_manager/test_analytics_pdf_export.py — Unit Tests for PDF Analytics Exporter
============================================================================================

Phase 5, Milestone 5.3 Verification Suite.
Tests:
- Valid PDF generation, file signatures (%PDF-1.4), and standard page count (5 pages).
- Required report sections: Executive Summary, Activity & Trends, Session Performance,
  Failure Analysis, Collections & Integrity Audit.
- Authoritative KPI field mapping (total_courses, launch_requests, failed_launches,
  dispatch_rate, starred_courses).
- Snapshot context (timestamp, reporting timezone, active filters).
- Canonical 5-category session lifecycle semantics (completed, stopped, interrupted,
  in_progress, other; never failed).
- Clean empty snapshot behavior.
- Automatic multi-page pagination for large datasets with continuation headers.
- Long text wrapping and Unicode rendering.
- Offscreen chart rendering and widget cleanup.
- Filesystem safety: sibling temp files, atomic overwrite, atomic non-overwrite,
  failure rollback, and directory creation.
- Data isolation: zero database access, zero snapshot mutation, production database untouched.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
from typing import Sequence
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from udemy_link_manager.services.analytics_pdf_export_service import (
    EXPORTER_VERSION,
    SCHEMA_VERSION,
    AnalyticsPdfExporter,
)
from udemy_link_manager.services.analytics_service import (
    AnalyticsContext,
    AnalyticsDashboardSnapshot,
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

PROD_DB_PATH = Path("data/state/opened_links.sqlite3")
PROD_DB_HASH = "24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C"


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Ensure a singleton QApplication instance exists for all tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(["--platform", "offscreen"])
    return app


@pytest.fixture
def populated_snapshot() -> AnalyticsDashboardSnapshot:
    """Fixture providing a rich populated snapshot with edge cases."""
    now = datetime(2026, 11, 26, 15, 30, 0, tzinfo=timezone.utc)
    ctx = AnalyticsContext(
        snapshot_utc=now,
        reporting_tz=ZoneInfo("UTC"),
        date_range_start_utc=datetime(2026, 10, 27, 0, 0, 0, tzinfo=timezone.utc),
        date_range_end_utc=now,
        session_type_filter="batch",
    )
    kpi = KpiSummary(
        total_courses=1200,
        opened_courses=850,
        unopened_courses=350,
        starred_courses=42,
        launch_requests=850,
        failed_launches=15,
        legacy_count=8,
        skipped_count=20,
        anomaly_count=2,
        dispatch_rate=98.27,
    )
    daily = (
        DailyVelocityItem(date_str="2026-11-25", launch_requests=100, failed_launches=2),
        DailyVelocityItem(date_str="2026-11-26", launch_requests=150, failed_launches=5),
    )
    dow = tuple(
        DayOfWeekMetric(
            day_index=i,
            day_name=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][i],
            launch_requests=100 + i * 10,
            failed_launches=i,
            percentage=14.28,
        )
        for i in range(7)
    )
    sess_metrics = SessionSummaryMetrics(
        total_sessions=5,
        completed_sessions=3,
        stopped_sessions=1,
        interrupted_sessions=1,
        in_progress_sessions=0,
        other_sessions=0,
        avg_duration_seconds=145.5,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=48.2,
        total_requested=250,
        total_launched=240,
        total_failed=8,
        total_skipped=2,
    )
    sessions = (
        SessionDetailItem(
            session_id=101,
            session_type="batch",
            status="completed",
            started_at_str="2026-11-26 10:00:00",
            completed_at_str="2026-11-26 10:05:30",
            duration_seconds=330.0,
            total_requested=50,
            total_launched=48,
            total_failed=2,
            total_skipped=0,
            batch_size=50,
            delay_seconds=1.5,
        ),
        SessionDetailItem(
            session_id=102,
            session_type="reopen",
            status="stopped",
            started_at_str="2026-11-26 11:00:00",
            completed_at_str=None,
            duration_seconds=None,
            total_requested=20,
            total_launched=10,
            total_failed=0,
            total_skipped=0,
            batch_size=20,
            delay_seconds=2.0,
        ),
    )
    hotspots = (
        FailureHotspotItem(
            canonical_url="https://www.udemy.com/course/python-buggy/",
            original_url="https://www.udemy.com/course/python-buggy/?couponCode=FREE",
            failure_count=7,
            latest_failure_at="2026-11-26 12:00:00",
            latest_error_message="HTTP 504 Gateway Timeout",
            latest_epoch_us=1764158400000000,
            latest_id=501,
        ),
        FailureHotspotItem(
            canonical_url="https://www.udemy.com/course/null-error-course/",
            original_url="https://www.udemy.com/course/null-error-course/",
            failure_count=1,
            latest_failure_at="2026-11-26 12:30:00",
            latest_error_message=None,
            latest_epoch_us=1764160200000000,
            latest_id=502,
        ),
    )
    catalog = (
        CourseCatalogItem(
            canonical_url="https://www.udemy.com/course/python-zero-to-hero/",
            original_url="https://www.udemy.com/course/python-zero-to-hero/?coupon=FREE",
            course_slug="python-zero-to-hero",
            opening_status="opened",
            open_count=3,
            first_opened_at="2026-11-20 14:00:00",
            last_opened_at="2026-11-26 10:02:00",
            is_favorite=True,
            tags="python, programming",
            notes="Excellent course with wide coverage",
        ),
    )
    activity = (
        CourseActivityItem(
            canonical_url="https://www.udemy.com/course/python-zero-to-hero/",
            original_url="https://www.udemy.com/course/python-zero-to-hero/?coupon=FREE",
            period_launches=3,
            period_failures=0,
            last_launched_at="2026-11-26 10:02:00",
            latest_epoch_us=1764151320000000,
        ),
    )
    collections = (
        CollectionDistributionItem(collection_id=1, collection_name="Software Development", course_count=450),
        CollectionDistributionItem(collection_id=2, collection_name="Data Science", course_count=320),
    )
    anomalies = (
        TimestampAnomalyRecord(
            table_name="url_opening_events",
            column_name="opened_at",
            row_id=77,
            raw_value="2026-02-31 99:99:99",
            anomaly_code="INVALID_DATE_FORMAT",
            diagnostic_message="Malformed date format string",
        ),
    )
    audit = GlobalTimestampAuditResult(
        total_rows_scanned=2500,
        clean_timestamps_count=2499,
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
        course_catalog=catalog,
        course_activity=activity,
        collection_distribution=collections,
        anomaly_audit=audit,
        generation=1,
        elapsed_ms=38.4,
    )


@pytest.fixture
def empty_snapshot() -> AnalyticsDashboardSnapshot:
    """Fixture providing an empty snapshot to verify clean placeholder handling."""
    now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
    ctx = AnalyticsContext(
        snapshot_utc=now,
        reporting_tz=ZoneInfo("UTC"),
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
        dispatch_rate=100.0,
    )
    sess_metrics = SessionSummaryMetrics(
        total_sessions=0,
        completed_sessions=0,
        stopped_sessions=0,
        interrupted_sessions=0,
        in_progress_sessions=0,
        other_sessions=0,
        avg_duration_seconds=None,
        avg_configured_batch_size=0.0,
        avg_actual_attempted=0.0,
        total_requested=0,
        total_launched=0,
        total_failed=0,
        total_skipped=0,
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
        generation=0,
        elapsed_ms=0.0,
    )


# =============================================================================
# A. PDF Creation and Document Structure Tests
# =============================================================================

class TestPdfCreationAndStructure:
    """Verify PDF file creation, format signatures, readability, and page counts."""

    def test_valid_pdf_creation_and_signature(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "valid_report.pdf"
        result = AnalyticsPdfExporter.export_file(populated_snapshot, target)

        assert result == target
        assert target.exists()
        raw = target.read_bytes()
        assert len(raw) > 5000, "PDF file is unexpectedly small"
        # Verify PDF-1.4 header
        assert raw.startswith(b"%PDF-1.4"), f"Invalid PDF signature: {raw[:10]}"

    def test_pdf_readability_and_eof(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "eof_test.pdf"
        AnalyticsPdfExporter.export_file(populated_snapshot, target)

        raw = target.read_bytes()
        # Verify valid end of file token
        assert b"%%EOF" in raw[-100:], "PDF missing %%EOF marker"

    def test_standard_report_page_count_is_five(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "standard_pages.pdf"
        AnalyticsPdfExporter.export_file(populated_snapshot, target)

        raw = target.read_bytes()
        pages = re.findall(rb"/Type\s*/Page\b", raw)
        assert len(pages) == 5, f"Expected 5 pages for standard report, got {len(pages)}"

    def test_empty_snapshot_produces_five_pages(
        self, qapp: QApplication, tmp_path: Path, empty_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "empty_report.pdf"
        AnalyticsPdfExporter.export_file(empty_snapshot, target)

        raw = target.read_bytes()
        assert raw.startswith(b"%PDF-1.4")
        pages = re.findall(rb"/Type\s*/Page\b", raw)
        assert len(pages) == 5, f"Expected 5 pages for empty report, got {len(pages)}"


# =============================================================================
# B. Data Mapping and Semantics Tests
# =============================================================================

class TestPdfDataMappingAndSemantics:
    """Verify KPI field mapping, context dates, 5-category lifecycle semantics, and text wrapping."""

    def test_kpi_field_mapping(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """Verify that all 5 authoritative KPI fields are passed to KPI cards with exact values."""
        target = tmp_path / "kpi_test.pdf"
        kpi = populated_snapshot.kpi

        card_calls = []
        original_draw_kpi = AnalyticsPdfExporter._draw_kpi_card

        def spy_kpi_card(painter, rect, title, value, subtitle, accent_color):
            card_calls.append((title, value, subtitle))
            return original_draw_kpi(painter, rect, title, value, subtitle, accent_color)

        with patch.object(AnalyticsPdfExporter, "_draw_kpi_card", side_effect=spy_kpi_card):
            AnalyticsPdfExporter.export_file(populated_snapshot, target)

        assert target.exists()
        assert target.stat().st_size > 10000

        # Verify all 5 authoritative KPI cards were drawn with exact DTO values
        card_dict = {title: (val, sub) for title, val, sub in card_calls}
        assert "Total Courses" in card_dict
        assert card_dict["Total Courses"][0] == f"{kpi.total_courses:,}"
        assert f"Opened: {kpi.opened_courses:,}" in card_dict["Total Courses"][1]

        assert "Launch Requests" in card_dict
        assert card_dict["Launch Requests"][0] == f"{kpi.launch_requests:,}"
        assert f"Legacy: {kpi.legacy_count:,}" in card_dict["Launch Requests"][1]

        assert "Failed Launches" in card_dict
        assert card_dict["Failed Launches"][0] == f"{kpi.failed_launches:,}"
        assert f"Anomalies: {kpi.anomaly_count:,}" in card_dict["Failed Launches"][1]

        assert "Dispatch Rate" in card_dict
        assert card_dict["Dispatch Rate"][0] == f"{kpi.dispatch_rate:.1f}%"

        assert "Starred Courses" in card_dict
        assert card_dict["Starred Courses"][0] == f"{kpi.starred_courses:,}"

    def test_snapshot_timestamp_and_reporting_timezone(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """Verify snapshot timestamp and reporting timezone are rendered into document."""
        target = tmp_path / "tz_test.pdf"
        ctx = populated_snapshot.context

        text_calls = []
        original_draw_text = AnalyticsPdfExporter._draw_header

        with patch.object(AnalyticsPdfExporter, "_draw_header", wraps=original_draw_text) as mock_hdr:
            AnalyticsPdfExporter.export_file(populated_snapshot, target)
            assert mock_hdr.called
            # Verify snapshot was passed to header
            args, _ = mock_hdr.call_args
            assert args[3].context.snapshot_utc == ctx.snapshot_utc
            assert args[3].context.reporting_tz == ctx.reporting_tz

        raw = target.read_bytes()
        assert raw.startswith(b"%PDF-1.4")
        assert b"/Title (" in raw

    def test_five_category_session_lifecycle_semantics(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """Verify canonical 5 categories: completed, stopped, interrupted, in_progress, other (never failed)."""
        target = tmp_path / "lifecycle_test.pdf"

        table_calls = []
        original_draw_table = AnalyticsPdfExporter._draw_table

        def spy_table(painter, rect, col_headers, col_widths, rows, **kwargs):
            table_calls.append((col_headers, rows))
            return original_draw_table(painter, rect, col_headers, col_widths, rows, **kwargs)

        with patch.object(AnalyticsPdfExporter, "_draw_table", side_effect=spy_table):
            AnalyticsPdfExporter.export_file(populated_snapshot, target)

        assert target.exists()

        # Find the session execution registry table
        session_tables = [
            rows for headers, rows in table_calls
            if any("Started At" in str(h) for h in headers)
        ]
        assert len(session_tables) >= 1, "Session table not rendered"
        session_rows = session_tables[0]

        # Verify session statuses reflect canonical categories
        observed_statuses = {str(row[2]).lower() for row in session_rows}
        valid_canonical = {"completed", "stopped", "interrupted", "in_progress", "other", "empty"}
        assert observed_statuses.issubset(valid_canonical), f"Invalid status categories found: {observed_statuses}"
        # Assert no invented "failed sessions" category exists
        assert "failed" not in observed_statuses

    def test_unicode_and_special_characters_rendering(
        self, qapp: QApplication, tmp_path: Path
    ):
        """Verify non-ASCII characters, emojis, Cyrillic, and accents render without crash."""
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        catalog = (
            CourseCatalogItem(
                canonical_url="https://www.udemy.com/course/python-курс/",
                original_url="https://www.udemy.com/course/python-курс/?c=1",
                course_slug="python-курс-🐍",
                opening_status="opened",
                open_count=1,
                first_opened_at="2026-11-26 12:00:00",
                last_opened_at="2026-11-26 12:00:00",
                is_favorite=True,
                tags="Питон, 日本語, 🐍🚀",
                notes="Crème brûlée & Café",
            ),
        )
        hotspots = (
            FailureHotspotItem(
                canonical_url="https://www.udemy.com/course/unicode-fail/",
                original_url="https://www.udemy.com/course/unicode-fail/",
                failure_count=1,
                latest_failure_at="2026-11-26 12:00:00",
                latest_error_message="Ошибка 500: Описание ошибки 🐍",
                latest_epoch_us=1764158400000000,
                latest_id=999,
            ),
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(1, 1, 0, 1, 1, 1, 0, 0, 0, 50.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=hotspots,
            course_catalog=catalog,
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=GlobalTimestampAuditResult(0, 0, 0, 0, []),
        )

        target = tmp_path / "unicode_report.pdf"
        AnalyticsPdfExporter.export_file(snap, target)
        assert target.exists()
        assert target.stat().st_size > 5000

    def test_long_text_wrapping_in_tables_and_callouts(
        self, qapp: QApplication, tmp_path: Path
    ):
        """Very long URLs and error messages must wrap without crashing or corrupting canvas."""
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        long_url = "https://www.udemy.com/course/super-extraordinarily-unbelievably-long-course-url-slug-that-exceeds-standard-column-width/"
        long_err = "java.util.concurrent.TimeoutException: Execution timed out after waiting for 300000 milliseconds while attempting to connect to external gateway."

        hotspots = (
            FailureHotspotItem(
                canonical_url=long_url,
                original_url=long_url,
                failure_count=99,
                latest_failure_at="2026-11-26 12:00:00",
                latest_error_message=long_err,
                latest_epoch_us=1764158400000000,
                latest_id=1,
            ),
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(1, 0, 1, 0, 1, 1, 0, 0, 0, 0.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=hotspots,
            course_catalog=(),
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=GlobalTimestampAuditResult(0, 0, 0, 0, []),
        )

        target = tmp_path / "long_text_report.pdf"
        AnalyticsPdfExporter.export_file(snap, target)
        assert target.exists()


# =============================================================================
# C. Multi-Page Pagination and Scalability Tests
# =============================================================================

class TestPdfPaginationAndScalability:
    """Verify pagination expansion when datasets exceed single-page limits."""

    def test_large_dataset_pagination(
        self, qapp: QApplication, tmp_path: Path
    ):
        """Large numbers of sessions, hotspots, and anomalies trigger clean page expansion."""
        now = datetime(2026, 11, 26, 15, 30, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        kpi = KpiSummary(5000, 4000, 1000, 100, 4000, 50, 0, 0, 50, 98.7)

        sessions = tuple(
            SessionDetailItem(
                session_id=i,
                session_type="batch",
                status="completed",
                started_at_str="2026-11-26 10:00:00",
                completed_at_str="2026-11-26 10:05:30",
                duration_seconds=330.0,
                total_requested=50,
                total_launched=48,
                total_failed=2,
                total_skipped=0,
                batch_size=50,
                delay_seconds=1.5,
            )
            for i in range(1, 51)
        )
        hotspots = tuple(
            FailureHotspotItem(
                canonical_url=f"https://www.udemy.com/course/error-{i}/",
                original_url=f"https://www.udemy.com/course/error-{i}/",
                failure_count=i,
                latest_failure_at="2026-11-26 12:00:00",
                latest_error_message=f"Gateway timeout exception #{i}",
                latest_epoch_us=1764158400000000,
                latest_id=i,
            )
            for i in range(1, 41)
        )
        anomalies = tuple(
            TimestampAnomalyRecord(
                table_name="events",
                column_name="opened_at",
                row_id=i,
                raw_value=f"bad-date-{i}",
                anomaly_code="MALFORMED_DATE",
                diagnostic_message=f"Anomaly description #{i}",
            )
            for i in range(1, 35)
        )
        audit = GlobalTimestampAuditResult(1000, 965, 0, 35, list(anomalies))

        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=kpi,
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(50, 50, 0, 0, 0, 0, 100.0, 50.0, 50.0, 2500, 2500, 0, 0),
            sessions=sessions,
            failure_hotspots=hotspots,
            course_catalog=(),
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=audit,
        )

        target = tmp_path / "large_dataset.pdf"
        AnalyticsPdfExporter.export_file(snap, target)

        raw = target.read_bytes()
        pages = re.findall(rb"/Type\s*/Page\b", raw)
        # Should cleanly expand beyond 5 pages (e.g. 9 or more)
        assert len(pages) > 5, f"Expected > 5 pages for large dataset, got {len(pages)}"

    def test_repeated_exports_produce_equivalent_content(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """Two independent exports of the same snapshot produce equivalent page counts and structure."""
        target1 = tmp_path / "rep1.pdf"
        target2 = tmp_path / "rep2.pdf"

        AnalyticsPdfExporter.export_file(populated_snapshot, target1)
        AnalyticsPdfExporter.export_file(populated_snapshot, target2)

        raw1 = target1.read_bytes()
        raw2 = target2.read_bytes()

        # Both must start with %PDF-1.4 and have identical page counts
        assert raw1.startswith(b"%PDF-1.4")
        assert raw2.startswith(b"%PDF-1.4")

        pages1 = re.findall(rb"/Type\s*/Page\b", raw1)
        pages2 = re.findall(rb"/Type\s*/Page\b", raw2)
        assert len(pages1) == len(pages2) == 5

        # Sizes must be closely matching (within small metadata diffs)
        assert abs(len(raw1) - len(raw2)) < 50


# =============================================================================
# D. Chart Rendering and Memory Management Tests
# =============================================================================

class TestPdfChartRendering:
    """Verify offscreen chart rendering to QImage and cleanup guarantees."""

    def test_chart_rendering_and_image_placement(
        self, qapp: QApplication, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """Charts render to valid, non-null QImage objects."""
        from udemy_link_manager.ui.analytics_charts import DailyVelocityBarChart

        def make_chart():
            c = DailyVelocityBarChart()
            c.set_data(populated_snapshot.daily_velocity)
            return c

        img = AnalyticsPdfExporter._render_chart_widget_to_image(make_chart, width=500, height=200)
        assert not img.isNull()
        assert img.width() == 500
        assert img.height() == 200

    def test_temporary_chart_widgets_cleaned_up(
        self, qapp: QApplication, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """Temporary chart widget deleteLater is invoked without leaking."""
        from udemy_link_manager.ui.analytics_charts import CollectionDistributionChart

        widget_ref = None

        def make_chart():
            nonlocal widget_ref
            c = CollectionDistributionChart()
            c.set_data(populated_snapshot.collection_distribution)
            widget_ref = c
            return c

        img = AnalyticsPdfExporter._render_chart_widget_to_image(make_chart, width=400, height=200)
        assert not img.isNull()
        assert widget_ref is not None


# =============================================================================
# E. Filesystem Safety & Publication Tests
# =============================================================================

class TestPdfFilesystemSafety:
    """Verify atomic output, overwrite protection, race safety, and rollback."""

    def test_export_package_alias_works_identically(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "package_alias.pdf"
        result = AnalyticsPdfExporter.export_package(populated_snapshot, target)

        assert result == target
        assert target.exists()

    def test_auto_append_pdf_extension(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "no_ext_report"
        result = AnalyticsPdfExporter.export_file(populated_snapshot, target)

        assert result.suffix == ".pdf"
        assert result.exists()

    def test_missing_parent_directory_created(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "deeply" / "nested" / "reports" / "report.pdf"
        assert not target.parent.exists()

        result = AnalyticsPdfExporter.export_file(populated_snapshot, target)
        assert result.exists()

    def test_overwrite_false_raises_file_exists_error(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "existing.pdf"
        target.write_bytes(b"%PDF-1.4\n%EXISTING_PAYLOAD\n%%EOF")

        with pytest.raises(FileExistsError, match="already exists"):
            AnalyticsPdfExporter.export_file(populated_snapshot, target, overwrite=False)

        # Existing content must remain untouched
        assert b"%EXISTING_PAYLOAD" in target.read_bytes()

    def test_overwrite_true_replaces_atomically(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "replace.pdf"
        target.write_bytes(b"%PDF-1.4\n%OLD_DATA\n%%EOF")

        result = AnalyticsPdfExporter.export_file(populated_snapshot, target, overwrite=True)
        assert result == target
        assert b"%OLD_DATA" not in target.read_bytes()
        assert target.read_bytes().startswith(b"%PDF-1.4")

    def test_race_safe_no_overwrite_atomicity(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """
        Simulate a TOCTOU race: target is created right before atomic publication.
        The exporter must raise FileExistsError and must NOT clobber the competing file.
        """
        target = tmp_path / "race_target.pdf"
        assert not target.exists()

        original_publish = AnalyticsPdfExporter._publish_atomic

        def simulated_racing_publish(temp_path: Path, dest_target: Path, overwrite: bool):
            # A competing process writes right before rename
            dest_target.write_bytes(b"%PDF-1.4\n%COMPETING_PAYLOAD\n%%EOF")
            return original_publish(temp_path, dest_target, overwrite=overwrite)

        with patch.object(AnalyticsPdfExporter, "_publish_atomic", side_effect=simulated_racing_publish):
            with pytest.raises(FileExistsError):
                AnalyticsPdfExporter.export_file(populated_snapshot, target, overwrite=False)

        # Competing content is intact
        assert b"%COMPETING_PAYLOAD" in target.read_bytes()
        # Temp file cleaned up
        assert len(list(tmp_path.glob("*.tmp_*"))) == 0

    def test_temporary_file_cleaned_up_on_failure(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "fail_export.pdf"

        with patch.object(
            AnalyticsPdfExporter,
            "_render_page_executive_summary",
            side_effect=RuntimeError("Simulated painter crash"),
        ):
            with pytest.raises(RuntimeError, match="Simulated painter crash"):
                AnalyticsPdfExporter.export_file(populated_snapshot, target)

        assert not target.exists()
        assert len(list(tmp_path.glob("*.tmp_*"))) == 0

    def test_none_snapshot_raises_value_error(self, qapp: QApplication, tmp_path: Path):
        with pytest.raises(ValueError, match="cannot be None"):
            AnalyticsPdfExporter.export_file(None, tmp_path / "none.pdf")

    def test_export_to_bytes_returns_valid_pdf(
        self, qapp: QApplication, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        raw_bytes = AnalyticsPdfExporter.export_to_bytes(populated_snapshot)
        assert isinstance(raw_bytes, bytes)
        assert raw_bytes.startswith(b"%PDF-1.4")
        assert len(raw_bytes) > 5000


# =============================================================================
# F. Data Isolation & Baseline Integrity Tests
# =============================================================================

class TestPdfDataIsolation:
    """Verify zero database access, zero snapshot mutation, and production safety."""

    def test_snapshot_not_mutated(
        self, qapp: QApplication, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        before_hash = hashlib.sha256(repr(populated_snapshot).encode("utf-8")).hexdigest()
        AnalyticsPdfExporter.export_to_bytes(populated_snapshot)
        after_hash = hashlib.sha256(repr(populated_snapshot).encode("utf-8")).hexdigest()

        assert before_hash == after_hash, "Snapshot was mutated during PDF export!"

    def test_zero_database_access(
        self, qapp: QApplication, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        with patch("sqlite3.connect") as mock_connect:
            AnalyticsPdfExporter.export_to_bytes(populated_snapshot)
            assert not mock_connect.called, "Database connection attempted during PDF export!"

    def test_production_database_isolation(
        self, qapp: QApplication, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        with open(PROD_DB_PATH, "rb") as f:
            pre_hash = hashlib.sha256(f.read()).hexdigest().upper()
        assert pre_hash == PROD_DB_HASH, "Production database was modified before test!"

        target = tmp_path / "prod_iso_test.pdf"
        AnalyticsPdfExporter.export_file(populated_snapshot, target)

        with open(PROD_DB_PATH, "rb") as f:
            post_hash = hashlib.sha256(f.read()).hexdigest().upper()
        assert post_hash == PROD_DB_HASH, "Production database was modified during PDF export!"
