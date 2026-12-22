"""
tests/test_link_manager/test_analytics_csv_export.py — Unit Tests for CSV Analytics Exporter
=============================================================================================

Phase 5, Milestone 5.1 & 5.1.1 Verification Suite.
Tests:
- Archive structure and member completeness (9 CSVs + metadata manifest).
- Exact header order and DTO field coverage for all tables.
- Value accuracy, null representation, and boolean serialization.
- UTF-8 with BOM (utf-8-sig) encoding on all CSV members.
- Formula injection protection (CWE-1236) across adversarial inputs (ASCII, Unicode whitespace, BOM).
- Documented, reversible NULL-sentinel convention (\\N, "", \\\\N escaping).
- Filesystem safety, race-safe overwrite prevention without TOCTOU windows, and atomic cleanup.
- Byte-for-byte reproducible ZIP archives with normalized member timestamps.
- Data isolation (zero snapshot mutation, zero database access).
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import io
import os
from pathlib import Path
import time
from unittest.mock import patch
import zipfile
from zoneinfo import ZoneInfo

import pytest

from udemy_link_manager.services.analytics_export_service import (
    ESCAPED_NULL_SENTINEL,
    FORMULA_PREFIXES,
    NULL_SENTINEL,
    WHITESPACE_CHARS,
    ZIP_MEMBER_ORDER,
    AnalyticsCsvExporter,
    decode_csv_value,
    format_raw_value,
    sanitize_csv_string,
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
            completed_at_str=None,  # Nullable timestamp
            duration_seconds=None,  # Nullable duration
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
            notes="Excellent course",
        ),
        CourseCatalogItem(
            canonical_url="https://www.udemy.com/course/clean-code/",
            original_url="https://www.udemy.com/course/clean-code/",
            course_slug="clean-code",
            opening_status="remaining",
            open_count=0,
            first_opened_at="",
            last_opened_at="",
            is_favorite=False,
            tags="",
            notes="",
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
            diagnostic_message="Malformed date format",
        ),
        TimestampAnomalyRecord(
            table_name="sessions",
            column_name="epoch_timestamp",
            row_id=88,
            raw_value=-999999999,  # Negative numeric raw value
            anomaly_code="NEGATIVE_EPOCH",
            diagnostic_message="Epoch timestamp precedes epoch 0",
        ),
    )
    audit = GlobalTimestampAuditResult(
        total_rows_scanned=2500,
        clean_timestamps_count=2498,
        informational_deviations_count=0,
        anomalies_count=2,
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
    """Fixture providing an empty snapshot to verify empty-state headers and behavior."""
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
        elapsed_ms=5.0,
    )


# =============================================================================
# A. Archive Structure & Completeness Tests
# =============================================================================

class TestArchiveStructure:
    """Verify ZIP archive integrity, members, and deterministic ordering."""

    def test_zip_package_creation_and_integrity(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "analytics_export.zip"
        result_path = AnalyticsCsvExporter.export_package(populated_snapshot, target)

        assert result_path == target
        assert target.exists()
        assert target.stat().st_size > 0
        assert zipfile.is_zipfile(target)

        with zipfile.ZipFile(target, "r") as zf:
            assert zf.testzip() is None, "ZIP package corrupted or failed CRC check"

    def test_zip_member_completeness(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "complete_export.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        expected_members = set(ZIP_MEMBER_ORDER)
        with zipfile.ZipFile(target, "r") as zf:
            actual_members = set(zf.namelist())

        assert actual_members == expected_members, f"Missing members: {expected_members - actual_members}"

    def test_zip_deterministic_member_ordering(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "ordered_export.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        with zipfile.ZipFile(target, "r") as zf:
            actual_order = tuple(zf.namelist())

        assert actual_order == ZIP_MEMBER_ORDER

    def test_no_duplicate_members(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "dedup_export.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        with zipfile.ZipFile(target, "r") as zf:
            names = zf.namelist()
            assert len(names) == len(set(names))

    def test_metadata_manifest_contents(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "meta_export.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        with zipfile.ZipFile(target, "r") as zf:
            meta_text = zf.read("export_metadata.txt").decode("utf-8")

        assert "UDEMY LINK MANAGER — ANALYTICS EXPORT METADATA" in meta_text
        assert "Exporter: AnalyticsCsvExporter" in meta_text
        assert "Exporter Version: 1.1.0" in meta_text
        assert "Generation: 1" in meta_text
        assert "Reporting Timezone: UTC" in meta_text
        assert "kpi_summary.csv: 1 record" in meta_text
        assert "daily_velocity.csv: 2 records" in meta_text
        assert "sessions_detail.csv: 2 records" in meta_text
        assert "Formula Injection Protection (CWE-1236) is active." in meta_text
        assert "SQL NULL values are serialized as standard PostgreSQL/MySQL '\\N' sentinels." in meta_text


# =============================================================================
# B. Headers and Schema Tests
# =============================================================================

class TestHeadersAndSchemas:
    """Verify exact column headers and schema conformance."""

    def test_exact_headers_for_all_tables(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "headers_test.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        expected_headers = {
            "kpi_summary.csv": [
                "total_courses", "opened_courses", "unopened_courses", "starred_courses",
                "launch_requests", "failed_launches", "legacy_count", "skipped_count",
                "anomaly_count", "dispatch_rate"
            ],
            "daily_velocity.csv": ["date_str", "launch_requests", "failed_launches"],
            "day_of_week_distribution.csv": ["day_index", "day_name", "launch_requests", "failed_launches", "percentage"],
            "sessions_detail.csv": [
                "session_id", "session_type", "status", "started_at_str", "completed_at_str",
                "duration_seconds", "total_requested", "total_launched", "total_failed",
                "total_skipped", "batch_size", "delay_seconds"
            ],
            "failure_hotspots.csv": [
                "canonical_url", "original_url", "failure_count", "latest_failure_at",
                "latest_error_message", "latest_epoch_us", "latest_id"
            ],
            "course_catalog.csv": [
                "canonical_url", "original_url", "course_slug", "opening_status",
                "open_count", "first_opened_at", "last_opened_at", "is_favorite",
                "tags", "notes"
            ],
            "course_activity.csv": [
                "canonical_url", "original_url", "period_launches", "period_failures",
                "last_launched_at", "latest_epoch_us"
            ],
            "collection_distribution.csv": ["collection_id", "collection_name", "course_count"],
            "timestamp_anomalies.csv": [
                "table_name", "column_name", "row_id", "raw_value", "anomaly_code", "diagnostic_message"
            ],
        }

        with zipfile.ZipFile(target, "r") as zf:
            for csv_name, exp_cols in expected_headers.items():
                content = zf.read(csv_name).decode("utf-8-sig")
                reader = csv.reader(io.StringIO(content))
                actual_cols = next(reader)
                assert actual_cols == exp_cols, f"Header mismatch in {csv_name}"

    def test_empty_collections_produce_headers_with_zero_data_rows(
        self, tmp_path: Path, empty_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "empty_export.zip"
        AnalyticsCsvExporter.export_package(empty_snapshot, target)

        with zipfile.ZipFile(target, "r") as zf:
            for member in zf.namelist():
                if not member.endswith(".csv"):
                    continue
                content = zf.read(member).decode("utf-8-sig")
                reader = list(csv.reader(io.StringIO(content)))
                assert len(reader) >= 1, f"{member} has no headers"
                if member == "kpi_summary.csv":
                    assert len(reader) == 2
                else:
                    assert len(reader) == 1, f"{member} should have 0 data rows, got {len(reader)-1}"


# =============================================================================
# C. Values and Data Integrity Tests
# =============================================================================

class TestValuesAndDataIntegrity:
    """Verify value serialization accuracy and null handling."""

    def test_kpi_values_accuracy(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "kpi_val_test.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        with zipfile.ZipFile(target, "r") as zf:
            content = zf.read("kpi_summary.csv").decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(content))
            row = next(reader)

        assert int(row["total_courses"]) == 1200
        assert int(row["opened_courses"]) == 850
        assert int(row["unopened_courses"]) == 350
        assert int(row["starred_courses"]) == 42
        assert int(row["launch_requests"]) == 850
        assert int(row["failed_launches"]) == 15
        assert int(row["legacy_count"]) == 8
        assert int(row["skipped_count"]) == 20
        assert int(row["anomaly_count"]) == 2
        assert float(row["dispatch_rate"]) == 98.27

    def test_sessions_detail_null_handling(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "sessions_val_test.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        with zipfile.ZipFile(target, "r") as zf:
            content = zf.read("sessions_detail.csv").decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(content)))

        # Row 1: completed session
        assert rows[0]["session_id"] == "101"
        assert rows[0]["status"] == "completed"
        assert rows[0]["completed_at_str"] == "2026-11-26 10:05:30"
        assert rows[0]["duration_seconds"] == "330.00"

        # Row 2: stopped session with null completion and duration (standard \N convention)
        assert rows[1]["session_id"] == "102"
        assert rows[1]["status"] == "stopped"
        assert rows[1]["completed_at_str"] == NULL_SENTINEL
        assert rows[1]["duration_seconds"] == NULL_SENTINEL
        assert decode_csv_value(rows[1]["completed_at_str"]) is None
        assert decode_csv_value(rows[1]["duration_seconds"]) is None

    def test_course_catalog_booleans_and_text(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "catalog_val_test.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        with zipfile.ZipFile(target, "r") as zf:
            content = zf.read("course_catalog.csv").decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(content)))

        assert len(rows) == 2
        assert rows[0]["is_favorite"] == "true"
        assert rows[0]["tags"] == "python, programming"
        assert rows[0]["notes"] == "Excellent course"

        assert rows[1]["is_favorite"] == "false"
        assert rows[1]["tags"] == ""
        assert rows[1]["notes"] == ""

    def test_timestamp_anomalies_raw_value_types(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "anomalies_val_test.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        with zipfile.ZipFile(target, "r") as zf:
            content = zf.read("timestamp_anomalies.csv").decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(content)))

        assert len(rows) == 2
        # Row 0: string raw value
        assert rows[0]["raw_value"] == "2026-02-31 99:99:99"
        # Row 1: negative integer raw value (must NOT be prefixed with apostrophe)
        assert rows[1]["raw_value"] == "-999999999"


# =============================================================================
# D. Encoding and CSV Correctness Tests
# =============================================================================

class TestEncodingAndCsvCorrectness:
    """Verify UTF-8 BOM encoding, Unicode preservation, and special character quoting."""

    def test_utf8_bom_present_on_all_csv_members(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "bom_test.zip"
        AnalyticsCsvExporter.export_package(populated_snapshot, target)

        with zipfile.ZipFile(target, "r") as zf:
            for member in zf.namelist():
                if not member.endswith(".csv"):
                    continue
                raw_bytes = zf.read(member)
                assert raw_bytes.startswith(b"\xef\xbb\xbf"), f"Missing UTF-8 BOM on {member}"

    def test_unicode_and_emojis_preserved(self, tmp_path: Path):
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
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(1, 1, 0, 1, 1, 0, 0, 0, 0, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=(),
            course_catalog=catalog,
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=GlobalTimestampAuditResult(1, 1, 0, 0, []),
        )
        target = tmp_path / "unicode_test.zip"
        AnalyticsCsvExporter.export_package(snap, target)

        with zipfile.ZipFile(target, "r") as zf:
            content = zf.read("course_catalog.csv").decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(content)))

        assert rows[0]["course_slug"] == "python-курс-🐍"
        assert rows[0]["tags"] == "Питон, 日本語, 🐍🚀"
        assert rows[0]["notes"] == "Crème brûlée & Café"

    def test_special_characters_quoting(self, tmp_path: Path):
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        catalog = (
            CourseCatalogItem(
                canonical_url="https://www.udemy.com/course/test/",
                original_url="https://www.udemy.com/course/test/",
                course_slug="test",
                opening_status="opened",
                open_count=1,
                first_opened_at="2026-11-26 12:00:00",
                last_opened_at="2026-11-26 12:00:00",
                is_favorite=False,
                tags='tag1, "quoted tag", tag3',
                notes="Line 1\nLine 2\r\nLine 3, with comma",
            ),
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(1, 1, 0, 0, 1, 0, 0, 0, 0, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=(),
            course_catalog=catalog,
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=GlobalTimestampAuditResult(1, 1, 0, 0, []),
        )
        target = tmp_path / "special_chars.zip"
        AnalyticsCsvExporter.export_package(snap, target)

        with zipfile.ZipFile(target, "r") as zf:
            content = zf.read("course_catalog.csv").decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(content)))

        assert rows[0]["tags"] == 'tag1, "quoted tag", tag3'
        assert rows[0]["notes"] == "Line 1\nLine 2\r\nLine 3, with comma"


# =============================================================================
# E. Formula Injection Protection Tests
# =============================================================================

class TestFormulaInjectionProtection:
    """Adversarial tests verifying neutralization of CWE-1236 spreadsheet formula injection."""

    @pytest.mark.parametrize(
        "payload,expected",
        [
            ("=1+1", "'=1+1"),
            ("+1-2", "'+1-2"),
            ("-cmd|' /C calc'!A0", "'-cmd|' /C calc'!A0"),
            ("@SUM(A1:A10)", "'@SUM(A1:A10)"),
            ("  =1+1", "'  =1+1"),  # Leading spaces before =
            ("    +2+2", "'    +2+2"),
            ("\t=cmd", "'\t=cmd"),  # Leading tab
            ("\r=cmd", "'\r=cmd"),  # Leading carriage return
            ("\f+cmd", "'\f+cmd"),  # Leading form feed
            ("\v-cmd", "'\v-cmd"),  # Leading vertical tab
            ("\u0085=1+1", "'\u0085=1+1"),  # Next Line (NEL, U+0085)
            ("\u0085+1-2", "'\u0085+1-2"),  # Next Line (NEL, U+0085) with +
            ("\u0085-cmd", "'\u0085-cmd"),  # Next Line (NEL, U+0085) with -
            ("\u0085@SUM(A1)", "'\u0085@SUM(A1)"),  # Next Line (NEL, U+0085) with @
            ("\u00a0=1+1", "'\u00a0=1+1"),  # Non-breaking space (NBSP)
            ("\u3000@SUM(A1)", "'\u3000@SUM(A1)"),  # Ideographic space (CJK)
            ("\ufeff-10", "'\ufeff-10"),  # Zero-width no-break space / BOM
            (" \t \r\n =cmd", "' \t \r\n =cmd"),  # Mixed whitespace
            ("- Course Description", "'- Course Description"),  # Ordinary dash text
            ("=HYPERLINK(\"http://malicious.com\")", "'=HYPERLINK(\"http://malicious.com\")"),
        ],
    )
    def test_untrusted_string_formula_sanitization(self, payload: str, expected: str):
        assert sanitize_csv_string(payload) == expected

    def test_benign_strings_untouched(self):
        assert sanitize_csv_string("Python Masterclass") == "Python Masterclass"
        assert sanitize_csv_string("100% Free Course") == "100% Free Course"
        assert sanitize_csv_string("") == ""
        assert sanitize_csv_string(None) == NULL_SENTINEL
        assert sanitize_csv_string(r"\N") == ESCAPED_NULL_SENTINEL
        assert sanitize_csv_string(r"\\N") == r"\\\N"
        assert sanitize_csv_string(r"\Notebook") == r"\Notebook"

    def test_numeric_fields_not_tampered(self, tmp_path: Path):
        """Legitimate negative numbers must remain numeric without single-quote prefix."""
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        anomalies = (
            TimestampAnomalyRecord(
                table_name="events",
                column_name="epoch",
                row_id=1,
                raw_value=-15,  # Negative int
                anomaly_code="ERR",
                diagnostic_message="Msg",
            ),
            TimestampAnomalyRecord(
                table_name="events",
                column_name="float_val",
                row_id=2,
                raw_value=-0.5,  # Negative float
                anomaly_code="ERR",
                diagnostic_message="Msg",
            ),
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(1, 1, 0, 0, 1, 0, 0, 0, 0, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=(),
            course_catalog=(),
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=GlobalTimestampAuditResult(2, 0, 0, 2, list(anomalies)),
        )
        target = tmp_path / "numeric_neg.zip"
        AnalyticsCsvExporter.export_package(snap, target)

        with zipfile.ZipFile(target, "r") as zf:
            content = zf.read("timestamp_anomalies.csv").decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(content)))

        assert rows[0]["raw_value"] == "-15"
        assert rows[1]["raw_value"] == "-0.5"

    def test_u0085_adversarial_formula_operators(self):
        """U+0085 (NEXT LINE) followed by =, +, -, or @ must be neutralized with protective apostrophe."""
        for op in ["=", "+", "-", "@"]:
            payload = f"\u0085{op}cmd"
            sanitized = sanitize_csv_string(payload)
            assert sanitized == f"'{payload}", f"Failed to neutralize U+0085 followed by {op}"
            # Ensure untrusted payload is preserved exactly after prepending single quote
            assert sanitized[1:] == payload

    def test_u0085_benign_ordinary_text_untouched(self):
        """Benign text containing or starting with U+0085 must not be indiscriminately modified."""
        benign_texts = [
            "\u0085Ordinary Title",
            "Title with \u0085 embedded NEL",
            "\u008512345",
        ]
        for text in benign_texts:
            assert sanitize_csv_string(text) == text


# =============================================================================
# F. Null Semantics & Reversible Sentinel Tests (Milestone 5.1.1)
# =============================================================================

class TestNullSemanticsAndSentinels:
    """Verify lossless distinction between None and empty string, and reversible decoding."""

    @pytest.mark.parametrize(
        "original",
        [
            None,
            "",
            r"\N",
            r"\\N",
            r"\\\N",
            r"\\\\N",
            r"\Notebook",
            r"\\Notebook",
            "Regular course title",
            "12345",
        ],
    )
    def test_null_sentinel_roundtrip_reversibility(self, original: Optional[str]):
        encoded = sanitize_csv_string(original)
        decoded = decode_csv_value(encoded)
        assert decoded == original, f"Roundtrip failed for {original!r}: got {decoded!r} via {encoded!r}"

    def test_null_vs_empty_string_differentiation_in_catalog(self, tmp_path: Path):
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        catalog = (
            CourseCatalogItem(
                canonical_url="https://www.udemy.com/course/null-test/",
                original_url="https://www.udemy.com/course/null-test/",
                course_slug="null-test",
                opening_status="remaining",
                open_count=0,
                first_opened_at=None,  # Null date
                last_opened_at=None,   # Null date
                is_favorite=False,
                tags=None,             # Null tags
                notes=None,            # Null notes
            ),
            CourseCatalogItem(
                canonical_url="https://www.udemy.com/course/empty-test/",
                original_url="https://www.udemy.com/course/empty-test/",
                course_slug="empty-test",
                opening_status="remaining",
                open_count=0,
                first_opened_at="",    # Empty string date
                last_opened_at="",     # Empty string date
                is_favorite=False,
                tags="",               # Empty string tags
                notes="",              # Empty string notes
            ),
            CourseCatalogItem(
                canonical_url="https://www.udemy.com/course/sentinel-escape-test/",
                original_url="https://www.udemy.com/course/sentinel-escape-test/",
                course_slug="sentinel-escape-test",
                opening_status="remaining",
                open_count=0,
                first_opened_at="2026-11-26 12:00:00",
                last_opened_at="2026-11-26 12:00:00",
                is_favorite=False,
                tags=r"\N",            # Literal sentinel string
                notes=r"\\N",          # Literal double-escaped sentinel string
            ),
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(3, 1, 2, 0, 1, 0, 0, 0, 0, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=(),
            failure_hotspots=(),
            course_catalog=catalog,
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=GlobalTimestampAuditResult(3, 3, 0, 0, []),
        )
        target = tmp_path / "null_vs_empty.zip"
        AnalyticsCsvExporter.export_package(snap, target)

        with zipfile.ZipFile(target, "r") as zf:
            content = zf.read("course_catalog.csv").decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(content)))

        # Row 0: True Nulls -> \N
        assert rows[0]["tags"] == NULL_SENTINEL
        assert rows[0]["notes"] == NULL_SENTINEL
        assert rows[0]["first_opened_at"] == NULL_SENTINEL
        assert decode_csv_value(rows[0]["tags"]) is None
        assert decode_csv_value(rows[0]["notes"]) is None

        # Row 1: Explicit empty strings -> ""
        assert rows[1]["tags"] == ""
        assert rows[1]["notes"] == ""
        assert rows[1]["first_opened_at"] == ""
        assert decode_csv_value(rows[1]["tags"]) == ""
        assert decode_csv_value(rows[1]["notes"]) == ""

        # Row 2: Literal sentinels escaped -> \\N and \\\N
        assert rows[2]["tags"] == ESCAPED_NULL_SENTINEL
        assert rows[2]["notes"] == r"\\\N"
        assert decode_csv_value(rows[2]["tags"]) == r"\N"
        assert decode_csv_value(rows[2]["notes"]) == r"\\N"

    def test_failure_hotspots_null_vs_empty_error_message(self, tmp_path: Path):
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))
        hotspots = (
            FailureHotspotItem(
                canonical_url="https://www.udemy.com/course/null-err/",
                original_url="https://www.udemy.com/course/null-err/",
                failure_count=1,
                latest_failure_at="2026-11-26 12:00:00",
                latest_error_message=None,  # Null error
                latest_epoch_us=1764158400000000,
                latest_id=1,
            ),
            FailureHotspotItem(
                canonical_url="https://www.udemy.com/course/empty-err/",
                original_url="https://www.udemy.com/course/empty-err/",
                failure_count=1,
                latest_failure_at="2026-11-26 12:00:00",
                latest_error_message="",    # Empty string error
                latest_epoch_us=1764158400000000,
                latest_id=2,
            ),
        )
        snap = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(2, 0, 2, 0, 0, 2, 0, 0, 0, 0.0),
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
        target = tmp_path / "hotspot_nulls.zip"
        AnalyticsCsvExporter.export_package(snap, target)

        with zipfile.ZipFile(target, "r") as zf:
            content = zf.read("failure_hotspots.csv").decode("utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(content)))

        assert rows[0]["latest_error_message"] == NULL_SENTINEL
        assert decode_csv_value(rows[0]["latest_error_message"]) is None

        assert rows[1]["latest_error_message"] == ""
        assert decode_csv_value(rows[1]["latest_error_message"]) == ""

    def test_raw_value_null_formatting(self):
        assert format_raw_value(None) == NULL_SENTINEL
        assert format_raw_value("") == ""
        assert format_raw_value(0) == "0"
        assert format_raw_value(False) == "false"
        assert format_raw_value(True) == "true"
        assert format_raw_value(r"\N") == ESCAPED_NULL_SENTINEL

    def test_legitimate_literal_string_beginning_with_apostrophe_followed_by_equals(self):
        """A legitimate literal string starting with apostrophe then '=' must not be corrupted by default decoder."""
        val = "'=1+1"
        enc = sanitize_csv_string(val)
        assert enc == "'=1+1"
        # Default decoder contract preserves the literal cell text verbatim without corruption
        assert decode_csv_value(enc) == "'=1+1"
        # Demonstrates known ambiguity: optional heuristic unquoting removes the legitimate leading quote
        assert decode_csv_value(enc, unescape_formula_quote=True) == "=1+1"

    def test_legitimate_literal_string_beginning_with_apostrophe_followed_by_plus(self):
        """A legitimate literal string starting with apostrophe then '+' must not be corrupted by default decoder."""
        val = "'+1-2"
        enc = sanitize_csv_string(val)
        assert enc == "'+1-2"
        assert decode_csv_value(enc) == "'+1-2"
        assert decode_csv_value(enc, unescape_formula_quote=True) == "+1-2"

    def test_formula_like_string_protected_by_sanitize_csv_string(self):
        """A formula-like string protected by sanitize_csv_string produces apostrophe prefix."""
        val = "=1+1"
        enc = sanitize_csv_string(val)
        assert enc == "'=1+1"
        # Default contract returns the cell text stored in the CSV
        assert decode_csv_value(enc) == "'=1+1"
        # Optional heuristic unquoting restores the raw formula text
        assert decode_csv_value(enc, unescape_formula_quote=True) == "=1+1"

    def test_formula_like_string_preceded_by_ascii_whitespace(self):
        """A formula-like string preceded by ASCII whitespace is protected and properly decoded."""
        val = " \t =cmd"
        enc = sanitize_csv_string(val)
        assert enc == "' \t =cmd"
        assert decode_csv_value(enc) == "' \t =cmd"
        assert decode_csv_value(enc, unescape_formula_quote=True) == " \t =cmd"

    def test_formula_like_string_preceded_by_unicode_whitespace(self):
        """A formula-like string preceded by Unicode whitespace (U+0085, U+00A0) is protected and decoded."""
        val_nel = "\u0085=1+1"
        enc_nel = sanitize_csv_string(val_nel)
        assert enc_nel == "'\u0085=1+1"
        assert decode_csv_value(enc_nel) == "'\u0085=1+1"
        assert decode_csv_value(enc_nel, unescape_formula_quote=True) == "\u0085=1+1"

        val_nbsp = "\u00a0+cmd"
        enc_nbsp = sanitize_csv_string(val_nbsp)
        assert enc_nbsp == "'\u00a0+cmd"
        assert decode_csv_value(enc_nbsp) == "'\u00a0+cmd"
        assert decode_csv_value(enc_nbsp, unescape_formula_quote=True) == "\u00a0+cmd"

    def test_literal_string_containing_multiple_leading_apostrophes(self):
        """Literal strings with multiple leading apostrophes are preserved by both default and heuristic decoders."""
        val2 = "''=1+1"
        enc2 = sanitize_csv_string(val2)
        assert enc2 == "''=1+1"
        assert decode_csv_value(enc2) == "''=1+1"
        assert decode_csv_value(enc2, unescape_formula_quote=True) == "''=1+1"

        val3 = "'''=1+1"
        enc3 = sanitize_csv_string(val3)
        assert enc3 == "'''=1+1"
        assert decode_csv_value(enc3) == "'''=1+1"
        assert decode_csv_value(enc3, unescape_formula_quote=True) == "'''=1+1"

    def test_decoder_ambiguity_and_lossless_contract(self):
        """
        Proof of undecidability in single-quote CSV formula mitigation:
        Both '=1+1' and ''=1+1' produce the exact same CSV cell content ''=1+1'.
        No decoder can distinguish them from cell bytes alone.
        Therefore, decode_csv_value()'s default contract is strictly lossless:
        it never strips apostrophes, guaranteeing zero corruption of legitimate data.
        """
        raw_formula = "=1+1"
        literal_quote_formula = "'=1+1"

        enc_formula = sanitize_csv_string(raw_formula)
        enc_literal = sanitize_csv_string(literal_quote_formula)

        # Both inputs map to the identical CSV string
        assert enc_formula == "'=1+1"
        assert enc_literal == "'=1+1"
        assert enc_formula == enc_literal

        # The default decoder does not guess; it preserves the exact cell string
        assert decode_csv_value(enc_literal) == "'=1+1"

        # The heuristic unquoter strips the quote, which is correct for '=1+1' but lossy for ''=1+1'
        assert decode_csv_value(enc_formula, unescape_formula_quote=True) == "=1+1"
        assert decode_csv_value(enc_literal, unescape_formula_quote=True) == "=1+1"


# =============================================================================
# G. Filesystem Safety, Atomicity & Reproducibility Tests
# =============================================================================

class TestFilesystemSafetyAndErrors:
    """Verify atomic output, overwrite protection, and temporary file rollback."""

    def test_overwrite_false_raises_file_exists_error(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "existing.zip"
        target.write_bytes(b"EXISTING_DATA")

        with pytest.raises(FileExistsError, match="already exists"):
            AnalyticsCsvExporter.export_package(populated_snapshot, target, overwrite=False)

        # Existing content must be preserved
        assert target.read_bytes() == b"EXISTING_DATA"

    def test_overwrite_true_replaces_atomically(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "replace.zip"
        target.write_bytes(b"OLD_CONTENT")

        result = AnalyticsCsvExporter.export_package(populated_snapshot, target, overwrite=True)
        assert result == target
        assert zipfile.is_zipfile(target)
        assert target.read_bytes() != b"OLD_CONTENT"

    def test_race_safe_no_overwrite_atomicity(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """
        Simulate a TOCTOU race: destination file does not exist during initial validation,
        but is created by a concurrent process right before publication.
        The exporter must raise FileExistsError and must NOT overwrite the competing file.
        """
        target = tmp_path / "race_target.zip"
        assert not target.exists()

        original_publish = AnalyticsCsvExporter._publish_atomic

        def simulated_racing_publish(temp_path: Path, dest_target: Path, overwrite: bool):
            # A competing process writes to target right before atomic publication
            dest_target.write_bytes(b"COMPETING_PROCESS_DATA")
            return original_publish(temp_path, dest_target, overwrite=overwrite)

        with patch.object(AnalyticsCsvExporter, "_publish_atomic", side_effect=simulated_racing_publish):
            with pytest.raises(FileExistsError):
                AnalyticsCsvExporter.export_package(populated_snapshot, target, overwrite=False)

        # Competing data must remain completely intact
        assert target.read_bytes() == b"COMPETING_PROCESS_DATA"
        # Temporary files must have been cleaned up
        tmp_files = list(tmp_path.glob("*.tmp_*"))
        assert len(tmp_files) == 0

    def test_auto_append_zip_extension(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        target = tmp_path / "no_ext_target"
        result = AnalyticsCsvExporter.export_package(populated_snapshot, target)

        assert result.suffix == ".zip"
        assert result.exists()
        assert zipfile.is_zipfile(result)

    def test_missing_parent_directory_created(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "nested" / "sub" / "export.zip"
        assert not target.parent.exists()

        result = AnalyticsCsvExporter.export_package(populated_snapshot, target)
        assert result.exists()

    def test_temporary_file_cleaned_up_on_serialization_failure(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "fail_export.zip"

        with patch.object(
            AnalyticsCsvExporter,
            "_serialize_course_catalog",
            side_effect=RuntimeError("Disk write simulated failure"),
        ):
            with pytest.raises(RuntimeError, match="Disk write simulated failure"):
                AnalyticsCsvExporter.export_package(populated_snapshot, target)

        # Destination must not exist
        assert not target.exists()
        # No orphan .tmp files in parent directory
        tmp_files = list(tmp_path.glob("*.tmp_*"))
        assert len(tmp_files) == 0, f"Lingering temporary files: {tmp_files}"

    def test_none_snapshot_raises_value_error(self, tmp_path: Path):
        with pytest.raises(ValueError, match="cannot be None"):
            AnalyticsCsvExporter.export_package(None, tmp_path / "invalid.zip")

    def test_archive_byte_for_byte_reproducibility(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """
        Verify that repeated exports of the exact same snapshot produce 100%
        byte-for-byte identical ZIP archives (identical SHA-256 hashes).
        """
        target1 = tmp_path / "reproducible_1.zip"
        target2 = tmp_path / "reproducible_2.zip"

        AnalyticsCsvExporter.export_package(populated_snapshot, target1)
        time.sleep(0.05)  # Introduce temporal delay
        AnalyticsCsvExporter.export_package(populated_snapshot, target2)

        data1 = target1.read_bytes()
        data2 = target2.read_bytes()

        hash1 = hashlib.sha256(data1).hexdigest().upper()
        hash2 = hashlib.sha256(data2).hexdigest().upper()

        assert hash1 == hash2, f"Archives differ across repeated exports!\nhash1: {hash1}\nhash2: {hash2}"

        # Verify member ZipInfo timestamps are normalized to snapshot_utc
        expected_dt = populated_snapshot.context.snapshot_utc.astimezone(timezone.utc)
        expected_tuple = (
            expected_dt.year,
            expected_dt.month,
            expected_dt.day,
            expected_dt.hour,
            expected_dt.minute,
            expected_dt.second,
        )

        with zipfile.ZipFile(target1, "r") as zf:
            for info in zf.infolist():
                assert info.date_time == expected_tuple, (
                    f"Member {info.filename} timestamp not normalized: {info.date_time} != {expected_tuple}"
                )


# =============================================================================
# H. Data Isolation & Baseline Tests
# =============================================================================

class TestDataIsolation:
    """Verify zero database access, zero snapshot mutation, and production safety."""

    def test_snapshot_not_mutated(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        before_hash = hashlib.sha256(repr(populated_snapshot).encode("utf-8")).hexdigest()
        AnalyticsCsvExporter.export_package(populated_snapshot, tmp_path / "immutability.zip")
        after_hash = hashlib.sha256(repr(populated_snapshot).encode("utf-8")).hexdigest()

        assert before_hash == after_hash, "Snapshot was mutated during CSV export!"

    def test_zero_database_access(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        with patch("sqlite3.connect") as mock_connect:
            AnalyticsCsvExporter.export_package(populated_snapshot, tmp_path / "no_db.zip")
            assert not mock_connect.called, "Database connection attempted during CSV export!"

    def test_production_database_isolation(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        with open(PROD_DB_PATH, "rb") as f:
            pre_hash = hashlib.sha256(f.read()).hexdigest().upper()
        assert pre_hash == PROD_DB_HASH, "Production database was modified before test!"

        AnalyticsCsvExporter.export_package(populated_snapshot, tmp_path / "prod_iso.zip")

        with open(PROD_DB_PATH, "rb") as f:
            post_hash = hashlib.sha256(f.read()).hexdigest().upper()
        assert post_hash == PROD_DB_HASH, "Production database was modified during CSV export!"
