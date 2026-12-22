"""
tests/test_link_manager/test_analytics_json_export.py — Unit Tests for JSON Analytics Exporter
=============================================================================================

Phase 5, Milestone 5.2 Verification Suite.
Tests:
- Schema and structure: top-level keys, metadata, 9 core datasets, session metrics, audit.
- Strict type preservation: None -> null, "" -> "", numbers, booleans, arrays, objects.
- Unicode and emoji preservation without ASCII escaping.
- Rejection of non-finite floating-point values (NaN, +Inf, -Inf).
- Exact value accuracy matching authoritative DTO fields.
- Deterministic byte-for-byte serialization across repeated exports of the same snapshot.
- Atomic filesystem publication, race-safe exclusive creation, rollback, and directory creation.
- Data isolation: zero database access, zero snapshot mutation, production safety.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import time
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from udemy_link_manager.services.analytics_json_export_service import (
    EXPORTER_VERSION,
    SCHEMA_VERSION,
    AnalyticsJsonExporter,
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
            completed_at_str=None,  # Nullable completion timestamp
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
        FailureHotspotItem(
            canonical_url="https://www.udemy.com/course/null-error-course/",
            original_url="https://www.udemy.com/course/null-error-course/",
            failure_count=1,
            latest_failure_at="2026-11-26 12:30:00",
            latest_error_message=None,  # Nullable error message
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
        TimestampAnomalyRecord(
            table_name="events",
            column_name="flag",
            row_id=99,
            raw_value=True,  # Boolean raw value
            anomaly_code="UNEXPECTED_BOOLEAN",
            diagnostic_message="Boolean in timestamp column",
        ),
        TimestampAnomalyRecord(
            table_name="events",
            column_name="nullable_col",
            row_id=100,
            raw_value=None,  # Null raw value
            anomaly_code="NULL_UNEXPECTED",
            diagnostic_message="Null in non-null column",
        ),
    )
    audit = GlobalTimestampAuditResult(
        total_rows_scanned=2500,
        clean_timestamps_count=2496,
        informational_deviations_count=0,
        anomalies_count=4,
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
    """Fixture providing an empty snapshot to verify empty collections and default states."""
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
# A. Schema and Structure Tests
# =============================================================================

class TestJsonSchemaAndStructure:
    """Verify document structure, versioning, metadata, and dataset keys."""

    def test_top_level_keys_and_schema_version(self, populated_snapshot: AnalyticsDashboardSnapshot):
        doc = AnalyticsJsonExporter.export_to_dict(populated_snapshot)

        assert set(doc.keys()) == {"schema_version", "metadata", "data"}
        assert doc["schema_version"] == "1.0.0"

    def test_metadata_fields_and_types(self, populated_snapshot: AnalyticsDashboardSnapshot):
        doc = AnalyticsJsonExporter.export_to_dict(populated_snapshot)
        meta = doc["metadata"]

        assert meta["exporter"] == "AnalyticsJsonExporter"
        assert meta["exporter_version"] == "1.0.0"
        assert meta["schema_version"] == "1.0.0"
        assert meta["format"] == "JSON Analytics Document"
        assert meta["generation"] == 1
        assert meta["snapshot_utc"] == "2026-11-26T15:30:00Z"
        assert meta["reporting_timezone"] == "UTC"
        assert meta["date_range_start_utc"] == "2026-10-27T00:00:00Z"
        assert meta["date_range_end_utc"] == "2026-11-26T15:30:00Z"
        assert meta["session_type_filter"] == "batch"
        assert meta["elapsed_ms"] == 38.4

        counts = meta["record_counts"]
        assert counts["kpi_summary"] == 1
        assert counts["daily_velocity"] == 2
        assert counts["day_of_week_distribution"] == 7
        assert counts["session_summary_metrics"] == 1
        assert counts["sessions_detail"] == 2
        assert counts["failure_hotspots"] == 2
        assert counts["course_catalog"] == 2
        assert counts["course_activity"] == 1
        assert counts["collection_distribution"] == 2
        assert counts["timestamp_anomalies"] == 4

        audit = meta["integrity_audit_summary"]
        assert audit["total_rows_scanned"] == 2500
        assert audit["clean_timestamps_count"] == 2496
        assert audit["informational_deviations_count"] == 0
        assert audit["anomalies_count"] == 4

        assert "read-only representation" in meta["notice"]

    def test_data_contains_all_required_datasets(self, populated_snapshot: AnalyticsDashboardSnapshot):
        doc = AnalyticsJsonExporter.export_to_dict(populated_snapshot)
        data = doc["data"]

        expected_datasets = {
            "kpi_summary",
            "daily_velocity",
            "day_of_week_distribution",
            "session_summary_metrics",
            "sessions_detail",
            "failure_hotspots",
            "course_catalog",
            "course_activity",
            "collection_distribution",
            "timestamp_anomalies",
            "global_timestamp_audit",
        }
        assert set(data.keys()) == expected_datasets

    def test_empty_snapshot_structure_and_empty_arrays(self, empty_snapshot: AnalyticsDashboardSnapshot):
        doc = AnalyticsJsonExporter.export_to_dict(empty_snapshot)
        data = doc["data"]

        # Collections are empty lists, not null or missing
        assert data["daily_velocity"] == []
        assert data["day_of_week_distribution"] == []
        assert data["sessions_detail"] == []
        assert data["failure_hotspots"] == []
        assert data["course_catalog"] == []
        assert data["course_activity"] == []
        assert data["collection_distribution"] == []
        assert data["timestamp_anomalies"] == []
        assert data["global_timestamp_audit"]["anomalies"] == []

        # Single objects exist with empty/zero metrics
        assert isinstance(data["kpi_summary"], dict)
        assert data["kpi_summary"]["total_courses"] == 0
        assert isinstance(data["session_summary_metrics"], dict)
        assert data["session_summary_metrics"]["total_sessions"] == 0


# =============================================================================
# B. Type and Null Preservation Tests
# =============================================================================

class TestJsonTypeAndNullPreservation:
    """Verify strict type fidelity: None -> null, "" -> "", booleans, numbers, Unicode."""

    def test_null_vs_empty_string_differentiation(self, populated_snapshot: AnalyticsDashboardSnapshot):
        json_str = AnalyticsJsonExporter.export_to_json(populated_snapshot)
        parsed = json.loads(json_str)
        sessions = parsed["data"]["sessions_detail"]

        # Session 1: completed, non-null
        assert sessions[0]["completed_at_str"] == "2026-11-26 10:05:30"
        assert sessions[0]["duration_seconds"] == 330.0

        # Session 2: stopped, strictly null (not empty string, not \N)
        assert sessions[1]["completed_at_str"] is None
        assert sessions[1]["duration_seconds"] is None

        catalog = parsed["data"]["course_catalog"]
        # Item 1: non-empty strings
        assert catalog[0]["tags"] == "python, programming"
        assert catalog[0]["notes"] == "Excellent course"
        # Item 2: explicit empty strings (not null, not absent)
        assert catalog[1]["tags"] == ""
        assert catalog[1]["notes"] == ""
        assert catalog[1]["first_opened_at"] == ""

    def test_numeric_types_preserved_without_string_conversion(self, populated_snapshot: AnalyticsDashboardSnapshot):
        doc = AnalyticsJsonExporter.export_to_dict(populated_snapshot)
        kpi = doc["data"]["kpi_summary"]

        assert isinstance(kpi["total_courses"], int)
        assert not isinstance(kpi["total_courses"], bool)
        assert isinstance(kpi["dispatch_rate"], float)

        sess = doc["data"]["sessions_detail"][0]
        assert isinstance(sess["session_id"], int)
        assert isinstance(sess["duration_seconds"], float)
        assert isinstance(sess["delay_seconds"], float)

    def test_booleans_remain_json_booleans(self, populated_snapshot: AnalyticsDashboardSnapshot):
        json_str = AnalyticsJsonExporter.export_to_json(populated_snapshot)
        parsed = json.loads(json_str)

        catalog = parsed["data"]["course_catalog"]
        assert catalog[0]["is_favorite"] is True
        assert catalog[1]["is_favorite"] is False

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

        target = tmp_path / "unicode_export.json"
        AnalyticsJsonExporter.export_file(snap, target)

        raw_bytes = target.read_bytes()
        # Verify no BOM at start of JSON
        assert not raw_bytes.startswith(b"\xef\xbb\xbf"), "JSON files should not have UTF-8 BOM"

        raw_text = raw_bytes.decode("utf-8")
        assert "python-курс-🐍" in raw_text
        assert "Питон, 日本語, 🐍🚀" in raw_text
        assert "Crème brûlée & Café" in raw_text

        parsed = json.loads(raw_text)
        assert parsed["data"]["course_catalog"][0]["course_slug"] == "python-курс-🐍"
        assert parsed["data"]["course_catalog"][0]["tags"] == "Питон, 日本語, 🐍🚀"

    def test_non_finite_floating_point_values_rejected(self):
        """NaN, +Infinity, and -Infinity must be strictly rejected per JSON RFC 8259."""
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        ctx = AnalyticsContext(snapshot_utc=now, reporting_tz=ZoneInfo("UTC"))

        # Snapshot with NaN in session_metrics.avg_duration_seconds
        nan_metrics = SessionSummaryMetrics(
            total_sessions=1,
            completed_sessions=1,
            stopped_sessions=0,
            interrupted_sessions=0,
            in_progress_sessions=0,
            other_sessions=0,
            avg_duration_seconds=float("nan"),
            avg_configured_batch_size=10.0,
            avg_actual_attempted=10.0,
            total_requested=10,
            total_launched=10,
            total_failed=0,
            total_skipped=0,
        )
        snap_nan = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(1, 1, 0, 0, 1, 0, 0, 0, 0, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=nan_metrics,
            sessions=(),
            failure_hotspots=(),
            course_catalog=(),
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=GlobalTimestampAuditResult(0, 0, 0, 0, []),
        )

        with pytest.raises(ValueError, match="Non-finite floating-point value"):
            AnalyticsJsonExporter.export_to_dict(snap_nan)

        # Snapshot with Infinity in duration
        inf_sessions = (
            SessionDetailItem(
                session_id=1,
                session_type="batch",
                status="completed",
                started_at_str="2026-11-26 10:00:00",
                completed_at_str="2026-11-26 10:05:00",
                duration_seconds=float("inf"),
                total_requested=10,
                total_launched=10,
                total_failed=0,
                total_skipped=0,
                batch_size=10,
                delay_seconds=1.0,
            ),
        )
        snap_inf = AnalyticsDashboardSnapshot(
            context=ctx,
            kpi=KpiSummary(1, 1, 0, 0, 1, 0, 0, 0, 0, 100.0),
            daily_velocity=(),
            day_of_week=(),
            session_metrics=SessionSummaryMetrics(0, 0, 0, 0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0),
            sessions=inf_sessions,
            failure_hotspots=(),
            course_catalog=(),
            course_activity=(),
            collection_distribution=(),
            anomaly_audit=GlobalTimestampAuditResult(0, 0, 0, 0, []),
        )

        with pytest.raises(ValueError, match="Non-finite floating-point value"):
            AnalyticsJsonExporter.export_to_dict(snap_inf)

    def test_anomaly_raw_value_heterogeneous_types(self, populated_snapshot: AnalyticsDashboardSnapshot):
        """Anomaly raw_value preserves exact type: string, int, bool, null."""
        doc = AnalyticsJsonExporter.export_to_dict(populated_snapshot)
        anomalies = doc["data"]["timestamp_anomalies"]

        assert len(anomalies) == 4
        assert anomalies[0]["raw_value"] == "2026-02-31 99:99:99"
        assert isinstance(anomalies[0]["raw_value"], str)

        assert anomalies[1]["raw_value"] == -999999999
        assert isinstance(anomalies[1]["raw_value"], int)

        assert anomalies[2]["raw_value"] is True
        assert isinstance(anomalies[2]["raw_value"], bool)

        assert anomalies[3]["raw_value"] is None


# =============================================================================
# C. Deterministic Serialization Tests
# =============================================================================

class TestJsonDeterminism:
    """Verify byte-for-byte reproducibility across runs and stable ordering."""

    def test_byte_for_byte_reproducibility(self, populated_snapshot: AnalyticsDashboardSnapshot):
        bytes1 = AnalyticsJsonExporter.export_to_bytes(populated_snapshot)
        time.sleep(0.05)  # Temporal delay
        bytes2 = AnalyticsJsonExporter.export_to_bytes(populated_snapshot)

        hash1 = hashlib.sha256(bytes1).hexdigest().upper()
        hash2 = hashlib.sha256(bytes2).hexdigest().upper()

        assert hash1 == hash2, f"Repeated export produced different bytes!\nhash1: {hash1}\nhash2: {hash2}"

    def test_final_newline_present(self, populated_snapshot: AnalyticsDashboardSnapshot):
        json_text = AnalyticsJsonExporter.export_to_json(populated_snapshot)
        assert json_text.endswith("\n")
        assert not json_text.endswith("\n\n")

    def test_valid_json_parses_with_standard_library(self, populated_snapshot: AnalyticsDashboardSnapshot):
        json_bytes = AnalyticsJsonExporter.export_to_bytes(populated_snapshot)
        parsed = json.loads(json_bytes.decode("utf-8"))
        assert parsed["schema_version"] == "1.0.0"

    def test_dataset_arrays_preserve_source_order(self, populated_snapshot: AnalyticsDashboardSnapshot):
        doc = AnalyticsJsonExporter.export_to_dict(populated_snapshot)

        daily = [it["date_str"] for it in doc["data"]["daily_velocity"]]
        assert daily == ["2026-11-25", "2026-11-26"]

        dow = [it["day_index"] for it in doc["data"]["day_of_week_distribution"]]
        assert dow == [0, 1, 2, 3, 4, 5, 6]

        sessions = [it["session_id"] for it in doc["data"]["sessions_detail"]]
        assert sessions == [101, 102]


# =============================================================================
# D. Filesystem Safety & Atomic Publication Tests
# =============================================================================

class TestJsonFilesystemSafety:
    """Verify atomic output, overwrite protection, race safety, and rollback."""

    def test_export_file_creates_new_json_target(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "analytics.json"
        result = AnalyticsJsonExporter.export_file(populated_snapshot, target)

        assert result == target
        assert target.exists()
        assert target.stat().st_size > 0

    def test_export_package_alias_works_identically(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "export_alias.json"
        result = AnalyticsJsonExporter.export_package(populated_snapshot, target)

        assert result == target
        assert target.exists()

    def test_auto_append_json_extension(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "no_ext_target"
        result = AnalyticsJsonExporter.export_file(populated_snapshot, target)

        assert result.suffix == ".json"
        assert result.exists()

    def test_missing_parent_directory_created(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "deep" / "nested" / "dir" / "export.json"
        assert not target.parent.exists()

        result = AnalyticsJsonExporter.export_file(populated_snapshot, target)
        assert result.exists()

    def test_overwrite_false_raises_file_exists_error(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "existing.json"
        target.write_bytes(b'{"existing": true}')

        with pytest.raises(FileExistsError, match="already exists"):
            AnalyticsJsonExporter.export_file(populated_snapshot, target, overwrite=False)

        # Existing content must be preserved
        assert target.read_bytes() == b'{"existing": true}'

    def test_overwrite_true_replaces_atomically(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "replace.json"
        target.write_bytes(b'{"old_data": true}')

        result = AnalyticsJsonExporter.export_file(populated_snapshot, target, overwrite=True)
        assert result == target
        assert target.read_bytes() != b'{"old_data": true}'
        parsed = json.loads(target.read_text(encoding="utf-8"))
        assert parsed["schema_version"] == "1.0.0"

    def test_race_safe_no_overwrite_atomicity(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        """
        Simulate a TOCTOU race: target is created right before atomic publication.
        The exporter must raise FileExistsError and must NOT clobber the competing file.
        """
        target = tmp_path / "race_target.json"
        assert not target.exists()

        original_publish = AnalyticsJsonExporter._publish_atomic

        def simulated_racing_publish(temp_path: Path, dest_target: Path, overwrite: bool):
            # A competing process writes right before rename
            dest_target.write_bytes(b'{"competing_payload": 123}')
            return original_publish(temp_path, dest_target, overwrite=overwrite)

        with patch.object(AnalyticsJsonExporter, "_publish_atomic", side_effect=simulated_racing_publish):
            with pytest.raises(FileExistsError):
                AnalyticsJsonExporter.export_file(populated_snapshot, target, overwrite=False)

        # Competing content is intact
        assert target.read_bytes() == b'{"competing_payload": 123}'
        # Temp file cleaned up
        assert len(list(tmp_path.glob("*.tmp_*"))) == 0

    def test_temporary_file_cleaned_up_on_serialization_failure(
        self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot
    ):
        target = tmp_path / "fail_export.json"

        with patch.object(
            AnalyticsJsonExporter,
            "_serialize_course_catalog",
            side_effect=RuntimeError("Simulated serializer failure"),
        ):
            with pytest.raises(RuntimeError, match="Simulated serializer failure"):
                AnalyticsJsonExporter.export_file(populated_snapshot, target)

        assert not target.exists()
        assert len(list(tmp_path.glob("*.tmp_*"))) == 0

    def test_none_snapshot_raises_value_error(self, tmp_path: Path):
        with pytest.raises(ValueError, match="cannot be None"):
            AnalyticsJsonExporter.export_file(None, tmp_path / "none.json")


# =============================================================================
# E. Data Isolation & Baseline Integrity Tests
# =============================================================================

class TestJsonDataIsolation:
    """Verify zero database access, zero snapshot mutation, and production safety."""

    def test_snapshot_not_mutated(self, populated_snapshot: AnalyticsDashboardSnapshot):
        before_hash = hashlib.sha256(repr(populated_snapshot).encode("utf-8")).hexdigest()
        AnalyticsJsonExporter.export_to_dict(populated_snapshot)
        after_hash = hashlib.sha256(repr(populated_snapshot).encode("utf-8")).hexdigest()

        assert before_hash == after_hash, "Snapshot was mutated during JSON export!"

    def test_zero_database_access(self, populated_snapshot: AnalyticsDashboardSnapshot):
        with patch("sqlite3.connect") as mock_connect:
            AnalyticsJsonExporter.export_to_dict(populated_snapshot)
            assert not mock_connect.called, "Database connection attempted during JSON export!"

    def test_production_database_isolation(self, tmp_path: Path, populated_snapshot: AnalyticsDashboardSnapshot):
        with open(PROD_DB_PATH, "rb") as f:
            pre_hash = hashlib.sha256(f.read()).hexdigest().upper()
        assert pre_hash == PROD_DB_HASH, "Production database was modified before test!"

        target = tmp_path / "prod_iso_test.json"
        AnalyticsJsonExporter.export_file(populated_snapshot, target)

        with open(PROD_DB_PATH, "rb") as f:
            post_hash = hashlib.sha256(f.read()).hexdigest().upper()
        assert post_hash == PROD_DB_HASH, "Production database was modified during JSON export!"
