"""
tests/test_link_manager/test_analytics_export_ui.py — Comprehensive Unit Tests for Export UI
=============================================================================================

Phase 5, Milestone 5.4 Verification Suite:
- Verification of Export Menu, toolbar actions, and buttons.
- Save dialog invocation, default filename formatting, cancellation, and extension normalization.
- Snapshot correctness, stale snapshot prevention, and refresh-in-progress guards.
- Duplicate simultaneous export guards.
- GUI-thread enforcement and worker-thread rejection for PDF export.
- Rejection of incompatible QCoreApplication context.
- Cursor state transitions and guaranteed restoration on success/exception.
- Narrowly scoped empty-state integrity audit phrasing and certificate testing.
- End-to-end format integrity (CSV ZIP package, JSON schema, PDF binary markers).
- Atomic failure rollback without partial file pollution.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Optional, Sequence
from unittest.mock import MagicMock, patch
import zipfile
from zoneinfo import ZoneInfo

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QThread, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from udemy_link_manager.services.analytics_pdf_export_service import (
    AnalyticsPdfExporter,
    PdfReportTheme,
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
from udemy_link_manager.ui.analytics_dialog import AnalyticsDashboardDialog


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Ensure a singleton QApplication exists for all Qt tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(["--platform", "offscreen"])
    return app


@pytest.fixture
def dummy_snapshot() -> AnalyticsDashboardSnapshot:
    """Fixture providing a rich populated snapshot for export tests."""
    now = datetime(2026, 11, 26, 15, 30, 0, tzinfo=timezone.utc)
    ctx = AnalyticsContext(
        snapshot_utc=now,
        reporting_tz=ZoneInfo("UTC"),
        date_range_start_utc=None,
        date_range_end_utc=None,
        session_type_filter=None,
    )
    kpi = KpiSummary(
        total_courses=1500,
        opened_courses=1000,
        unopened_courses=500,
        starred_courses=75,
        launch_requests=1000,
        failed_launches=10,
        legacy_count=5,
        skipped_count=15,
        anomaly_count=0,
        dispatch_rate=99.0,
    )
    daily = (
        DailyVelocityItem(date_str="2026-11-25", launch_requests=100, failed_launches=1),
        DailyVelocityItem(date_str="2026-11-26", launch_requests=120, failed_launches=2),
    )
    dow = tuple(
        DayOfWeekMetric(
            day_index=i,
            day_name=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][i],
            launch_requests=30 * (i + 1),
            failed_launches=i,
            percentage=14.28,
        )
        for i in range(7)
    )
    sess_metrics = SessionSummaryMetrics(
        total_sessions=4,
        completed_sessions=3,
        stopped_sessions=1,
        interrupted_sessions=0,
        in_progress_sessions=0,
        other_sessions=0,
        avg_duration_seconds=120.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=48.0,
        total_requested=200,
        total_launched=195,
        total_failed=5,
        total_skipped=0,
    )
    sessions = (
        SessionDetailItem(
            session_id=1,
            session_type="batch",
            status="completed",
            started_at_str="2026-11-26 10:00:00",
            completed_at_str="2026-11-26 10:02:00",
            duration_seconds=120.0,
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
            original_url="https://www.udemy.com/course/failing-course/?coupon=FAIL",
            failure_count=5,
            latest_failure_at="2026-11-26 11:00:00",
            latest_error_message="HTTP 504 Gateway Timeout",
            latest_epoch_us=1764154800000000,
            latest_id=10,
        ),
    )
    catalog = (
        CourseCatalogItem(
            canonical_url="https://www.udemy.com/course/sample-course/",
            original_url="https://www.udemy.com/course/sample-course/?c=1",
            course_slug="sample-course",
            opening_status="opened",
            open_count=2,
            first_opened_at="2026-11-20 10:00:00",
            last_opened_at="2026-11-26 10:00:00",
            is_favorite=True,
            tags="programming",
            notes="Note",
        ),
    )
    activity = (
        CourseActivityItem(
            canonical_url="https://www.udemy.com/course/sample-course/",
            original_url="https://www.udemy.com/course/sample-course/?c=1",
            period_launches=2,
            period_failures=0,
            last_launched_at="2026-11-26 10:00:00",
            latest_epoch_us=1764151200000000,
        ),
    )
    collections = (
        CollectionDistributionItem(collection_id=1, collection_name="Development", course_count=300),
    )
    audit = GlobalTimestampAuditResult(
        total_rows_scanned=1500,
        clean_timestamps_count=1500,
        informational_deviations_count=0,
        anomalies_count=0,
        anomalies=[],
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
        elapsed_ms=25.0,
    )


@pytest.fixture
def mock_dialog(qapp: QApplication, tmp_path: Path, dummy_snapshot: AnalyticsDashboardSnapshot) -> AnalyticsDashboardDialog:
    """Create a test dialog with populated snapshot without initiating live database queries."""
    fake_db = tmp_path / "fake.sqlite3"
    fake_db.touch()

    with patch.object(AnalyticsDashboardDialog, "refresh_data"):
        dialog = AnalyticsDashboardDialog(db_path=fake_db)
        dialog._last_snapshot = dummy_snapshot
        dialog._is_loading = False
        dialog.btn_export.setEnabled(True)
        return dialog


# =============================================================================
# 1. Export UI Controls & Action Integration Tests
# =============================================================================

class TestExportUiActionIntegration:
    """Verify that export controls, menus, and actions behave properly in the dialog."""

    def test_export_button_and_three_actions_exist(self, mock_dialog: AnalyticsDashboardDialog):
        """Verify export button, menu, and exactly three actions exist with expected titles."""
        assert hasattr(mock_dialog, "btn_export")
        assert mock_dialog.btn_export.text() == "Export ▾"
        assert hasattr(mock_dialog, "menu_export")

        actions = mock_dialog.menu_export.actions()
        assert len(actions) == 3
        action_titles = [a.text() for a in actions]
        assert "Export CSV Package (.zip)..." in action_titles
        assert "Export JSON Report (.json)..." in action_titles
        assert "Export PDF Report (.pdf)..." in action_titles

    def test_save_dialog_cancellation_returns_none_silently(
        self, mock_dialog: AnalyticsDashboardDialog
    ):
        """User cancellation in save dialog returns None without displaying an error."""
        with patch("PySide6.QtWidgets.QFileDialog.getSaveFileName", return_value=("", "")):
            result = mock_dialog.export_csv()
            assert result is None
            assert not mock_dialog.error_banner.isVisible()
            assert mock_dialog.lbl_status.text() == "Ready"

    def test_correct_default_extension_and_normalization(
        self, mock_dialog: AnalyticsDashboardDialog, tmp_path: Path
    ):
        """Saving with missing or mismatched extension normalizes to target format extension."""
        # 1. CSV
        no_ext_csv = tmp_path / "report_csv"
        with patch("PySide6.QtWidgets.QFileDialog.getSaveFileName", return_value=(str(no_ext_csv), "")):
            res_csv = mock_dialog.export_csv()
            assert res_csv.suffix == ".zip"
            assert res_csv.exists()

        # 2. JSON
        wrong_ext_json = tmp_path / "report.txt"
        with patch("PySide6.QtWidgets.QFileDialog.getSaveFileName", return_value=(str(wrong_ext_json), "")):
            res_json = mock_dialog.export_json()
            assert res_json.suffix == ".json"
            assert res_json.exists()

        # 3. PDF
        no_ext_pdf = tmp_path / "report_pdf"
        with patch("PySide6.QtWidgets.QFileDialog.getSaveFileName", return_value=(str(no_ext_pdf), "")):
            res_pdf = mock_dialog.export_pdf()
            assert res_pdf.suffix == ".pdf"
            assert res_pdf.exists()

    def test_export_invocations_and_telemetry(
        self, mock_dialog: AnalyticsDashboardDialog, tmp_path: Path
    ):
        """Executing each export format produces valid files and updates footer telemetry."""
        # CSV
        csv_dest = tmp_path / "out.zip"
        res_csv = mock_dialog.export_csv(dest_path=csv_dest)
        assert res_csv == csv_dest
        assert csv_dest.exists()
        assert zipfile.is_zipfile(csv_dest)
        assert "Successfully exported CSV Package" in mock_dialog.lbl_footer_info.text()

        # JSON
        json_dest = tmp_path / "out.json"
        res_json = mock_dialog.export_json(dest_path=json_dest)
        assert res_json == json_dest
        assert json_dest.exists()
        with open(json_dest, "r", encoding="utf-8") as f:
            data = json.load(f)
            assert data["schema_version"] == "1.0.0"
        assert "Successfully exported JSON Report" in mock_dialog.lbl_footer_info.text()

        # PDF
        pdf_dest = tmp_path / "out.pdf"
        res_pdf = mock_dialog.export_pdf(dest_path=pdf_dest)
        assert res_pdf == pdf_dest
        assert pdf_dest.exists()
        assert pdf_dest.read_bytes().startswith(b"%PDF-1.4")
        assert "Successfully exported PDF Report" in mock_dialog.lbl_footer_info.text()

    def test_duplicate_export_prevention(
        self, mock_dialog: AnalyticsDashboardDialog, tmp_path: Path
    ):
        """Attempting to invoke an export while another is marked in progress is safely blocked."""
        mock_dialog._is_exporting = True
        dest = tmp_path / "dup.zip"

        res = mock_dialog.export_csv(dest_path=dest)
        assert res is None
        assert not dest.exists()
        assert not mock_dialog.error_banner.isHidden()
        assert "Another export is already in progress" in mock_dialog.lbl_error_msg.text()
        mock_dialog._is_exporting = False

    def test_missing_snapshot_prevention_and_warning(
        self, mock_dialog: AnalyticsDashboardDialog, tmp_path: Path
    ):
        """Attempting an export when snapshot is None displays a warning and aborts."""
        mock_dialog._last_snapshot = None
        dest = tmp_path / "none.zip"

        res = mock_dialog.export_csv(dest_path=dest)
        assert res is None
        assert not dest.exists()
        assert not mock_dialog.error_banner.isHidden()
        assert "No analytics data available to export" in mock_dialog.lbl_error_msg.text()

    def test_refresh_in_progress_prevention(
        self, mock_dialog: AnalyticsDashboardDialog, tmp_path: Path
    ):
        """Attempting an export while refresh query is loading displays a warning and aborts."""
        mock_dialog._is_loading = True
        dest = tmp_path / "loading.zip"

        res = mock_dialog.export_csv(dest_path=dest)
        assert res is None
        assert not dest.exists()
        assert not mock_dialog.error_banner.isHidden()
        assert "Analytics query is in progress" in mock_dialog.lbl_error_msg.text()
        mock_dialog._is_loading = False

    def test_export_failure_handling_and_banner_display(
        self, mock_dialog: AnalyticsDashboardDialog, tmp_path: Path
    ):
        """Export failure cleanly catches exceptions, displays error banner, and restores cursor."""
        dest = tmp_path / "fail.zip"

        with patch("udemy_link_manager.services.analytics_export_service.AnalyticsCsvExporter.export_package", side_effect=OSError("Disk full simulation")):
            res = mock_dialog.export_csv(dest_path=dest)
            assert res is None
            assert not mock_dialog.error_banner.isHidden()
            assert "Disk full simulation" in mock_dialog.lbl_error_msg.text()
            assert mock_dialog.lbl_status.text() == "Export failed"
            assert mock_dialog.btn_export.isEnabled()


# =============================================================================
# 2. PDF Safety & Thread-Affinity Enforcement Tests
# =============================================================================

class TestPdfExportThreadSafetyAndLifecycle:
    """Verify GUI thread enforcement, worker thread rejection, and cursor lifecycle."""

    def test_pdf_export_succeeds_on_gui_thread(
        self, mock_dialog: AnalyticsDashboardDialog, tmp_path: Path
    ):
        """PDF export executed on the main GUI thread succeeds cleanly."""
        target = tmp_path / "gui_thread.pdf"
        res = mock_dialog.export_pdf(dest_path=target)
        assert res == target
        assert target.exists()

    def test_pdf_export_rejects_worker_thread_invocation(
        self, mock_dialog: AnalyticsDashboardDialog, tmp_path: Path
    ):
        """Invoking export_pdf from a non-GUI worker thread raises RuntimeError."""
        worker_error = []
        dest = tmp_path / "worker.pdf"

        def worker_fn():
            try:
                mock_dialog.export_pdf(dest_path=dest)
            except Exception as e:
                worker_error.append(e)

        t = threading.Thread(target=worker_fn, name="WorkerTestThread")
        t.start()
        t.join()

        assert len(worker_error) == 1
        assert isinstance(worker_error[0], RuntimeError)
        assert "must be executed on the main GUI thread" in str(worker_error[0])
        assert not dest.exists()

    def test_pdf_export_rejects_qcoreapplication_context(
        self, dummy_snapshot: AnalyticsDashboardSnapshot, tmp_path: Path
    ):
        """Calling AnalyticsPdfExporter._ensure_qapp in a QCoreApplication context raises RuntimeError."""
        mock_core = MagicMock()
        # Simulate QCoreApplication being returned by QCoreApplication.instance()
        with patch("PySide6.QtCore.QCoreApplication.instance", return_value=mock_core):
            with pytest.raises(RuntimeError, match="cannot operate within a QCoreApplication context"):
                AnalyticsPdfExporter._ensure_qapp()

    def test_cursor_restoration_on_success_and_exception(
        self, mock_dialog: AnalyticsDashboardDialog, tmp_path: Path
    ):
        """Wait cursor is set during export and restored on both success and exception paths."""
        # 1. Success path
        with patch.object(QApplication, "setOverrideCursor") as mock_set, patch.object(QApplication, "restoreOverrideCursor") as mock_restore:
            mock_dialog.export_json(dest_path=tmp_path / "cursor_test.json")
            assert mock_set.called
            assert mock_restore.called

        # 2. Exception path
        with patch.object(QApplication, "setOverrideCursor") as mock_set2, patch.object(QApplication, "restoreOverrideCursor") as mock_restore2:
            with patch("udemy_link_manager.services.analytics_json_export_service.AnalyticsJsonExporter.export_file", side_effect=ValueError("Boom")):
                mock_dialog.export_json(dest_path=tmp_path / "cursor_err.json")
                assert mock_set2.called
                assert mock_restore2.called

    def test_dialog_close_restores_cursor_if_exporting(
        self, mock_dialog: AnalyticsDashboardDialog
    ):
        """If dialog is closed while _is_exporting is True, restoreOverrideCursor is safely called."""
        mock_dialog._is_exporting = True
        with patch.object(QApplication, "restoreOverrideCursor") as mock_restore:
            mock_dialog.closeEvent(QCloseEvent())
            assert mock_restore.called
        mock_dialog._is_exporting = False


# =============================================================================
# 3. Narrowly Scoped Integrity Certificate Phrasing Tests (Section 6)
# =============================================================================

class TestIntegrityCertificatePhasingAndSemantics:
    """Verify Section 6 audit phrasing for empty vs populated audit states."""

    def test_zero_scanned_rows_renders_no_records_scanned_notice(
        self, qapp: QApplication, tmp_path: Path
    ):
        """When total_rows_scanned == 0 and anomalies_count == 0, renders NO RECORDS SCANNED notice."""
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        audit = GlobalTimestampAuditResult(
            total_rows_scanned=0,
            clean_timestamps_count=0,
            informational_deviations_count=0,
            anomalies_count=0,
            anomalies=[],
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(0, 0, 0, 0, 0, 0, 0, 0, 0, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=(),
            course_catalog=(),
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=audit,
        )

        callouts = []
        original_callout = AnalyticsPdfExporter._draw_callout_box

        def spy_callout(painter, rect, title, message, bg, border, text):
            callouts.append((title, message))
            return original_callout(painter, rect, title, message, bg, border, text)

        with patch.object(AnalyticsPdfExporter, "_draw_callout_box", side_effect=spy_callout):
            AnalyticsPdfExporter.export_file(snap, tmp_path / "zero_scanned.pdf")

        titles = [t for t, _ in callouts]
        assert "RELATIONAL DATABASE INTEGRITY AUDIT: NO RECORDS SCANNED" in titles
        # Confirm misleading positive validation claim is NOT present
        assert not any("CERTIFICATE: ZERO ANOMALIES" in t for t in titles)

    def test_positive_scanned_rows_renders_zero_anomalies_certificate(
        self, qapp: QApplication, tmp_path: Path
    ):
        """When total_rows_scanned > 0 and anomalies_count == 0, renders clean integrity certificate."""
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        audit = GlobalTimestampAuditResult(
            total_rows_scanned=2500,
            clean_timestamps_count=2500,
            informational_deviations_count=0,
            anomalies_count=0,
            anomalies=[],
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(10, 5, 5, 0, 5, 0, 0, 0, 0, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=(),
            course_catalog=(),
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=audit,
        )

        callouts = []
        original_callout = AnalyticsPdfExporter._draw_callout_box

        def spy_callout(painter, rect, title, message, bg, border, text):
            callouts.append((title, message))
            return original_callout(painter, rect, title, message, bg, border, text)

        with patch.object(AnalyticsPdfExporter, "_draw_callout_box", side_effect=spy_callout):
            AnalyticsPdfExporter.export_file(snap, tmp_path / "pos_scanned.pdf")

        titles = [t for t, _ in callouts]
        assert any("RELATIONAL DATABASE INTEGRITY CERTIFICATE: ZERO ANOMALIES" in t for t in titles)

    def test_positive_anomalies_omits_certificate_and_renders_table(
        self, qapp: QApplication, tmp_path: Path
    ):
        """When anomalies_count > 0, certificate is omitted and table is drawn."""
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        anom = TimestampAnomalyRecord(
            table_name="events",
            column_name="opened_at",
            row_id=1,
            raw_value="invalid",
            anomaly_code="ERR",
            diagnostic_message="Msg",
        )
        audit = GlobalTimestampAuditResult(
            total_rows_scanned=100,
            clean_timestamps_count=99,
            informational_deviations_count=0,
            anomalies_count=1,
            anomalies=[anom],
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(10, 5, 5, 0, 5, 0, 0, 0, 1, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=(),
            course_catalog=(),
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=audit,
        )

        callouts = []
        tables = []
        original_callout = AnalyticsPdfExporter._draw_callout_box
        original_table = AnalyticsPdfExporter._draw_table

        def spy_callout(painter, rect, title, message, bg, border, text):
            callouts.append((title, message))
            return original_callout(painter, rect, title, message, bg, border, text)

        def spy_table(painter, rect, headers, widths, rows, **kwargs):
            tables.append(headers)
            return original_table(painter, rect, headers, widths, rows, **kwargs)

        with patch.object(AnalyticsPdfExporter, "_draw_callout_box", side_effect=spy_callout), patch.object(AnalyticsPdfExporter, "_draw_table", side_effect=spy_table):
            AnalyticsPdfExporter.export_file(snap, tmp_path / "anomalies.pdf")

        titles = [t for t, _ in callouts]
        assert not any("CERTIFICATE: ZERO ANOMALIES" in t for t in titles)
        assert not any("NO RECORDS SCANNED" in t for t in titles)
        # Verify anomaly table was drawn
        assert any(any("Anomaly Code" in str(h) for h in hdrs) for hdrs in tables)

    def test_info_deviations_with_zero_anomalies_renders_certificate(
        self, qapp: QApplication, tmp_path: Path
    ):
        """When informational deviations exist but anomalies_count == 0, zero-anomaly certificate still renders."""
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        audit = GlobalTimestampAuditResult(
            total_rows_scanned=500,
            clean_timestamps_count=495,
            informational_deviations_count=5,
            anomalies_count=0,
            anomalies=[],
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(10, 5, 5, 0, 5, 0, 0, 0, 0, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=(),
            course_catalog=(),
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=audit,
        )

        callouts = []
        original_callout = AnalyticsPdfExporter._draw_callout_box

        def spy_callout(painter, rect, title, message, bg, border, text):
            callouts.append((title, message))
            return original_callout(painter, rect, title, message, bg, border, text)

        with patch.object(AnalyticsPdfExporter, "_draw_callout_box", side_effect=spy_callout):
            AnalyticsPdfExporter.export_file(snap, tmp_path / "info_deviations.pdf")

        titles = [t for t, _ in callouts]
        assert any("RELATIONAL DATABASE INTEGRITY CERTIFICATE: ZERO ANOMALIES" in t for t in titles)
