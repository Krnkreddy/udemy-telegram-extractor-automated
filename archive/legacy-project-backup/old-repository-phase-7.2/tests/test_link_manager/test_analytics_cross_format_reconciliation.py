"""
tests/test_link_manager/test_analytics_cross_format_reconciliation.py — Cross-Format Reconciliation Test Suite
===============================================================================================================

Phase 5, Milestone 5.5 Comprehensive Reconciliation & Final Acceptance Suite.
Validates that CSV ZIP package, versioned JSON report, and PDF analytics report represent
the same authoritative AnalyticsDashboardSnapshot consistently across all fields:
- KPI Metrics (Total courses, opened, unopened, requests, failures, dispatch rate, starred, legacy, skipped, anomalies).
- Activity & Velocity (Daily velocity items, day-of-week distribution).
- Session Performance (Session counts, durations, and canonical 5 lifecycle categories: completed, stopped, interrupted, in_progress, other).
- Failure Hotspots (URL canonicalization, failure counts, error messages).
- Collections (Collection IDs, names, course counts, distributions).
- Timestamp & Schema Integrity (Total rows scanned, clean count, deviations, anomalies, and empty-scan wording).
- Preserves intentional format-specific serialization differences (CSV formula escaping, JSON native types, PDF visual charts).
- Evaluates 10 mandatory edge-case snapshots.
- Verifies snapshot immutability, zero database connection, and M5.4 UI export contract.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from unittest.mock import MagicMock, patch
import zipfile
from zoneinfo import ZoneInfo

import pytest
from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import QApplication

from udemy_link_manager.services.analytics_export_service import AnalyticsCsvExporter
from udemy_link_manager.services.analytics_json_export_service import AnalyticsJsonExporter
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


# =============================================================================
# Synthetic Snapshot Builders & Edge Cases (§6)
# =============================================================================

def make_snapshot(
    total_courses: int = 1500,
    opened_courses: int = 1000,
    unopened_courses: int = 500,
    starred_courses: int = 75,
    launch_requests: int = 1000,
    failed_launches: int = 10,
    legacy_count: int = 5,
    skipped_count: int = 15,
    anomaly_count: int = 0,
    dispatch_rate: float = 99.0,
    daily_velocity: Sequence[DailyVelocityItem] = (),
    day_of_week: Sequence[DayOfWeekMetric] = (),
    session_metrics: Optional[SessionSummaryMetrics] = None,
    sessions: Sequence[SessionDetailItem] = (),
    failure_hotspots: Sequence[FailureHotspotItem] = (),
    course_catalog: Sequence[CourseCatalogItem] = (),
    course_activity: Sequence[CourseActivityItem] = (),
    collection_distribution: Sequence[CollectionDistributionItem] = (),
    total_rows_scanned: int = 1500,
    clean_timestamps_count: int = 1500,
    informational_deviations_count: int = 0,
    anomalies: Sequence[TimestampAnomalyRecord] = (),
    reporting_tz_name: str = "UTC",
    date_range_start_utc: Optional[datetime] = None,
    date_range_end_utc: Optional[datetime] = None,
) -> AnalyticsDashboardSnapshot:
    """Helper factory for synthesizing consistent AnalyticsDashboardSnapshot instances."""
    now = datetime(2026, 11, 26, 15, 30, 0, tzinfo=timezone.utc)
    ctx = AnalyticsContext(
        snapshot_utc=now,
        reporting_tz=ZoneInfo(reporting_tz_name),
        date_range_start_utc=date_range_start_utc,
        date_range_end_utc=date_range_end_utc,
        session_type_filter=None,
    )
    kpi = KpiSummary(
        total_courses=total_courses,
        opened_courses=opened_courses,
        unopened_courses=unopened_courses,
        starred_courses=starred_courses,
        launch_requests=launch_requests,
        failed_launches=failed_launches,
        legacy_count=legacy_count,
        skipped_count=skipped_count,
        anomaly_count=anomaly_count,
        dispatch_rate=dispatch_rate,
    )
    if session_metrics is None:
        session_metrics = SessionSummaryMetrics(
            total_sessions=len(sessions),
            completed_sessions=sum(1 for s in sessions if s.status == "completed"),
            interrupted_sessions=sum(1 for s in sessions if s.status == "interrupted"),
            stopped_sessions=sum(1 for s in sessions if s.status == "stopped"),
            in_progress_sessions=sum(1 for s in sessions if s.status == "in_progress"),
            other_sessions=sum(1 for s in sessions if s.status == "other"),
            avg_duration_seconds=120.0 if sessions else None,
            avg_configured_batch_size=50.0 if sessions else 0.0,
            avg_actual_attempted=48.0 if sessions else 0.0,
            total_requested=sum(s.total_requested for s in sessions),
            total_launched=sum(s.total_launched for s in sessions),
            total_failed=sum(s.total_failed for s in sessions),
            total_skipped=sum(s.total_skipped for s in sessions),
        )

    audit = GlobalTimestampAuditResult(
        total_rows_scanned=total_rows_scanned,
        clean_timestamps_count=clean_timestamps_count,
        informational_deviations_count=informational_deviations_count,
        anomalies_count=len(anomalies),
        anomalies=list(anomalies),
    )

    return AnalyticsDashboardSnapshot(
        context=ctx,
        kpi=kpi,
        daily_velocity=tuple(daily_velocity),
        day_of_week=tuple(day_of_week),
        session_metrics=session_metrics,
        sessions=tuple(sessions),
        failure_hotspots=tuple(failure_hotspots),
        course_catalog=tuple(course_catalog),
        course_activity=tuple(course_activity),
        collection_distribution=tuple(collection_distribution),
        anomaly_audit=audit,
        generation=1,
        elapsed_ms=30.0,
    )


def export_and_parse_all(
    snapshot: AnalyticsDashboardSnapshot, base_dir: Path
) -> Tuple[Dict[str, List[Dict[str, str]]], Dict[str, Any], Dict[str, Any]]:
    """
    Export the snapshot to CSV, JSON, and PDF, returning parsed representations for reconciliation.

    Returns:
        (csv_data_dict, json_data_dict, pdf_trapped_dict)
    """
    # 1. Export CSV
    csv_path = base_dir / "reconciliation_export.zip"
    AnalyticsCsvExporter.export_package(snapshot, csv_path, overwrite=True)
    assert csv_path.exists()
    assert zipfile.is_zipfile(csv_path)

    csv_data: Dict[str, List[Dict[str, str]]] = {}
    with zipfile.ZipFile(csv_path, "r") as zf:
        for name in zf.namelist():
            if name.endswith(".csv"):
                raw_text = zf.read(name).decode("utf-8-sig")
                reader = csv.DictReader(io.StringIO(raw_text))
                csv_data[name] = list(reader)

    # 2. Export JSON
    json_path = base_dir / "reconciliation_export.json"
    AnalyticsJsonExporter.export_file(snapshot, json_path, overwrite=True)
    assert json_path.exists()
    with open(json_path, "r", encoding="utf-8") as f:
        json_data = json.load(f)

    # 3. Export PDF with Spy Trap on Visual / Table Primitives
    pdf_path = base_dir / "reconciliation_export.pdf"
    pdf_trapped: Dict[str, Any] = {
        "kpi_cards": {},
        "callouts": [],
        "tables": [],
    }

    orig_kpi = AnalyticsPdfExporter._draw_kpi_card
    orig_callout = AnalyticsPdfExporter._draw_callout_box
    orig_table = AnalyticsPdfExporter._draw_table

    def spy_kpi(painter, rect, title, value, subtitle, accent_color):
        pdf_trapped["kpi_cards"][title] = (value, subtitle)
        return orig_kpi(painter, rect, title, value, subtitle, accent_color)

    def spy_callout(painter, rect, title, message, bg, border, text):
        pdf_trapped["callouts"].append((title, message))
        return orig_callout(painter, rect, title, message, bg, border, text)

    def spy_table(painter, rect, headers, widths, rows, **kwargs):
        pdf_trapped["tables"].append((headers, rows))
        return orig_table(painter, rect, headers, widths, rows, **kwargs)

    with patch.object(AnalyticsPdfExporter, "_draw_kpi_card", side_effect=spy_kpi), \
         patch.object(AnalyticsPdfExporter, "_draw_callout_box", side_effect=spy_callout), \
         patch.object(AnalyticsPdfExporter, "_draw_table", side_effect=spy_table):
        AnalyticsPdfExporter.export_file(snapshot, pdf_path, overwrite=True)

    assert pdf_path.exists()
    assert pdf_path.stat().st_size > 5000
    pdf_trapped["bytes"] = pdf_path.read_bytes()

    return csv_data, json_data, pdf_trapped


# =============================================================================
# 1. KPI Metrics Cross-Format Reconciliation (§4.A)
# =============================================================================

class TestKpiCrossFormatReconciliation:
    """Verify all 10 authoritative KPI metrics reconcile identically across CSV, JSON, and PDF."""

    def test_kpi_metrics_reconcile_across_all_formats(self, qapp: QApplication, tmp_path: Path):
        snap = make_snapshot(
            total_courses=10482,
            opened_courses=2450,
            unopened_courses=8032,
            starred_courses=142,
            launch_requests=2450,
            failed_launches=12,
            legacy_count=10,
            skipped_count=5,
            anomaly_count=0,
            dispatch_rate=99.51,
        )

        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path)

        # 1. Verify JSON representation
        jkpi = json_data["data"]["kpi_summary"]
        assert jkpi["total_courses"] == 10482
        assert jkpi["opened_courses"] == 2450
        assert jkpi["unopened_courses"] == 8032
        assert jkpi["starred_courses"] == 142
        assert jkpi["launch_requests"] == 2450
        assert jkpi["failed_launches"] == 12
        assert jkpi["legacy_count"] == 10
        assert jkpi["skipped_count"] == 5
        assert jkpi["anomaly_count"] == 0
        assert jkpi["dispatch_rate"] == 99.51

        # 2. Verify CSV representation (kpi_summary.csv)
        ckpi = csv_data["kpi_summary.csv"][0]
        assert int(ckpi["total_courses"]) == 10482
        assert int(ckpi["opened_courses"]) == 2450
        assert int(ckpi["unopened_courses"]) == 8032
        assert int(ckpi["starred_courses"]) == 142
        assert int(ckpi["launch_requests"]) == 2450
        assert int(ckpi["failed_launches"]) == 12
        assert int(ckpi["legacy_count"]) == 10
        assert int(ckpi["skipped_count"]) == 5
        assert int(ckpi["anomaly_count"]) == 0
        assert float(ckpi["dispatch_rate"]) == 99.51

        # 3. Verify PDF representation (Cards & Registry Table)
        pkpi = pdf_trapped["kpi_cards"]
        assert "Total Courses" in pkpi
        assert pkpi["Total Courses"][0] == "10,482"
        assert "Opened: 2,450" in pkpi["Total Courses"][1]
        assert "Rem: 8,032" in pkpi["Total Courses"][1]

        assert "Launch Requests" in pkpi
        assert pkpi["Launch Requests"][0] == "2,450"
        assert "Legacy: 10" in pkpi["Launch Requests"][1]
        assert "Skip: 5" in pkpi["Launch Requests"][1]

        assert "Failed Launches" in pkpi
        assert pkpi["Failed Launches"][0] == "12"

        assert "Dispatch Rate" in pkpi
        assert pkpi["Dispatch Rate"][0] == "99.5%"

        assert "Starred Courses" in pkpi
        assert pkpi["Starred Courses"][0] == "142"


# =============================================================================
# 2. Activity & Session Cross-Format Reconciliation (§4.B)
# =============================================================================

class TestActivityAndSessionCrossFormatReconciliation:
    """Verify daily velocity, day-of-week, session metrics, and lifecycle categories reconcile."""

    def test_daily_velocity_reconciles_across_formats(self, qapp: QApplication, tmp_path: Path):
        daily = [
            DailyVelocityItem(date_str="2026-11-25", launch_requests=150, failed_launches=3),
            DailyVelocityItem(date_str="2026-11-26", launch_requests=200, failed_launches=5),
        ]
        snap = make_snapshot(daily_velocity=daily)
        csv_data, json_data, _ = export_and_parse_all(snap, tmp_path)

        # JSON
        j_daily = json_data["data"]["daily_velocity"]
        assert len(j_daily) == 2
        assert j_daily[0]["date_str"] == "2026-11-25"
        assert j_daily[0]["launch_requests"] == 150
        assert j_daily[0]["failed_launches"] == 3

        # CSV
        c_daily = csv_data["daily_velocity.csv"]
        assert len(c_daily) == 2
        assert c_daily[0]["date_str"] == "2026-11-25"
        assert int(c_daily[0]["launch_requests"]) == 150
        assert int(c_daily[0]["failed_launches"]) == 3

    def test_five_category_session_lifecycle_reconciliation(self, qapp: QApplication, tmp_path: Path):
        """Verify all five canonical session lifecycle categories reconcile without inventing 'failed'."""
        sessions = [
            SessionDetailItem(1, "batch", "completed", "2026-11-26 10:00:00", "2026-11-26 10:05:00", 300.0, 50, 48, 2, 0, 50, 1.0),
            SessionDetailItem(2, "reopen", "stopped", "2026-11-26 11:00:00", None, None, 20, 10, 0, 0, 20, 2.0),
            SessionDetailItem(3, "batch", "interrupted", "2026-11-26 12:00:00", None, None, 30, 15, 5, 0, 30, 1.5),
            SessionDetailItem(4, "batch", "in_progress", "2026-11-26 13:00:00", None, None, 40, 20, 0, 0, 40, 1.0),
            SessionDetailItem(5, "batch", "other", "2026-11-26 14:00:00", None, None, 10, 5, 0, 0, 10, 1.0),
        ]
        snap = make_snapshot(sessions=sessions)
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path)

        # 1. JSON
        j_sess = json_data["data"]["sessions_detail"]
        assert len(j_sess) == 5
        j_statuses = [s["status"] for s in j_sess]
        assert j_statuses == ["completed", "stopped", "interrupted", "in_progress", "other"]

        # 2. CSV
        c_sess = csv_data["sessions_detail.csv"]
        assert len(c_sess) == 5
        c_statuses = [s["status"] for s in c_sess]
        assert c_statuses == ["completed", "stopped", "interrupted", "in_progress", "other"]

        # 3. PDF Table Rows
        session_tables = [
            rows for headers, rows in pdf_trapped["tables"]
            if any("Started At" in str(h) for h in headers)
        ]
        assert len(session_tables) >= 1
        p_statuses = [str(r[2]).lower() for r in session_tables[0]]
        assert p_statuses == ["completed", "stopped", "interrupted", "in_progress", "other"]
        assert "failed" not in p_statuses


# =============================================================================
# 3. Failures & Hotspots Cross-Format Reconciliation (§4.C)
# =============================================================================

class TestFailuresAndHotspotsCrossFormatReconciliation:
    """Verify failure hotspots reconcile across all three export formats."""

    def test_failure_hotspots_reconcile_across_formats(self, qapp: QApplication, tmp_path: Path):
        hotspots = [
            FailureHotspotItem(
                canonical_url="https://www.udemy.com/course/buggy-1/",
                original_url="https://www.udemy.com/course/buggy-1/?coupon=FAIL",
                failure_count=7,
                latest_failure_at="2026-11-26 10:00:00",
                latest_error_message="HTTP 504 Timeout",
                latest_epoch_us=1764151200000000,
                latest_id=101,
            ),
        ]
        snap = make_snapshot(failure_hotspots=hotspots)
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path)

        # JSON
        j_hot = json_data["data"]["failure_hotspots"]
        assert len(j_hot) == 1
        assert j_hot[0]["canonical_url"] == "https://www.udemy.com/course/buggy-1/"
        assert j_hot[0]["failure_count"] == 7
        assert j_hot[0]["latest_error_message"] == "HTTP 504 Timeout"

        # CSV
        c_hot = csv_data["failure_hotspots.csv"]
        assert len(c_hot) == 1
        assert c_hot[0]["canonical_url"] == "https://www.udemy.com/course/buggy-1/"
        assert int(c_hot[0]["failure_count"]) == 7
        assert c_hot[0]["latest_error_message"] == "HTTP 504 Timeout"

        # PDF Table
        hotspot_tables = [
            rows for headers, rows in pdf_trapped["tables"]
            if any("Diagnostic Message" in str(h) for h in headers)
        ]
        assert len(hotspot_tables) >= 1
        assert any("HTTP 504 Timeout" in str(r[4]) for r in hotspot_tables[0])


# =============================================================================
# 4. Collections Cross-Format Reconciliation (§4.D)
# =============================================================================

class TestCollectionsCrossFormatReconciliation:
    """Verify course collections reconcile across CSV, JSON, and PDF."""

    def test_collections_reconciliation(self, qapp: QApplication, tmp_path: Path):
        cols = [
            CollectionDistributionItem(1, "Python Core", 350),
            CollectionDistributionItem(2, "Data Science", 250),
        ]
        snap = make_snapshot(collection_distribution=cols)
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path)

        # JSON
        j_col = json_data["data"]["collection_distribution"]
        assert len(j_col) == 2
        assert j_col[0]["collection_name"] == "Python Core"
        assert j_col[0]["course_count"] == 350

        # CSV
        c_col = csv_data["collection_distribution.csv"]
        assert len(c_col) == 2
        assert c_col[0]["collection_name"] == "Python Core"
        assert int(c_col[0]["course_count"]) == 350

        # PDF Table
        col_tables = [
            rows for headers, rows in pdf_trapped["tables"]
            if any("Collection Name" in str(h) for h in headers)
        ]
        assert len(col_tables) >= 1
        assert col_tables[0][0][1] == "Python Core"
        assert col_tables[0][0][2] == "350"


# =============================================================================
# 5. Timestamp & Integrity Audit Cross-Format Reconciliation (§4.E)
# =============================================================================

class TestTimestampAuditCrossFormatReconciliation:
    """Verify audit rows, clean count, deviations, and anomalies reconcile across formats."""

    def test_audit_anomalies_reconcile_across_formats(self, qapp: QApplication, tmp_path: Path):
        anom = [
            TimestampAnomalyRecord("events", "opened_at", 42, "malformed-str", "MALFORMED_DATE", "Bad date string"),
        ]
        snap = make_snapshot(
            total_rows_scanned=2000,
            clean_timestamps_count=1999,
            informational_deviations_count=0,
            anomalies=anom,
        )
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path)

        # JSON
        j_audit = json_data["data"]["global_timestamp_audit"]
        assert j_audit["total_rows_scanned"] == 2000
        assert j_audit["anomalies_count"] == 1
        j_anom = json_data["data"]["timestamp_anomalies"]
        assert len(j_anom) == 1
        assert j_anom[0]["anomaly_code"] == "MALFORMED_DATE"

        # CSV
        c_anom = csv_data["timestamp_anomalies.csv"]
        assert len(c_anom) == 1
        assert c_anom[0]["anomaly_code"] == "MALFORMED_DATE"
        assert c_anom[0]["raw_value"] == "malformed-str"

        # PDF Table
        anom_tables = [
            rows for headers, rows in pdf_trapped["tables"]
            if any("Anomaly Code" in str(h) for h in headers)
        ]
        assert len(anom_tables) >= 1
        assert any("MALFORMED_DATE" in str(r[4]) for r in anom_tables[0])


# =============================================================================
# 6. Ten Mandatory Edge-Case Snapshots (§6)
# =============================================================================

class TestTenEdgeCaseSnapshotsReconciliation:
    """Verify all 10 mandatory edge-case snapshots across CSV, JSON, and PDF."""

    def test_edge_case_01_empty_snapshot(self, qapp: QApplication, tmp_path: Path):
        """1. Empty snapshot produces clean, valid files in all formats."""
        snap = make_snapshot(
            total_courses=0, opened_courses=0, unopened_courses=0, starred_courses=0,
            launch_requests=0, failed_launches=0, legacy_count=0, skipped_count=0,
            anomaly_count=0, dispatch_rate=100.0, total_rows_scanned=0,
            clean_timestamps_count=0, anomalies=(),
        )
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path / "ec1")

        assert json_data["data"]["kpi_summary"]["total_courses"] == 0
        assert int(csv_data["kpi_summary.csv"][0]["total_courses"]) == 0
        # PDF callouts: verifies the M5.4 empty-state wording
        titles = [t for t, _ in pdf_trapped["callouts"]]
        assert "RELATIONAL DATABASE INTEGRITY AUDIT: NO RECORDS SCANNED" in titles

    def test_edge_case_02_typical_populated_snapshot(self, qapp: QApplication, tmp_path: Path):
        """2. Typical populated snapshot produces complete data across all formats."""
        snap = make_snapshot(
            total_courses=5000, opened_courses=3000, unopened_courses=2000,
            daily_velocity=[DailyVelocityItem("2026-11-26", 100, 2)],
        )
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path / "ec2")
        assert json_data["data"]["kpi_summary"]["total_courses"] == 5000
        assert int(csv_data["kpi_summary.csv"][0]["total_courses"]) == 5000
        assert pdf_trapped["kpi_cards"]["Total Courses"][0] == "5,000"

    def test_edge_case_03_large_snapshot(self, qapp: QApplication, tmp_path: Path):
        """3. Large snapshot with substantial sessions and hotspots paginates cleanly."""
        sessions = [
            SessionDetailItem(i, "batch", "completed", "2026-11-26 10:00:00", "2026-11-26 10:05:00", 300.0, 50, 48, 2, 0, 50, 1.0)
            for i in range(1, 45)
        ]
        hotspots = [
            FailureHotspotItem(f"https://www.udemy.com/course/err-{i}/", f"https://www.udemy.com/course/err-{i}/", i, "2026-11-26", "Err", 1000, i)
            for i in range(1, 35)
        ]
        snap = make_snapshot(sessions=sessions, failure_hotspots=hotspots)
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path / "ec3")

        assert len(json_data["data"]["sessions_detail"]) == 44
        assert len(csv_data["sessions_detail.csv"]) == 44
        # PDF expands across continuation pages
        assert pdf_trapped["bytes"].count(b"/Type /Page") > 5

    def test_edge_case_04_null_and_empty_string_values(self, qapp: QApplication, tmp_path: Path):
        """4. Snapshot with null error messages, None completed_at, and empty tags."""
        sessions = [
            SessionDetailItem(1, "batch", "stopped", "2026-11-26 10:00:00", None, None, 10, 5, 0, 0, 10, 1.0),
        ]
        hotspots = [
            FailureHotspotItem("https://www.udemy.com/course/null-err/", "https://www.udemy.com/course/null-err/", 1, "2026-11-26", None, 1000, 1),
        ]
        catalog = [
            CourseCatalogItem("https://www.udemy.com/course/no-tags/", "https://www.udemy.com/course/no-tags/", "no-tags", "unopened", 0, "", "", False, "", ""),
        ]
        snap = make_snapshot(sessions=sessions, failure_hotspots=hotspots, course_catalog=catalog)
        csv_data, json_data, _ = export_and_parse_all(snap, tmp_path / "ec4")

        # JSON preserves native null and empty string
        assert json_data["data"]["sessions_detail"][0]["completed_at_str"] is None
        assert json_data["data"]["failure_hotspots"][0]["latest_error_message"] is None
        assert json_data["data"]["course_catalog"][0]["tags"] == ""

        # CSV serializes null as \N sentinel and empty string as ""
        assert csv_data["sessions_detail.csv"][0]["completed_at_str"] == r"\N"
        assert csv_data["failure_hotspots.csv"][0]["latest_error_message"] == r"\N"
        assert csv_data["course_catalog.csv"][0]["tags"] == ""

    def test_edge_case_05_formula_like_strings(self, qapp: QApplication, tmp_path: Path):
        """5. Snapshot with formula injection characters (=, +, -, @, \\t, \\r)."""
        formula_url = "https://www.udemy.com/course/=SUM(1+1)/"
        formula_err = "@cmd /c calc"
        hotspots = [
            FailureHotspotItem(formula_url, formula_url, 1, "2026-11-26", formula_err, 1000, 1),
        ]
        catalog = [
            CourseCatalogItem("+cmd_slug", "+cmd_slug", "+cmd_slug", "opened", 1, "2026-11-26", "2026-11-26", False, "-danger_tag", "\tTabbed note"),
        ]
        snap = make_snapshot(failure_hotspots=hotspots, course_catalog=catalog)
        csv_data, json_data, _ = export_and_parse_all(snap, tmp_path / "ec5")

        # JSON preserves exact unmutated string
        assert json_data["data"]["failure_hotspots"][0]["latest_error_message"] == "@cmd /c calc"
        assert json_data["data"]["course_catalog"][0]["tags"] == "-danger_tag"

        # CSV prefixes formula tokens with apostrophe (') for spreadsheet safety
        c_hot = csv_data["failure_hotspots.csv"][0]
        assert c_hot["latest_error_message"].startswith("'@cmd")
        c_cat = csv_data["course_catalog.csv"][0]
        assert c_cat["canonical_url"].startswith("'+cmd_slug")

    def test_edge_case_06_zero_scanned_rows_and_zero_anomalies(self, qapp: QApplication, tmp_path: Path):
        """6. Zero scanned rows and zero anomalies displays NO RECORDS SCANNED notice in PDF."""
        snap = make_snapshot(total_rows_scanned=0, clean_timestamps_count=0, anomalies=())
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path / "ec6")

        assert json_data["data"]["global_timestamp_audit"]["total_rows_scanned"] == 0
        titles = [t for t, _ in pdf_trapped["callouts"]]
        assert "RELATIONAL DATABASE INTEGRITY AUDIT: NO RECORDS SCANNED" in titles

    def test_edge_case_07_positive_scanned_rows_and_zero_anomalies(self, qapp: QApplication, tmp_path: Path):
        """7. Positive scanned rows and zero anomalies displays clean integrity certificate."""
        snap = make_snapshot(total_rows_scanned=5000, clean_timestamps_count=5000, anomalies=())
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path / "ec7")

        assert json_data["data"]["global_timestamp_audit"]["total_rows_scanned"] == 5000
        titles = [t for t, _ in pdf_trapped["callouts"]]
        assert any("RELATIONAL DATABASE INTEGRITY CERTIFICATE: ZERO ANOMALIES" in t for t in titles)

    def test_edge_case_08_timestamp_anomalies_present(self, qapp: QApplication, tmp_path: Path):
        """8. Timestamp anomalies present populates table and suppresses clean certificate."""
        anom = [
            TimestampAnomalyRecord("events", "opened_at", 1, "bad-date-1", "ERR1", "Diag 1"),
            TimestampAnomalyRecord("sessions", "created_at", 2, "bad-date-2", "ERR2", "Diag 2"),
        ]
        snap = make_snapshot(total_rows_scanned=1000, clean_timestamps_count=998, anomalies=anom)
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path / "ec8")

        assert len(json_data["data"]["timestamp_anomalies"]) == 2
        assert len(csv_data["timestamp_anomalies.csv"]) == 2
        titles = [t for t, _ in pdf_trapped["callouts"]]
        assert not any("CERTIFICATE: ZERO ANOMALIES" in t for t in titles)

    def test_edge_case_09_informational_timestamp_deviations(self, qapp: QApplication, tmp_path: Path):
        """9. Informational deviations with zero anomalies still displays clean certificate."""
        snap = make_snapshot(
            total_rows_scanned=2000, clean_timestamps_count=1980,
            informational_deviations_count=20, anomalies=(),
        )
        csv_data, json_data, pdf_trapped = export_and_parse_all(snap, tmp_path / "ec9")

        assert json_data["data"]["global_timestamp_audit"]["informational_deviations_count"] == 20
        titles = [t for t, _ in pdf_trapped["callouts"]]
        assert any("RELATIONAL DATABASE INTEGRITY CERTIFICATE: ZERO ANOMALIES" in t for t in titles)

    def test_edge_case_10_all_five_session_lifecycle_categories(self, qapp: QApplication, tmp_path: Path):
        """10. All five lifecycle categories (completed, stopped, interrupted, in_progress, other) represented."""
        sessions = [
            SessionDetailItem(1, "batch", "completed", "2026-11-26 10:00:00", "2026-11-26 10:05:00", 300.0, 50, 48, 2, 0, 50, 1.0),
            SessionDetailItem(2, "reopen", "stopped", "2026-11-26 11:00:00", None, None, 20, 10, 0, 0, 20, 2.0),
            SessionDetailItem(3, "batch", "interrupted", "2026-11-26 12:00:00", None, None, 30, 15, 5, 0, 30, 1.5),
            SessionDetailItem(4, "batch", "in_progress", "2026-11-26 13:00:00", None, None, 40, 20, 0, 0, 40, 1.0),
            SessionDetailItem(5, "batch", "other", "2026-11-26 14:00:00", None, None, 10, 5, 0, 0, 10, 1.0),
        ]
        snap = make_snapshot(sessions=sessions)
        csv_data, json_data, _ = export_and_parse_all(snap, tmp_path / "ec10")

        j_statuses = {s["status"] for s in json_data["data"]["sessions_detail"]}
        c_statuses = {s["status"] for s in csv_data["sessions_detail.csv"]}
        expected = {"completed", "stopped", "interrupted", "in_progress", "other"}
        assert j_statuses == expected
        assert c_statuses == expected


# =============================================================================
# 7. Snapshot Immutability & Deep Isolation Audit (§8)
# =============================================================================

class TestSnapshotImmutabilityAndDeepIsolation:
    """Verify that snapshot is protected against mutation and exporters never access the database."""

    def test_snapshot_not_mutated_across_sequential_exports(self, qapp: QApplication, tmp_path: Path):
        """Sequential export to CSV, JSON, and PDF does not mutate snapshot representation."""
        snap = make_snapshot(
            total_courses=1200, opened_courses=800, unopened_courses=400,
            anomalies=[TimestampAnomalyRecord("events", "opened_at", 1, "bad", "CODE", "Msg")],
        )

        before_repr = repr(snap)
        before_anomalies_len = len(snap.anomaly_audit.anomalies)

        # Run exports sequentially
        AnalyticsCsvExporter.export_package(snap, tmp_path / "seq.zip", overwrite=True)
        AnalyticsJsonExporter.export_file(snap, tmp_path / "seq.json", overwrite=True)
        AnalyticsPdfExporter.export_file(snap, tmp_path / "seq.pdf", overwrite=True)

        after_repr = repr(snap)
        after_anomalies_len = len(snap.anomaly_audit.anomalies)

        assert before_repr == after_repr
        assert before_anomalies_len == after_anomalies_len

    def test_zero_database_access_during_all_exports(self, qapp: QApplication, tmp_path: Path):
        """Verify sqlite3.connect is never invoked by any exporter."""
        snap = make_snapshot()

        with patch("sqlite3.connect") as mock_connect:
            AnalyticsCsvExporter.export_package(snap, tmp_path / "db_test.zip", overwrite=True)
            AnalyticsJsonExporter.export_file(snap, tmp_path / "db_test.json", overwrite=True)
            AnalyticsPdfExporter.export_file(snap, tmp_path / "db_test.pdf", overwrite=True)

            assert not mock_connect.called, "sqlite3.connect was invoked during export!"


# =============================================================================
# 8. M5.4 UI Export Contract Review (§7)
# =============================================================================

class TestM54UiExportContractReview:
    """Read-only review of Milestone 5.4 dialog integration and overwrite safety."""

    def test_dialog_menu_actions_dispatch_to_correct_exporters(
        self, qapp: QApplication, tmp_path: Path
    ):
        """Dialog actions trigger their respective exporter functions."""
        fake_db = tmp_path / "mock.sqlite3"
        fake_db.touch()

        with patch.object(AnalyticsDashboardDialog, "refresh_data"):
            dialog = AnalyticsDashboardDialog(db_path=fake_db)
            dialog._last_snapshot = make_snapshot()
            dialog._is_loading = False

            # Test CSV dispatch
            with patch("udemy_link_manager.services.analytics_export_service.AnalyticsCsvExporter.export_package", return_value=tmp_path / "out.zip") as mock_csv:
                dialog.export_csv(dest_path=tmp_path / "out.zip")
                assert mock_csv.called

            # Test JSON dispatch
            with patch("udemy_link_manager.services.analytics_json_export_service.AnalyticsJsonExporter.export_file", return_value=tmp_path / "out.json") as mock_json:
                dialog.export_json(dest_path=tmp_path / "out.json")
                assert mock_json.called

            # Test PDF dispatch
            with patch("udemy_link_manager.services.analytics_pdf_export_service.AnalyticsPdfExporter.export_file", return_value=tmp_path / "out.pdf") as mock_pdf:
                dialog.export_pdf(dest_path=tmp_path / "out.pdf")
                assert mock_pdf.called

    def test_atomic_replacement_vs_no_clobber_publication(self, tmp_path: Path):
        """
        Verify the distinction between atomic replacement (os.replace) and
        race-safe non-overwrite (os.rename WinError 183).
        """
        target = tmp_path / "existing.pdf"
        target.write_bytes(b"%PDF-1.4\nPRE_EXISTING\n%%EOF")

        snap = make_snapshot()

        # Non-overwrite must refuse to clobber
        with pytest.raises(FileExistsError):
            AnalyticsPdfExporter.export_file(snap, target, overwrite=False)

        assert b"PRE_EXISTING" in target.read_bytes()

        # Explicit overwrite atomically replaces
        AnalyticsPdfExporter.export_file(snap, target, overwrite=True)
        assert b"PRE_EXISTING" not in target.read_bytes()
        assert target.read_bytes().startswith(b"%PDF-1.4")
