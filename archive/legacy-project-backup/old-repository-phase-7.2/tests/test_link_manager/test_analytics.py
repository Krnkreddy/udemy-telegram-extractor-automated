"""
tests/test_link_manager/test_analytics.py — Comprehensive Test Suite for AnalyticsService
========================================================================================

Verifies Milestone 1 of Phase 5 Analytics Service (LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md v1.11.7).

Strict safety requirements:
- Every test uses an isolated temporary SQLite database.
- Zero reads or writes against the default production database path.
- Verifies read-only connection enforcement, retry allowlist, 11-column anomaly audit,
  strict timestamp grammar, integer microsecond precision, and partition invariants.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Generator
import pytest

from udemy_link_manager.services.analytics_service import (
    AnalyticsDatabaseError,
    AnalyticsService,
    DatabaseBusyTimeoutError,
    DatabasePermissionsError,
    ErrorTier,
    EventCategory,
    EventPartitionCounts,
    INT64_MIN,
    STRICT_TIMESTAMP_REGEX,
    TimestampCategory,
    classify_event,
    classify_sqlite_error,
    compute_candidate_bounds,
    dt_to_utc_epoch_us,
    iso_to_utc_epoch_us,
    normalize_to_utc,
    utc_us_scalar,
)


@pytest.fixture
def temp_db_path(tmp_path: Path) -> Generator[Path, None, None]:
    """Create an isolated temporary SQLite database with Schema Version 2 tables."""
    db_file = tmp_path / "test_opened_links.sqlite3"
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()

    # Create all 7 tables in Schema Version 2
    cur.executescript("""
        CREATE TABLE schema_meta (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );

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

        CREATE TABLE opening_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_type TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            heartbeat_at TEXT,
            batch_size INTEGER NOT NULL,
            total_requested INTEGER NOT NULL DEFAULT 0,
            total_launched INTEGER NOT NULL DEFAULT 0,
            total_failed INTEGER NOT NULL DEFAULT 0,
            total_skipped INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE collections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            color TEXT NOT NULL DEFAULT '#3498db',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE collection_items (
            collection_id INTEGER NOT NULL,
            canonical_url TEXT NOT NULL,
            added_at TEXT NOT NULL,
            PRIMARY KEY (collection_id, canonical_url)
        );

        CREATE TABLE app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        -- Initialize schema version
        INSERT INTO schema_meta (version, applied_at)
        VALUES (2, '2026-11-20T10:00:00.000000+00:00');
    """)
    conn.commit()
    conn.close()

    yield db_file


# =====================================================================
# 1. Strict Timestamp Grammar & Parsing Tests (§4.2)
# =====================================================================

class TestTimestampGrammar:
    """Verifies strict lexical acceptance, semantic calendar checks, and rejections."""

    def test_canonical_formats_accepted(self):
        """Asserts 25-char and 32-char canonical UTC timestamps pass with VALID_CANONICAL."""
        # 25-character canonical
        ts_25 = "2026-11-25T10:30:00+00:00"
        dt, cat, reason = normalize_to_utc(ts_25)
        assert cat == TimestampCategory.VALID_CANONICAL
        assert dt == datetime(2026, 11, 25, 10, 30, 0, tzinfo=timezone.utc)
        assert reason is None

        # 32-character canonical with microseconds
        ts_32 = "2026-11-25T10:30:00.123456+00:00"
        dt32, cat32, reason32 = normalize_to_utc(ts_32)
        assert cat32 == TimestampCategory.VALID_CANONICAL
        assert dt32 == datetime(2026, 11, 25, 10, 30, 0, 123456, tzinfo=timezone.utc)
        assert reason32 is None

    def test_whitespace_and_control_chars_rejected(self):
        """Leading/trailing whitespace, tabs, and newlines must be rejected as INVALID_TIMESTAMP."""
        invalid_cases = [
            " 2026-11-25T10:00:00+00:00",
            "2026-11-25T10:00:00+00:00 ",
            "2026-11-25T10:00:00+00:00\n",
            "2026-11-25T10:00:00+00:00\r\n",
            "\t2026-11-25T10:00:00+00:00",
            "2026-11-25T10:00:00\x00+00:00",
        ]
        for ts in invalid_cases:
            dt, cat, _ = normalize_to_utc(ts)
            assert dt is None
            assert cat == TimestampCategory.INVALID_TIMESTAMP

    def test_null_empty_and_non_string_rejection(self):
        """NULL, empty string, and non-string types must evaluate to INVALID_TIMESTAMP."""
        cases = [None, "", 123456789, 123.456, ["2026-11-25"], {"ts": "2026-11-25"}]
        for val in cases:
            dt, cat, _ = normalize_to_utc(val)
            assert dt is None
            assert cat == TimestampCategory.INVALID_TIMESTAMP

    def test_semantic_calendar_invalids_rejected(self):
        """Impossible calendar dates matching regex syntax must fail semantic validation."""
        calendar_invalids = [
            "2026-02-30T10:00:00+00:00",  # Feb 30 does not exist
            "2026-04-31T10:00:00+00:00",  # April has 30 days
            "2025-02-29T10:00:00+00:00",  # 2025 is not a leap year
            "2026-11-25T24:00:00+00:00",  # Hour 24 invalid (00-23)
            "2026-11-25T10:60:00+00:00",  # Minute 60 invalid
            "2026-11-25T10:00:60+00:00",  # Leap second :60 rejected
        ]
        for ts in calendar_invalids:
            dt, cat, _ = normalize_to_utc(ts)
            assert dt is None
            assert cat == TimestampCategory.INVALID_TIMESTAMP

    def test_space_and_foreign_offsets_normalized(self):
        """Space delimiters and foreign offsets must normalize to exact UTC instant."""
        # Space delimiter (tolerated non-canonical)
        ts_space = "2026-11-25 10:00:00+00:00"
        dt, cat, _ = normalize_to_utc(ts_space)
        assert cat == TimestampCategory.VALID_NONCANONICAL_OFFSET
        assert dt == datetime(2026, 11, 25, 10, 0, 0, tzinfo=timezone.utc)

        # Z indicator
        ts_z = "2026-11-25T10:00:00Z"
        dt_z, cat_z, _ = normalize_to_utc(ts_z)
        assert cat_z == TimestampCategory.VALID_NONCANONICAL_OFFSET
        assert dt_z == datetime(2026, 11, 25, 10, 0, 0, tzinfo=timezone.utc)

        # Foreign positive offset (+05:30 -> subtract 5h30m)
        ts_ist = "2026-11-25T15:30:00+05:30"
        dt_ist, cat_ist, _ = normalize_to_utc(ts_ist)
        assert cat_ist == TimestampCategory.VALID_NONCANONICAL_OFFSET
        assert dt_ist == datetime(2026, 11, 25, 10, 0, 0, tzinfo=timezone.utc)

        # Foreign negative offset (-05:00 -> add 5h)
        ts_est = "2026-11-25T05:00:00-05:00"
        dt_est, cat_est, _ = normalize_to_utc(ts_est)
        assert cat_est == TimestampCategory.VALID_NONCANONICAL_OFFSET
        assert dt_est == datetime(2026, 11, 25, 10, 0, 0, tzinfo=timezone.utc)

    def test_host_independent_naive_timestamp_normalization(self):
        """Naive timestamp missing offset must attach UTC without host OS timezone shift."""
        ts_naive = "2026-11-25T12:00:00"
        dt, cat, _ = normalize_to_utc(ts_naive)
        assert cat == TimestampCategory.VALID_NAIVE_ASSUMED_UTC
        assert dt == datetime(2026, 11, 25, 12, 0, 0, tzinfo=timezone.utc)
        assert dt.tzinfo == timezone.utc

    def test_future_skew_detection(self):
        """Timestamps exceeding snapshot_now by > 60 seconds are categorized as FUTURE_SKEW."""
        snap = datetime(2026, 11, 25, 12, 0, 0, tzinfo=timezone.utc)

        # Within tolerance (45s future) -> NOT future skew
        ts_ok = "2026-11-25T12:00:45+00:00"
        dt_ok, cat_ok, _ = normalize_to_utc(ts_ok, snapshot_now=snap)
        assert cat_ok == TimestampCategory.VALID_CANONICAL
        assert dt_ok is not None

        # Exceeds threshold (61s future) -> FUTURE_SKEW
        ts_future = "2026-11-25T12:01:01+00:00"
        dt_fut, cat_fut, reason = normalize_to_utc(ts_future, snapshot_now=snap)
        assert cat_fut == TimestampCategory.FUTURE_SKEW
        assert dt_fut == datetime(2026, 11, 25, 12, 1, 1, tzinfo=timezone.utc)
        assert "Future timestamp skew" in reason


# =====================================================================
# 2. Integer Microsecond Arithmetic Tests (§4.6)
# =====================================================================

class TestIntegerMicroseconds:
    """Verifies pure integer microsecond conversion and scalar function behavior."""

    def test_exact_microsecond_arithmetic(self):
        """Microsecond precision must be exact without float conversion error."""
        dt = datetime(2026, 11, 25, 12, 0, 0, 123456, tzinfo=timezone.utc)
        us = dt_to_utc_epoch_us(dt)
        expected_sec = int(dt.timestamp())
        assert us == (expected_sec * 1_000_000 + 123456)

        # Roundtrip via iso_to_utc_epoch_us
        iso_str = "2026-11-25T12:00:00.123456+00:00"
        assert iso_to_utc_epoch_us(iso_str) == us

    def test_pre_epoch_microsecond_conversion(self):
        """Pre-epoch timestamps (before 1970) must convert to negative integer microseconds."""
        dt_1969 = datetime(1969, 12, 31, 23, 59, 59, 500000, tzinfo=timezone.utc)
        us = dt_to_utc_epoch_us(dt_1969)
        assert us == -500000  # Exactly 0.5s before epoch

    def test_utc_us_scalar_callback(self):
        """SQLite callback utc_us_scalar returns exact us for canonical and INT64_MIN for invalid."""
        assert utc_us_scalar("2026-11-25T10:00:00.000000+00:00") > 0
        assert utc_us_scalar(None) == INT64_MIN
        assert utc_us_scalar("") == INT64_MIN
        assert utc_us_scalar("INVALID_STRING") == INT64_MIN
        # Non-canonical format returns INT64_MIN to avoid premature SQL sorting
        assert utc_us_scalar("2026-11-25 10:00:00+00:00") == INT64_MIN


# =====================================================================
# 3. Candidate Retrieval Boundary Completeness (§4.5.1)
# =====================================================================

class TestCandidateRetrieval:
    """Verifies candidate date-prefix bounds computation across extreme offsets."""

    def test_candidate_bounds_margin(self):
        """Asserts compute_candidate_bounds provides +/- 24h margin with inclusive/exclusive bounds."""
        start = datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 5, 20, 12, 0, 0, tzinfo=timezone.utc)

        cand_start, cand_end = compute_candidate_bounds(start, end)
        # start - 24h -> 2026-05-09
        assert cand_start == "2026-05-09"
        # (end + 24h).date() + 1 day -> 2026-05-21 + 1 day -> 2026-05-22
        assert cand_end == "2026-05-22"


# =====================================================================
# 4. Sequential Event Classification & Partition Invariant (§3.3)
# =====================================================================

class TestEventClassification:
    """Verifies sequential decision tree and strict partition invariant."""

    def test_exhaustive_precedence_rules(self):
        """Verifies each rule in the precedence hierarchy."""
        # Rule 1: legacy_summary takes precedence over all statuses
        assert classify_event("legacy_summary", "launch_requested") == EventCategory.LEGACY
        assert classify_event("legacy_summary", "launch_failed") == EventCategory.LEGACY
        assert classify_event("legacy_summary", None) == EventCategory.LEGACY

        # Rule 2: NULL fields are anomalies
        assert classify_event(None, "launch_requested") == EventCategory.ANOMALY
        assert classify_event("initial_batch", None) == EventCategory.ANOMALY
        assert classify_event(None, None) == EventCategory.ANOMALY

        # Rule 3: Unknown status or unknown event type
        assert classify_event("initial_batch", "pending") == EventCategory.ANOMALY
        assert classify_event("unknown_type", "launch_requested") == EventCategory.ANOMALY

        # Rule 4: Skipped
        assert classify_event("initial_batch", "skipped") == EventCategory.SKIPPED

        # Rule 5: Launch requested
        assert classify_event("initial_batch", "launch_requested") == EventCategory.REQUESTS
        assert classify_event("manual_single", "launch_requested") == EventCategory.REQUESTS

        # Rule 6: Launch failed
        assert classify_event("initial_batch", "launch_failed") == EventCategory.FAILURES
        assert classify_event("retry_failed", "launch_failed") == EventCategory.FAILURES

    def test_event_partition_invariant_dataclass(self):
        """Asserts EventPartitionCounts verifies total == sum of parts."""
        valid = EventPartitionCounts(
            total_events=100,
            requests_count=70,
            failures_count=15,
            legacy_count=10,
            skipped_status_count=3,
            anomaly_count=2,
        )
        assert valid.total_events == 100

        with pytest.raises(ValueError, match="Event partition invariant violation"):
            EventPartitionCounts(
                total_events=100,
                requests_count=70,
                failures_count=15,
                legacy_count=10,
                skipped_status_count=3,
                anomaly_count=1,  # Sum is 99 != 100
            )


# =====================================================================
# 5. Read-Only Enforcement & SQLite Concurrency Policy (§2.2, §2.3)
# =====================================================================

class TestReadOnlyAndConcurrencyPolicy:
    """Verifies read-only connection enforcement and SQLite error classification."""

    def test_write_attempts_raise_operational_error(self, temp_db_path: Path):
        """Asserts that attempting INSERT/UPDATE/DELETE on AnalyticsService raises OperationalError."""
        service = AnalyticsService(temp_db_path)
        with service.get_read_only_connection() as conn:
            with pytest.raises(sqlite3.OperationalError):
                conn.execute(
                    "INSERT INTO opened_links (original_url, canonical_url, course_slug, opening_status, first_opened_at, last_opened_at) VALUES ('u', 'c', 's', 'opened', 't', 't');"
                )

    def test_sqlite_busy_retry_allowlist_classification(self, temp_db_path: Path):
        """Asserts only codes in (5, 261, 517, 773) qualify as retryable."""
        # Mock exceptions with sqlite_errorcode
        class MockSqliteError(sqlite3.OperationalError):
            def __init__(self, code: int):
                super().__init__(f"Error code {code}")
                self.sqlite_errorcode = code

        # 4 allowlisted codes
        for code in (5, 261, 517, 773):
            tier, retryable, _ = classify_sqlite_error(MockSqliteError(code), temp_db_path)
            assert tier == ErrorTier.TIER_1_TRANSIENT_BUSY
            assert retryable is True

        # Unlisted synthetic BUSY code 1029 (primary 5, subtype 4) -> NOT retryable
        tier_1029, retryable_1029, _ = classify_sqlite_error(MockSqliteError(1029), temp_db_path)
        assert tier_1029 == ErrorTier.TIER_1_TRANSIENT_BUSY
        assert retryable_1029 is False

        # Statement lock (6, 262, 518) -> Tier 3B, NOT retryable
        for code in (6, 262, 518):
            tier, retryable, _ = classify_sqlite_error(MockSqliteError(code), temp_db_path)
            assert tier == ErrorTier.TIER_3B_STATEMENT_LOCK
            assert retryable is False

        # Generic CANTOPEN (14) and PROTOCOL (15) -> Tier 2, NOT retryable
        for code in (14, 15, 1294):
            tier, retryable, _ = classify_sqlite_error(MockSqliteError(code), temp_db_path)
            assert tier == ErrorTier.TIER_2_WAL_PROTOCOL_NON_RETRYABLE
            assert retryable is False

        # Missing DB file (270) -> Tier 4, NOT retryable
        tier_270, retryable_270, _ = classify_sqlite_error(MockSqliteError(270), temp_db_path)
        assert tier_270 == ErrorTier.TIER_4_MISSING_DB
        assert retryable_270 is False

        # Read-only permissions (1544, 520, 526, 782) -> Tier 3A, NOT retryable
        for code in (1544, 520, 526, 782):
            tier, retryable, _ = classify_sqlite_error(MockSqliteError(code), temp_db_path)
            assert tier == ErrorTier.TIER_3A_READONLY_PERMISSIONS
            assert retryable is False


# =====================================================================
# 6. Analytics Query Engine Tests with Synthetic Data
# =====================================================================

class TestAnalyticsQueries:
    """Verifies KPI summary, velocity, hotspots, sessions, and anomaly audits on temp db."""

    def test_kpi_summary_and_partition_invariant(self, temp_db_path: Path):
        """Verifies KPI summary calculation and event partition invariant."""
        # Insert synthetic data using direct writer connection
        conn = sqlite3.connect(temp_db_path)
        cur = conn.cursor()

        # Insert opened_links
        cur.executescript("""
            INSERT INTO opened_links (id, original_url, canonical_url, course_slug, opening_status, open_count, first_opened_at, last_opened_at, is_favorite)
            VALUES 
                (1, 'http://u1', 'http://c1', 'course-1', 'opened', 1, '2026-11-20T10:00:00+00:00', '2026-11-20T10:00:00+00:00', 1),
                (2, 'http://u2', 'http://c2', 'course-2', 'opened', 2, '2026-11-21T10:00:00+00:00', '2026-11-22T10:00:00+00:00', 0),
                (3, 'http://u3', 'http://c3', 'course-3', 'unopened', 0, '', '', 0);

            INSERT INTO url_opening_events (session_id, canonical_url, original_url, opened_at, event_type, status)
            VALUES
                (1, 'http://c1', 'http://u1', '2026-11-20T10:00:00.000000+00:00', 'initial_batch', 'launch_requested'),
                (1, 'http://c2', 'http://u2', '2026-11-20T10:01:00.000000+00:00', 'initial_batch', 'launch_failed'),
                (1, 'http://c3', 'http://u3', '2026-11-20T10:02:00.000000+00:00', 'initial_batch', 'skipped'),
                (NULL, 'http://c1', 'http://u1', '2026-11-20T10:03:00.000000+00:00', 'legacy_summary', 'launch_requested'),
                (NULL, 'http://c2', 'http://u2', '2026-11-20T10:04:00.000000+00:00', 'corrupted_type', 'unknown_status');
        """)
        conn.commit()
        conn.close()

        service = AnalyticsService(temp_db_path)
        kpi = service.get_kpi_summary()

        assert kpi.total_courses == 3
        assert kpi.opened_courses == 2
        assert kpi.unopened_courses == 1
        assert kpi.starred_courses == 1

        # Check event partition
        assert kpi.launch_requests == 1
        assert kpi.failed_launches == 1
        assert kpi.legacy_count == 1
        assert kpi.skipped_count == 1
        assert kpi.anomaly_count == 1
        # Invariant: 1 + 1 + 1 + 1 + 1 == 5
        assert (kpi.launch_requests + kpi.failed_launches + kpi.legacy_count + kpi.skipped_count + kpi.anomaly_count) == 5
        assert kpi.dispatch_rate == 50.0  # 1 / (1 + 1) * 100%

    def test_daily_velocity_aggregation(self, temp_db_path: Path):
        """Verifies daily launch velocity groups by local calendar date and excludes legacy/anomalies."""
        conn = sqlite3.connect(temp_db_path)
        cur = conn.cursor()
        cur.executescript("""
            INSERT INTO url_opening_events (session_id, canonical_url, original_url, opened_at, event_type, status)
            VALUES
                (1, 'http://c1', 'http://u1', '2026-11-20T10:00:00.000000+00:00', 'initial_batch', 'launch_requested'),
                (1, 'http://c1', 'http://u1', '2026-11-20T11:00:00.000000+00:00', 'initial_batch', 'launch_requested'),
                (1, 'http://c2', 'http://u2', '2026-11-20T12:00:00.000000+00:00', 'initial_batch', 'launch_failed'),
                (1, 'http://c3', 'http://u3', '2026-11-21T09:00:00.000000+00:00', 'initial_batch', 'launch_requested'),
                (1, 'http://c4', 'http://u4', '2026-11-21T09:30:00.000000+00:00', 'legacy_summary', 'launch_requested');
        """)
        conn.commit()
        conn.close()

        service = AnalyticsService(temp_db_path)
        start = datetime(2026, 11, 20, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 11, 22, 0, 0, 0, tzinfo=timezone.utc)

        velocity = service.get_daily_velocity(start, end)
        assert len(velocity) == 2

        # Nov 20: 2 requests, 1 failure
        assert velocity[0].date_str == "2026-11-20"
        assert velocity[0].launch_requests == 2
        assert velocity[0].failed_launches == 1

        # Nov 21: 1 request (legacy excluded)
        assert velocity[1].date_str == "2026-11-21"
        assert velocity[1].launch_requests == 1
        assert velocity[1].failed_launches == 0

    def test_session_start_time_inclusion_and_duration(self, temp_db_path: Path):
        """Verifies session start-time inclusion and duration calculations."""
        conn = sqlite3.connect(temp_db_path)
        cur = conn.cursor()
        cur.executescript("""
            INSERT INTO opening_sessions (id, session_type, status, started_at, completed_at, batch_size, total_requested, total_launched, total_failed)
            VALUES
                -- Session 1: Completed, 120s duration, starts inside window
                (1, 'initial_batch', 'completed', '2026-11-20T10:00:00+00:00', '2026-11-20T10:02:00+00:00', 50, 50, 48, 2),
                -- Session 2: Interrupted (completed_at IS NULL), starts inside window
                (2, 'initial_batch', 'interrupted', '2026-11-20T11:00:00+00:00', NULL, 25, 25, 10, 0),
                -- Session 3: Starts BEFORE window, completes INSIDE window (must be excluded)
                (3, 'initial_batch', 'completed', '2026-11-19T23:55:00+00:00', '2026-11-20T00:10:00+00:00', 50, 50, 50, 0);
        """)
        conn.commit()
        conn.close()

        service = AnalyticsService(temp_db_path)
        start = datetime(2026, 11, 20, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 11, 21, 0, 0, 0, tzinfo=timezone.utc)

        metrics = service.get_session_metrics(start, end)
        assert metrics.total_sessions == 2  # Session 1 and 2 (Session 3 excluded by start-time rule)
        assert metrics.completed_sessions == 1
        assert metrics.interrupted_sessions == 1
        assert metrics.avg_duration_seconds == 120.0  # Only Session 1 duration evaluated
        assert metrics.avg_configured_batch_size == 37.5  # (50 + 25) / 2
        assert metrics.avg_actual_attempted == 30.0  # (50 + 10) / 2

    def test_failure_hotspots_deterministic_ordering_and_scope(self, temp_db_path: Path):
        """Verifies failure hotspots deterministic ordering and scope identity."""
        conn = sqlite3.connect(temp_db_path)
        cur = conn.cursor()
        cur.executescript("""
            INSERT INTO url_opening_events (id, session_id, canonical_url, original_url, opened_at, event_type, status, error_message)
            VALUES
                -- Course A: 2 failures, latest error 'Error A2' at 12:00
                (1, 1, 'http://course-a', 'http://course-a', '2026-11-20T10:00:00+00:00', 'initial_batch', 'launch_failed', 'Error A1'),
                (2, 1, 'http://course-a', 'http://course-a', '2026-11-20T12:00:00+00:00', 'initial_batch', 'launch_failed', 'Error A2'),
                -- Course B: 3 failures, latest error 'Error B3' at 11:00
                (3, 1, 'http://course-b', 'http://course-b', '2026-11-20T09:00:00+00:00', 'initial_batch', 'launch_failed', 'Error B1'),
                (4, 1, 'http://course-b', 'http://course-b', '2026-11-20T10:00:00+00:00', 'initial_batch', 'launch_failed', 'Error B2'),
                (5, 1, 'http://course-b', 'http://course-b', '2026-11-20T11:00:00+00:00', 'initial_batch', 'launch_failed', 'Error B3');
        """)
        conn.commit()
        conn.close()

        service = AnalyticsService(temp_db_path)
        start = datetime(2026, 11, 20, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 11, 21, 0, 0, 0, tzinfo=timezone.utc)

        items, total = service.get_failure_hotspots(start, end)
        assert total == 2
        # Course B ranks first (3 failures)
        assert items[0].canonical_url == "http://course-b"
        assert items[0].failure_count == 3
        assert items[0].latest_error_message == "Error B3"

        # Course A ranks second (2 failures)
        assert items[1].canonical_url == "http://course-a"
        assert items[1].failure_count == 2
        assert items[1].latest_error_message == "Error A2"

    def test_collection_distribution_distinct_courses(self, temp_db_path: Path):
        """Asserts COUNT(DISTINCT) eliminates double counting in collections."""
        conn = sqlite3.connect(temp_db_path)
        cur = conn.cursor()
        cur.executescript("""
            INSERT INTO collections (id, name, created_at, updated_at)
            VALUES (1, 'Python', '2026-11-20T10:00:00+00:00', '2026-11-20T10:00:00+00:00');

            INSERT INTO collection_items (collection_id, canonical_url, added_at)
            VALUES 
                (1, 'http://c1', '2026-11-20T10:00:00+00:00'),
                (1, 'http://c2', '2026-11-20T10:00:00+00:00');
        """)
        conn.commit()
        conn.close()

        service = AnalyticsService(temp_db_path)
        dist = service.get_collection_distribution()
        assert len(dist) == 1
        assert dist[0].collection_name == "Python"
        assert dist[0].course_count == 2

    def test_global_timestamp_anomaly_audit_across_11_columns(self, temp_db_path: Path):
        """Verifies 11-column multi-table anomaly audit and cross-field ordering checks."""
        conn = sqlite3.connect(temp_db_path)
        cur = conn.cursor()
        cur.executescript("""
            -- Insert unopened course with empty strings (legitimate VALID_UNOPENED)
            INSERT INTO opened_links (id, original_url, canonical_url, course_slug, opening_status, first_opened_at, last_opened_at)
            VALUES (1, 'http://u1', 'http://c1', 'slug-1', 'unopened', '', '');

            -- Insert opened course with inverted timestamps (last < first)
            INSERT INTO opened_links (id, original_url, canonical_url, course_slug, opening_status, first_opened_at, last_opened_at)
            VALUES (2, 'http://u2', 'http://c2', 'slug-2', 'opened', '2026-11-20T12:00:00+00:00', '2026-11-20T10:00:00+00:00');

            -- Insert session with completed_at < started_at
            INSERT INTO opening_sessions (id, session_type, status, started_at, completed_at, heartbeat_at, batch_size)
            VALUES (1, 'initial_batch', 'completed', '2026-11-20T12:00:00+00:00', '2026-11-20T11:00:00+00:00', NULL, 50);

            -- Insert collection with updated_at < created_at
            INSERT INTO collections (id, name, created_at, updated_at)
            VALUES (1, 'Data', '2026-11-20T12:00:00+00:00', '2026-11-20T10:00:00+00:00');
        """)
        conn.commit()
        conn.close()

        service = AnalyticsService(temp_db_path)
        audit = service.audit_global_timestamps()

        # Check that anomalies were flagged
        anomaly_codes = [a.anomaly_code for a in audit.anomalies]
        assert "LAST_OPENED_BEFORE_FIRST_OPENED" in anomaly_codes
        assert "COMPLETED_BEFORE_STARTED" in anomaly_codes
        assert "UPDATED_BEFORE_CREATED" in anomaly_codes

        # Check that unopened course with empty strings was NOT flagged as anomaly
        unopened_flags = [a for a in audit.anomalies if a.row_id == 1 and a.table_name == "opened_links"]
        assert len(unopened_flags) == 0

    def test_empty_database_edge_case(self, temp_db_path: Path):
        """Empty database tables must return clean zeroed aggregates without exceptions."""
        service = AnalyticsService(temp_db_path)
        start = datetime(2026, 11, 20, 0, 0, 0, tzinfo=timezone.utc)
        end = datetime(2026, 11, 21, 0, 0, 0, tzinfo=timezone.utc)

        kpi = service.get_kpi_summary()
        assert kpi.total_courses == 0
        assert kpi.dispatch_rate == 0.0

        velocity = service.get_daily_velocity(start, end)
        assert len(velocity) == 0

        sessions = service.get_session_metrics(start, end)
        assert sessions.total_sessions == 0
        assert sessions.avg_duration_seconds is None

        hotspots, total = service.get_failure_hotspots(start, end)
        assert len(hotspots) == 0
        assert total == 0


# =====================================================================
# Milestone 3.4: Session Lifecycle Service Classification Tests
# =====================================================================

class TestSessionLifecycleServiceClassification:
    """Verifies Milestone 3.4 canonical lifecycle classification in AnalyticsService."""

    START = datetime(2026, 11, 20, 0, 0, 0, tzinfo=timezone.utc)
    END = datetime(2026, 11, 21, 0, 0, 0, tzinfo=timezone.utc)

    def _insert_session(
        self,
        db_path: Path,
        session_id: int,
        status: Optional[str],
        started_at: str = "2026-11-20T10:00:00+00:00",
        completed_at: Optional[str] = "2026-11-20T10:02:00+00:00",
    ) -> None:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO opening_sessions (id, session_type, status, started_at, completed_at, batch_size, total_requested, total_launched, total_failed)
            VALUES (?, 'initial_batch', ?, ?, ?, 50, 50, 48, 2);
            """,
            (session_id, status, started_at, completed_at),
        )
        conn.commit()
        conn.close()

    def test_service_all_completed(self, temp_db_path: Path):
        """1. All sessions with status='completed' count strictly in completed_sessions."""
        for i in range(1, 4):
            self._insert_session(temp_db_path, i, "completed")
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 3
        assert m.completed_sessions == 3
        assert m.stopped_sessions == 0
        assert m.interrupted_sessions == 0
        assert m.in_progress_sessions == 0
        assert m.other_sessions == 0

    def test_service_all_stopped(self, temp_db_path: Path):
        """2. All sessions with status='stopped' count strictly in stopped_sessions."""
        for i in range(1, 4):
            self._insert_session(temp_db_path, i, "stopped")
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 3
        assert m.stopped_sessions == 3
        assert m.completed_sessions == 0
        assert m.interrupted_sessions == 0
        assert m.in_progress_sessions == 0
        assert m.other_sessions == 0

    def test_service_all_interrupted(self, temp_db_path: Path):
        """3. All sessions with status='interrupted' count strictly in interrupted_sessions."""
        for i in range(1, 4):
            self._insert_session(temp_db_path, i, "interrupted", completed_at=None)
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 3
        assert m.interrupted_sessions == 3
        assert m.completed_sessions == 0
        assert m.stopped_sessions == 0
        assert m.in_progress_sessions == 0
        assert m.other_sessions == 0

    def test_service_all_in_progress(self, temp_db_path: Path):
        """4. All sessions with status='in_progress' count strictly in in_progress_sessions (never interrupted)."""
        for i in range(1, 4):
            self._insert_session(temp_db_path, i, "in_progress", completed_at=None)
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 3
        assert m.in_progress_sessions == 3
        assert m.interrupted_sessions == 0
        assert m.completed_sessions == 0
        assert m.stopped_sessions == 0
        assert m.other_sessions == 0

    def test_service_mixed_canonical_statuses(self, temp_db_path: Path):
        """5. Mixed canonical statuses partition cleanly across the 4 canonical categories."""
        self._insert_session(temp_db_path, 1, "completed")
        self._insert_session(temp_db_path, 2, "stopped")
        self._insert_session(temp_db_path, 3, "interrupted", completed_at=None)
        self._insert_session(temp_db_path, 4, "in_progress", completed_at=None)
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 4
        assert m.completed_sessions == 1
        assert m.stopped_sessions == 1
        assert m.interrupted_sessions == 1
        assert m.in_progress_sessions == 1
        assert m.other_sessions == 0

    def test_service_unknown_status_with_non_null_completed_at(self, temp_db_path: Path):
        """6. Unknown status with non-null completed_at must count as other_sessions (NEVER completed)."""
        self._insert_session(temp_db_path, 1, "corrupted_custom_state", completed_at="2026-11-20T10:02:00+00:00")
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 1
        assert m.other_sessions == 1
        assert m.completed_sessions == 0
        assert m.interrupted_sessions == 0

    def test_service_unknown_status_with_null_completed_at(self, temp_db_path: Path):
        """7. Unknown status with null completed_at must count as other_sessions (NEVER interrupted)."""
        self._insert_session(temp_db_path, 1, "legacy_anomaly", completed_at=None)
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 1
        assert m.other_sessions == 1
        assert m.interrupted_sessions == 0
        assert m.completed_sessions == 0

    def test_service_null_status(self, temp_db_path: Path):
        """8. NULL status in SQLite row (e.g. from legacy or corrupted table) counts in other_sessions."""
        conn = sqlite3.connect(temp_db_path)
        cur = conn.cursor()
        # Drop strict NOT NULL constraint on temporary table to simulate legacy/corrupted record with NULL status
        cur.execute("DROP TABLE opening_sessions;")
        cur.execute(
            """
            CREATE TABLE opening_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                heartbeat_at TEXT,
                session_type TEXT NOT NULL,
                batch_size INTEGER NOT NULL,
                pid INTEGER,
                hostname TEXT,
                status TEXT,
                interrupted_reason TEXT,
                total_requested INTEGER DEFAULT 0,
                total_launched INTEGER DEFAULT 0,
                total_failed INTEGER DEFAULT 0,
                total_skipped INTEGER DEFAULT 0
            );
            """
        )
        cur.execute(
            """
            INSERT INTO opening_sessions (id, session_type, status, started_at, completed_at, batch_size, total_requested, total_launched, total_failed)
            VALUES (1, 'initial_batch', NULL, '2026-11-20T10:00:00+00:00', '2026-11-20T10:02:00+00:00', 50, 50, 48, 2);
            """
        )
        conn.commit()
        conn.close()

        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 1
        assert m.other_sessions == 1
        assert m.completed_sessions == 0

    def test_service_empty_status_string(self, temp_db_path: Path):
        """9. Empty string or whitespace status counts in other_sessions."""
        self._insert_session(temp_db_path, 1, "", completed_at=None)
        self._insert_session(temp_db_path, 2, "   ", completed_at="2026-11-20T10:02:00+00:00")
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 2
        assert m.other_sessions == 2

    def test_service_case_and_whitespace_normalization(self, temp_db_path: Path):
        """10. Status values with leading/trailing whitespace and mixed case normalize canonically."""
        self._insert_session(temp_db_path, 1, "  COMPLETED  ")
        self._insert_session(temp_db_path, 2, "  Stopped ")
        self._insert_session(temp_db_path, 3, " INTERRUPTED ", completed_at=None)
        self._insert_session(temp_db_path, 4, " In_Progress ", completed_at=None)
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 4
        assert m.completed_sessions == 1
        assert m.stopped_sessions == 1
        assert m.interrupted_sessions == 1
        assert m.in_progress_sessions == 1
        assert m.other_sessions == 0

    def test_service_lifecycle_invariant(self, temp_db_path: Path):
        """11. Lifecycle invariant: total_sessions == sum of all 5 canonical categories."""
        # Insert 12 diverse sessions
        statuses = [
            "completed", "completed", "completed", "completed",
            "stopped", "stopped",
            "interrupted", "interrupted",
            "in_progress",
            "unknown_1", "", "   "
        ]
        for i, st in enumerate(statuses, 1):
            self._insert_session(temp_db_path, i, st)
        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 12
        assert m.completed_sessions == 4
        assert m.stopped_sessions == 2
        assert m.interrupted_sessions == 2
        assert m.in_progress_sessions == 1
        assert m.other_sessions == 3
        # Exact mathematical invariant
        assert m.total_sessions == (
            m.completed_sessions
            + m.stopped_sessions
            + m.interrupted_sessions
            + m.in_progress_sessions
            + m.other_sessions
        )

    def test_service_reporting_window_behavior(self, temp_db_path: Path):
        """12. Start-time inclusion filter strictly respects window [start, end) across all statuses."""
        # Inside window: 10:00:00
        self._insert_session(temp_db_path, 1, "in_progress", started_at="2026-11-20T10:00:00+00:00", completed_at=None)
        # Inside window: 23:59:59
        self._insert_session(temp_db_path, 2, "completed", started_at="2026-11-20T23:59:59+00:00", completed_at="2026-11-21T00:02:00+00:00")
        # Before window: starts 2026-11-19, completes inside window (must be excluded)
        self._insert_session(temp_db_path, 3, "completed", started_at="2026-11-19T23:50:00+00:00", completed_at="2026-11-20T00:05:00+00:00")
        # After window: starts 2026-11-21T00:00:00 (exact upper bound, excluded by < end_utc)
        self._insert_session(temp_db_path, 4, "stopped", started_at="2026-11-21T00:00:00+00:00", completed_at="2026-11-21T00:05:00+00:00")

        service = AnalyticsService(temp_db_path)
        m = service.get_session_metrics(self.START, self.END)
        assert m.total_sessions == 2
        assert m.in_progress_sessions == 1
        assert m.completed_sessions == 1
        assert m.stopped_sessions == 0
