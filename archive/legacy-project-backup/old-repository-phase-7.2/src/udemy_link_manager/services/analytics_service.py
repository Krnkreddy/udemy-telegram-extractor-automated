"""
udemy_link_manager/services/analytics_service.py — Authoritative Analytics Query Service
========================================================================================

Authoritative read-only SQLite analytics query engine implementing Milestone 1 of the
Phase 5 Analytics Specification (LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md v1.11.7).

Responsibilities:
- Strictly read-only connection lifecycle via URI mode=ro and PRAGMA query_only = ON.
- SQLite 5-tier / 7-tier error classification and 4-value retry allowlist (5, 261, 517, 773).
- Strict timestamp parsing and normalization via STRICT_TIMESTAMP_REGEX.fullmatch().
- Pure integer 64-bit microsecond arithmetic (dt_to_utc_epoch_us / INT64_MIN).
- Exhaustive sequential event classification and partition invariant.
- Delimiter-agnostic date-prefix candidate retrieval (+/- 24h margin) and 6-step ordering.
- Multi-dimensional filtering, chronological latest-error selection, and start-time session inclusion.
- Multi-column streaming anomaly audit across all 11 Schema V2 timestamp columns in 7 tables.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, Generator, List, Optional, Sequence, Set, Tuple
from zoneinfo import ZoneInfo

from udemy_link_manager.services.link_normalizer import extract_course_slug


# =====================================================================
# 1. Error Classification, Tiers & Retry Allowlist (§2.2, §2.3)
# =====================================================================

class ErrorTier(str, Enum):
    """Authoritative SQLite WAL & concurrency failure classification tiers."""
    TIER_1_TRANSIENT_BUSY = "tier_1_transient_busy"
    TIER_2_WAL_PROTOCOL_NON_RETRYABLE = "tier_2_wal_protocol_non_retryable"
    TIER_3A_READONLY_PERMISSIONS = "tier_3a_readonly_permissions"
    TIER_3B_STATEMENT_LOCK = "tier_3b_statement_lock"
    TIER_4_MISSING_DB = "tier_4_missing_db"
    TIER_5_STORAGE_FULL = "tier_5_storage_full"
    TIER_6_HARDWARE_IO = "tier_6_hardware_io"
    TIER_7_CORRUPTION = "tier_7_corruption"
    UNCLASSIFIED = "unclassified"


# Authoritative exact 4-value operational retry allowlist (F-14, F-21, F-24):
# 5: SQLITE_BUSY (subtype 0)
# 261: SQLITE_BUSY_RECOVERY (subtype 1)
# 517: SQLITE_BUSY_SNAPSHOT (subtype 2)
# 773: SQLITE_BUSY_TIMEOUT (subtype 3)
RETRYABLE_RAW_CODES = frozenset({5, 261, 517, 773})


class AnalyticsDatabaseError(Exception):
    """Base exception for analytics database query failures."""
    def __init__(
        self,
        message: str,
        tier: ErrorTier = ErrorTier.UNCLASSIFIED,
        raw_code: Optional[int] = None,
        retryable: bool = False,
    ):
        super().__init__(message)
        self.tier = tier
        self.raw_code = raw_code
        self.retryable = retryable


class DatabaseBusyTimeoutError(AnalyticsDatabaseError):
    """Raised when transient lock contention persists beyond permitted retry."""


class DatabasePermissionsError(AnalyticsDatabaseError):
    """Raised when database directory or file permissions prevent required access."""


class DatabaseCorruptError(AnalyticsDatabaseError):
    """Raised when database file is corrupted or invalid format."""


class OperationCancelledError(Exception):
    """Raised when an in-flight analytical query or snapshot operation is cancelled by the user."""
    pass


def classify_sqlite_error(
    e: Exception,
    db_path: Path,
) -> Tuple[ErrorTier, bool, str]:
    """
    Classify a database exception according to the 9-step decision procedure (§2.3.2).
    Returns (tier, retryable, diagnostic_message).
    """
    # Step 2: Missing database file check
    try:
        if not db_path.is_file():
            return (
                ErrorTier.TIER_4_MISSING_DB,
                False,
                f"Database file not found at configured path: {db_path}",
            )
    except Exception:
        return (
            ErrorTier.TIER_4_MISSING_DB,
            False,
            f"Database file path inaccessible: {db_path}",
        )

    if isinstance(e, FileNotFoundError):
        return (
            ErrorTier.TIER_4_MISSING_DB,
            False,
            f"Database file not found at path: {db_path}",
        )

    if isinstance(e, PermissionError):
        return (
            ErrorTier.TIER_3A_READONLY_PERMISSIONS,
            False,
            f"Permission denied accessing database or directory: {e}",
        )

    # Step 3: Extract raw code, primary code, extended code, and subtype
    raw_code = getattr(e, "sqlite_errorcode", None)
    if raw_code is None:
        # Fallback inspection for Python sqlite3 without errorcode
        return (
            ErrorTier.UNCLASSIFIED,
            False,
            f"Database operation failed without sqlite_errorcode: {e}",
        )

    primary = raw_code & 0xFF
    extended = raw_code if raw_code > 255 else None
    subtype = raw_code >> 8

    # Step 4: Known extended result codes evaluation (F-22 Precedence)
    if raw_code == 270:  # SQLITE_CANTOPEN_NOTFOUND
        return (
            ErrorTier.TIER_4_MISSING_DB,
            False,
            "Database file not found at configured path (SQLITE_CANTOPEN_NOTFOUND [270]).",
        )

    if raw_code in (526, 782):  # SQLITE_CANTOPEN_ISDIR, SQLITE_CANTOPEN_FULLPATH
        return (
            ErrorTier.TIER_3A_READONLY_PERMISSIONS,
            False,
            f"Directory or path permission fault (code {raw_code}).",
        )

    if raw_code == 1294:  # SQLITE_CANTOPEN_DIRTYWAL
        return (
            ErrorTier.TIER_2_WAL_PROTOCOL_NON_RETRYABLE,
            False,
            "Unable to access database WAL or shared memory (SQLITE_CANTOPEN_DIRTYWAL [1294]).",
        )

    if raw_code in (1544, 520, 1288, 776, 1032):
        # SQLITE_READONLY_DIRECTORY, CANTLOCK, CANTINIT, ROLLBACK, DBMOVED
        return (
            ErrorTier.TIER_3A_READONLY_PERMISSIONS,
            False,
            f"Read-only filesystem or lock fault (SQLITE_READONLY extended code {raw_code}).",
        )

    if raw_code in (262, 518):  # SQLITE_LOCKED_SHAREDCACHE, SQLITE_LOCKED_VTAB
        return (
            ErrorTier.TIER_3B_STATEMENT_LOCK,
            False,
            f"Internal statement cursor or schema lock conflict (code {raw_code}).",
        )

    if primary == 10 or raw_code in (266, 522, 778, 1034, 5642, 4618, 4874, 5130, 5386, 8458):
        # SQLITE_IOERR family
        return (
            ErrorTier.TIER_6_HARDWARE_IO,
            False,
            f"Persistent storage I/O error encountered (code {raw_code}).",
        )

    if primary in (11, 26) or raw_code in (267, 523, 779, 282):
        # SQLITE_CORRUPT, SQLITE_NOTADB
        return (
            ErrorTier.TIER_7_CORRUPTION,
            False,
            f"Database integrity check failed: file corrupted or not a valid database (code {raw_code}).",
        )

    # Step 5: Generic CANTOPEN (14) or Generic PROTOCOL (15) fallback
    if raw_code in (14, 15):
        return (
            ErrorTier.TIER_2_WAL_PROTOCOL_NON_RETRYABLE,
            False,
            f"Generic SQLite open/protocol failure without lock evidence (code {raw_code}).",
        )

    # Step 6: Exact 4-Value raw-code allowlist for permitted operational retry (F-14, F-21)
    if raw_code in RETRYABLE_RAW_CODES:
        return (
            ErrorTier.TIER_1_TRANSIENT_BUSY,
            True,
            f"Transient database lock contention (code {raw_code}).",
        )

    # Synthetic or unlisted BUSY code (primary == 5 but raw_code not in allowlist, e.g. 1029)
    if primary == 5:
        return (
            ErrorTier.TIER_1_TRANSIENT_BUSY,
            False,
            f"Unlisted BUSY extended code rejected from retry (code {raw_code}, subtype {subtype}).",
        )

    if primary == 6:  # Generic SQLITE_LOCKED
        return (
            ErrorTier.TIER_3B_STATEMENT_LOCK,
            False,
            "Internal statement lock conflict (SQLITE_LOCKED [6]).",
        )

    if primary == 8:  # Generic SQLITE_READONLY
        return (
            ErrorTier.TIER_3A_READONLY_PERMISSIONS,
            False,
            "Read-only filesystem or statement lock (SQLITE_READONLY [8]).",
        )

    if primary == 13:  # SQLITE_FULL
        return (
            ErrorTier.TIER_5_STORAGE_FULL,
            False,
            "Storage volume full or user disk quota exhausted (SQLITE_FULL [13]).",
        )

    return (
        ErrorTier.UNCLASSIFIED,
        False,
        f"Database operation failed with unclassified error (code {raw_code}): {e}",
    )


# =====================================================================
# 2. Timestamp Grammar, Normalization & Microsecond Arithmetic (§4.1 - §4.6)
# =====================================================================

STRICT_TIMESTAMP_REGEX = re.compile(
    r"^"
    r"([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"
    r"[T ]"
    r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])"
    r"(?:\.([0-9]{1,6}))?"
    r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
    r"$"
)

INT64_MIN = -9_223_372_036_854_775_808
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
FUTURE_SKEW_THRESHOLD_US = 60_000_000  # 60 seconds in microseconds


class TimestampCategory(str, Enum):
    """Authoritative 6-category timestamp taxonomy (§4.2.3)."""
    VALID_CANONICAL = "valid_canonical"
    VALID_NONCANONICAL_OFFSET = "valid_noncanonical_offset"
    VALID_NAIVE_ASSUMED_UTC = "valid_naive_assumed_utc"
    FUTURE_SKEW = "future_skew"
    UNREPRESENTABLE_OVERFLOW = "unrepresentable_overflow"
    INVALID_TIMESTAMP = "invalid_timestamp"


def normalize_to_utc(
    raw_ts: object,
    snapshot_now: Optional[datetime] = None,
) -> Tuple[Optional[datetime], TimestampCategory, Optional[str]]:
    """
    Parse an ISO timestamp against the strict grammar and normalize to UTC (§4.2.4).
    Enforces fullmatch, strict calendar validation, host-independent naive interpretation,
    and overflow-safe integer future-skew detection.
    """
    # Step 0: snapshot_now contract validation
    snap_utc: Optional[datetime] = None
    if snapshot_now is not None:
        if not isinstance(snapshot_now, datetime):
            return (
                None,
                TimestampCategory.INVALID_TIMESTAMP,
                f"Invalid snapshot_now: expected datetime, got {type(snapshot_now).__name__}",
            )
        try:
            offset = snapshot_now.utcoffset()
            if snapshot_now.tzinfo is None or offset is None:
                return (
                    None,
                    TimestampCategory.INVALID_TIMESTAMP,
                    "Invalid snapshot_now: naive datetime not permitted (must be timezone-aware)",
                )
            snap_utc = snapshot_now.astimezone(timezone.utc)
        except (OverflowError, ValueError) as e:
            return (
                None,
                TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                f"Invalid snapshot_now: UTC conversion out of range ({e})",
            )
        except Exception as e:
            return (
                None,
                TimestampCategory.INVALID_TIMESTAMP,
                f"Invalid snapshot_now: timezone calculation error ({type(e).__name__}: {e})",
            )

    # Step 1: Input Validation for raw_ts
    if raw_ts is None:
        return None, TimestampCategory.INVALID_TIMESTAMP, "Null timestamp value"
    if not isinstance(raw_ts, str):
        return None, TimestampCategory.INVALID_TIMESTAMP, f"Unexpected timestamp type: {type(raw_ts).__name__}"
    if not raw_ts:
        return None, TimestampCategory.INVALID_TIMESTAMP, "Empty timestamp string"

    # Step 2: Strict Lexical Full-Match Validation
    m = STRICT_TIMESTAMP_REGEX.fullmatch(raw_ts)
    if not m:
        return None, TimestampCategory.INVALID_TIMESTAMP, f"Fails strict lexical timestamp grammar: {raw_ts!r}"

    # Step 3: Semantic Calendar Validation via datetime.fromisoformat()
    try:
        dt = datetime.fromisoformat(raw_ts)
    except (ValueError, TypeError, OverflowError) as e:
        return None, TimestampCategory.INVALID_TIMESTAMP, f"Semantic calendar validation failure: {raw_ts!r} ({e})"

    # Step 4: Timezone Normalization and Overflow Guard
    cat: TimestampCategory
    reason: Optional[str] = None

    if dt.tzinfo is None:
        # Naive: host-independent explicit UTC attachment (§4.2.1)
        dt_utc = dt.replace(tzinfo=timezone.utc)
        if " " in raw_ts:
            cat = TimestampCategory.VALID_NONCANONICAL_OFFSET
            reason = f"Non-canonical representation (space delimiter, assumed UTC): {raw_ts}"
        else:
            cat = TimestampCategory.VALID_NAIVE_ASSUMED_UTC
            reason = f"Naive timestamp (missing offset, assumed UTC): {raw_ts}"
    else:
        try:
            dt_utc = dt.astimezone(timezone.utc)
        except (OverflowError, ValueError) as e:
            return (
                None,
                TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                f"UTC conversion out of range [0001-01-01, 9999-12-31]: {raw_ts!r} ({e})",
            )

        # Canonical requires: literal 'T', literal '+00:00', and 0 or exactly 6 fractional digits (25 or 32 chars)
        is_canonical = (
            raw_ts.endswith("+00:00")
            and "T" in raw_ts
            and dt.utcoffset() == timezone.utc.utcoffset(None)
            and (len(raw_ts) == 25 or (len(raw_ts) == 32 and raw_ts[19] == "."))
        )
        if is_canonical:
            cat = TimestampCategory.VALID_CANONICAL
            reason = None
        else:
            cat = TimestampCategory.VALID_NONCANONICAL_OFFSET
            reason = f"Non-canonical representation or foreign offset: {raw_ts}"

    # Step 5: Overflow-Safe Future-Skew Evaluation (Exact Integer Microseconds)
    if snap_utc is not None and dt_utc is not None:
        try:
            if dt_utc > snap_utc:
                diff = dt_utc - snap_utc
                diff_us = diff.days * 86_400_000_000 + diff.seconds * 1_000_000 + diff.microseconds
                if diff_us > FUTURE_SKEW_THRESHOLD_US:
                    cat = TimestampCategory.FUTURE_SKEW
                    skew_s = diff_us // 1_000_000
                    reason = f"Future timestamp skew ({skew_s}s in future): {raw_ts}"
        except (OverflowError, TypeError) as e:
            return None, TimestampCategory.INVALID_TIMESTAMP, f"Future skew evaluation error: {e}"

    return dt_utc, cat, reason


def dt_to_utc_epoch_us(dt_utc: datetime) -> int:
    """
    Converts a timezone-aware UTC datetime to exact integer microseconds since Unix epoch.
    Pure integer arithmetic without floating-point IEEE 754 precision loss (§4.6).
    """
    if dt_utc.tzinfo is None or dt_utc.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware")

    dt_utc = dt_utc.astimezone(timezone.utc)
    delta = dt_utc - EPOCH

    return (
        delta.days * 86_400_000_000
        + delta.seconds * 1_000_000
        + delta.microseconds
    )


def iso_to_utc_epoch_us(raw_ts: object) -> Optional[int]:
    """Parse ISO string and return exact epoch microseconds, or None if invalid."""
    dt_utc, cat, _ = normalize_to_utc(raw_ts)
    if dt_utc is None or cat in (TimestampCategory.INVALID_TIMESTAMP, TimestampCategory.UNREPRESENTABLE_OVERFLOW):
        return None
    return dt_to_utc_epoch_us(dt_utc)


def utc_us_scalar(raw_val: object) -> int:
    """
    SQLite deterministic scalar function callback (registered as 'utc_us').
    Converts a timestamp value to exact signed 64-bit integer microseconds since epoch.
    Returns INT64_MIN (-9223372036854775808) for NULL, empty, invalid, or non-canonical values.
    Never leaks an exception across SQLite C-boundary (§4.6).
    """
    if raw_val is None or not isinstance(raw_val, str) or not raw_val:
        return INT64_MIN
    try:
        dt_utc, category, _ = normalize_to_utc(raw_val)
        if dt_utc is None or category != TimestampCategory.VALID_CANONICAL:
            return INT64_MIN
        return dt_to_utc_epoch_us(dt_utc)
    except Exception:
        return INT64_MIN


def compute_candidate_bounds(
    start_utc: datetime,
    end_utc: datetime,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Computes delimiter-agnostic date-prefix candidate boundaries for SQLite defensive queries (§4.5.1).
    Guarantees 100% completeness across offsets in [-23:59, +23:59], 'T' and space delimiters,
    and mixed 25/32-character precisions.
    """
    try:
        cand_start_date = (start_utc - timedelta(hours=24)).date().isoformat()
    except (OverflowError, ValueError):
        cand_start_date = None

    try:
        max_local_date = (end_utc + timedelta(hours=24)).date()
        cand_end_date = (max_local_date + timedelta(days=1)).isoformat()
    except (OverflowError, ValueError):
        cand_end_date = None

    return cand_start_date, cand_end_date


# =====================================================================
# 3. Sequential Event Classification & Partition Invariant (§3.2, §3.3)
# =====================================================================

class EventCategory(str, Enum):
    """Mutually exclusive event categories obeying the strict partition invariant."""
    REQUESTS = "requests"
    FAILURES = "failures"
    LEGACY = "legacy"
    SKIPPED = "skipped"
    ANOMALY = "anomaly"


VALID_RUNTIME_TYPES = frozenset({
    "initial_batch",
    "reopen_session",
    "reopen_selected",
    "resume_session",
    "retry_failed",
    "reopen_recent",
    "manual_single",
})

VALID_EVENT_STATUSES = frozenset({
    "launch_requested",
    "launch_failed",
    "skipped",
})


def classify_event(event_type: Optional[str], status: Optional[str]) -> EventCategory:
    """
    Sequential precedence decision tree for url_opening_events records (§3.3).
    Precedence: Rule 1 (Legacy) -> Rule 2/3 (Anomaly) -> Rule 4 (Skipped) ->
                Rule 5 (Requests) -> Rule 6 (Failures) -> Rule 7 (Anomaly).
    """
    # Rule 1: Legacy summary always takes precedence
    if event_type == "legacy_summary":
        return EventCategory.LEGACY

    # Rule 2: NULL fields are anomalies
    if status is None or event_type is None:
        return EventCategory.ANOMALY

    # Rule 3: Unknown status or unknown event type
    if status not in VALID_EVENT_STATUSES or event_type not in VALID_RUNTIME_TYPES:
        return EventCategory.ANOMALY

    # Rule 4: Valid skipped event
    if status == "skipped":
        return EventCategory.SKIPPED

    # Rule 5: Valid launch request
    if status == "launch_requested":
        return EventCategory.REQUESTS

    # Rule 6: Valid launch failure
    if status == "launch_failed":
        return EventCategory.FAILURES

    # Rule 7: Fallback catch-all
    return EventCategory.ANOMALY


@dataclass(frozen=True)
class EventPartitionCounts:
    """Represents event counts satisfying the strict partition invariant."""
    total_events: int
    requests_count: int
    failures_count: int
    legacy_count: int
    skipped_status_count: int
    anomaly_count: int

    def __post_init__(self) -> None:
        expected = (
            self.requests_count
            + self.failures_count
            + self.legacy_count
            + self.skipped_status_count
            + self.anomaly_count
        )
        if self.total_events != expected:
            raise ValueError(
                f"Event partition invariant violation: total={self.total_events} != sum={expected}"
            )


# =====================================================================
# 4. Result Data Containers & Structures
# =====================================================================

@dataclass(frozen=True)
class KpiSummary:
    """Top-level library and dispatch health metrics."""
    total_courses: int
    opened_courses: int
    unopened_courses: int
    starred_courses: int
    launch_requests: int
    failed_launches: int
    legacy_count: int
    skipped_count: int
    anomaly_count: int
    dispatch_rate: float


@dataclass(frozen=True)
class DailyVelocityItem:
    """Single date aggregation bucket for launch velocity."""
    date_str: str
    launch_requests: int
    failed_launches: int


@dataclass(frozen=True)
class DayOfWeekMetric:
    """Distribution metric for a day of the week (0=Mon, 6=Sun)."""
    day_index: int
    day_name: str
    launch_requests: int
    failed_launches: int
    percentage: float


@dataclass(frozen=True)
class SessionSummaryMetrics:
    """Aggregated session performance metrics within reporting window."""
    total_sessions: int
    completed_sessions: int
    interrupted_sessions: int
    avg_duration_seconds: Optional[float]
    avg_configured_batch_size: float
    avg_actual_attempted: float
    total_requested: int
    total_launched: int
    total_failed: int
    total_skipped: int
    stopped_sessions: int = 0
    in_progress_sessions: int = 0
    other_sessions: int = 0


@dataclass(frozen=True)
class FailureHotspotItem:
    """Grouped failure aggregation for a course."""
    canonical_url: str
    original_url: str
    failure_count: int
    latest_failure_at: str
    latest_error_message: Optional[str]
    latest_epoch_us: int
    latest_id: int


@dataclass(frozen=True)
class CourseActivityItem:
    """Course launch activity record in reporting window."""
    canonical_url: str
    original_url: str
    period_launches: int
    period_failures: int
    last_launched_at: str
    latest_epoch_us: int


@dataclass(frozen=True)
class CourseCatalogItem:
    """Course master catalog item from opened_links."""
    canonical_url: str
    original_url: str
    course_slug: str
    opening_status: str
    open_count: int
    first_opened_at: str
    last_opened_at: str
    is_favorite: bool
    tags: str
    notes: str


@dataclass(frozen=True)
class CollectionDistributionItem:
    """Course count per collection (guaranteeing zero double counting)."""
    collection_id: int
    collection_name: str
    course_count: int


@dataclass(frozen=True)
class TimestampAnomalyRecord:
    """Single flagged timestamp anomaly across the 11 columns in 7 tables."""
    table_name: str
    column_name: str
    row_id: int
    raw_value: Any
    anomaly_code: str
    diagnostic_message: str


@dataclass(frozen=True)
class GlobalTimestampAuditResult:
    """Result of multi-column streaming anomaly audit (§4.7)."""
    total_rows_scanned: int
    clean_timestamps_count: int
    informational_deviations_count: int
    anomalies_count: int
    anomalies: List[TimestampAnomalyRecord]


@dataclass(frozen=True)
class AnalyticsContext:
    """Immutable filter and snapshot context passed to workers (§4.8.1)."""
    snapshot_utc: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    reporting_tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("UTC"))
    date_range_start_utc: Optional[datetime] = None
    date_range_end_utc: Optional[datetime] = None
    session_type_filter: Optional[str] = None

    def __post_init__(self) -> None:
        if self.snapshot_utc.tzinfo is None or self.snapshot_utc.utcoffset() != timedelta(0):
            raise ValueError(f"snapshot_utc must be timezone-aware UTC datetime, got {self.snapshot_utc!r}")
        if self.date_range_start_utc is not None:
            if self.date_range_start_utc.tzinfo is None or self.date_range_start_utc.utcoffset() != timedelta(0):
                raise ValueError("date_range_start_utc must be timezone-aware UTC datetime")
        if self.date_range_end_utc is not None:
            if self.date_range_end_utc.tzinfo is None or self.date_range_end_utc.utcoffset() != timedelta(0):
                raise ValueError("date_range_end_utc must be timezone-aware UTC datetime")
        if self.date_range_start_utc is not None and self.date_range_end_utc is not None:
            if self.date_range_start_utc > self.date_range_end_utc:
                raise ValueError(
                    f"Invalid date range: start ({self.date_range_start_utc}) > end ({self.date_range_end_utc})"
                )


def custom_calendar_range_to_utc(
    start_date: date,
    end_date: date,
    reporting_tz: Any = timezone.utc,
) -> Tuple[datetime, datetime]:
    """
    Convert inclusive calendar dates [start_date, end_date] in ``reporting_tz``
    to half-open UTC boundaries ``[start_utc, end_utc)`` matching
    ``AnalyticsService`` range semantics (``start_utc <= dt_utc < end_utc``).

    End-of-day inclusion is achieved by setting ``end_utc`` to midnight at the
    start of ``end_date + 1 day`` in ``reporting_tz`` converted to UTC, ensuring
    no microsecond or local-to-UTC boundary events on ``end_date`` are lost.
    """
    if isinstance(start_date, datetime):
        start_date = start_date.date()
    if isinstance(end_date, datetime):
        end_date = end_date.date()

    if not isinstance(start_date, date) or not isinstance(end_date, date):
        raise TypeError("start_date and end_date must be datetime.date instances")

    if start_date > end_date:
        raise ValueError(
            f"Invalid custom date range: start date ({start_date.isoformat()}) "
            f"cannot be after end date ({end_date.isoformat()})."
        )

    tz = reporting_tz if reporting_tz is not None else timezone.utc

    try:
        start_local = datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0, tzinfo=tz)
        start_utc = start_local.astimezone(timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError(f"Invalid custom start date ({start_date.isoformat()}): {exc}") from exc

    if end_date < date.max:
        next_day = end_date + timedelta(days=1)
        try:
            end_local = datetime(next_day.year, next_day.month, next_day.day, 0, 0, 0, tzinfo=tz)
            end_utc = end_local.astimezone(timezone.utc)
        except OverflowError:
            end_utc = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
        except (OSError, ValueError) as exc:
            raise ValueError(f"Invalid custom end date ({end_date.isoformat()}): {exc}") from exc
    else:
        end_utc = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)

    return start_utc, end_utc


@dataclass(frozen=True)
class SessionDetailItem:
    """Detailed row item for the Session Summary Table (Tab 2, §8.1)."""
    session_id: int
    session_type: str
    status: str
    started_at_str: str
    completed_at_str: Optional[str]
    duration_seconds: Optional[float]
    total_requested: int
    total_launched: int
    total_failed: int
    total_skipped: int
    batch_size: int
    delay_seconds: float


@dataclass(frozen=True)
class AnalyticsDashboardSnapshot:
    """Atomic, tear-free snapshot containing populated DTOs for all dashboard tabs (§4.4.1)."""
    context: AnalyticsContext
    kpi: KpiSummary
    daily_velocity: Tuple[DailyVelocityItem, ...]
    day_of_week: Tuple[DayOfWeekMetric, ...]
    session_metrics: SessionSummaryMetrics
    sessions: Tuple[SessionDetailItem, ...]
    failure_hotspots: Tuple[FailureHotspotItem, ...]
    course_catalog: Tuple[CourseCatalogItem, ...]
    course_activity: Tuple[CourseActivityItem, ...]
    collection_distribution: Tuple[CollectionDistributionItem, ...]
    anomaly_audit: GlobalTimestampAuditResult
    generation: int = 0
    elapsed_ms: float = 0.0

    def __post_init__(self) -> None:
        if self.generation < 0:
            raise ValueError(f"Generation must be >= 0, got {self.generation}")
        if self.kpi.total_courses != (self.kpi.opened_courses + self.kpi.unopened_courses):
            raise ValueError("KpiSummary invariant violated: total != opened + unopened")
        if self.elapsed_ms < 0:
            raise ValueError(f"Elapsed time cannot be negative, got {self.elapsed_ms}")


# =====================================================================
# 5. Authoritative AnalyticsService Implementation
# =====================================================================

class AnalyticsService:
    """
    Authoritative read-only SQLite analytics query engine.
    Encapsulates all analytical queries for Link Manager Phase 5.
    """

    def __init__(self, db_path: Path):
        self._db_path = Path(db_path).resolve()

    @property
    def db_path(self) -> Path:
        return self._db_path

    @contextmanager
    def get_read_only_connection(self) -> Generator[sqlite3.Connection, None, None]:
        """
        Instantiate an isolated read-only SQLite connection.
        Enforces URI mode=ro, busy_timeout=10.0s, and PRAGMA query_only = ON (§2.2).
        Registers the deterministic 'utc_us' scalar function callback.
        """
        # Step 2: Validate file existence
        if not self._db_path.is_file():
            raise DatabasePermissionsError(
                f"Database file not found at path: {self._db_path}",
                tier=ErrorTier.TIER_4_MISSING_DB,
                raw_code=270,
            )

        uri = f"{self._db_path.as_uri()}?mode=ro"
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=10.0)
            conn.row_factory = sqlite3.Row
            # Register custom deterministic scalar function for exact microsecond sorting
            conn.create_function("utc_us", 1, utc_us_scalar, deterministic=True)
            # Enforce read-only query mode at engine level
            conn.execute("PRAGMA query_only = ON;")
            yield conn
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _execute_with_retry(
        self,
        operation: Callable[[sqlite3.Connection], Any],
    ) -> Any:
        """
        Execute an operation with the authoritative 4-value retry allowlist (§2.3.2 Step 6-7).
        Permits exactly 1 retry after 500ms backoff strictly when raw_code in (5, 261, 517, 773).
        """
        attempts = 0
        while True:
            attempts += 1
            try:
                with self.get_read_only_connection() as conn:
                    return operation(conn)
            except OperationCancelledError:
                raise
            except Exception as e:
                tier, retryable, msg = classify_sqlite_error(e, self._db_path)
                raw_code = getattr(e, "sqlite_errorcode", None)

                if retryable and attempts < 2:
                    time.sleep(0.5)  # 500ms backoff
                    continue

                # Raise structured domain exception based on tier
                if tier == ErrorTier.TIER_1_TRANSIENT_BUSY:
                    raise DatabaseBusyTimeoutError(
                        f"Database is temporarily busy: {msg}",
                        tier=tier,
                        raw_code=raw_code,
                        retryable=False,
                    ) from e
                elif tier in (ErrorTier.TIER_3A_READONLY_PERMISSIONS, ErrorTier.TIER_4_MISSING_DB):
                    raise DatabasePermissionsError(
                        f"Database permission or path fault: {msg}",
                        tier=tier,
                        raw_code=raw_code,
                        retryable=False,
                    ) from e
                elif tier == ErrorTier.TIER_7_CORRUPTION:
                    raise DatabaseCorruptError(
                        f"Database integrity failure: {msg}",
                        tier=tier,
                        raw_code=raw_code,
                        retryable=False,
                    ) from e
                else:
                    raise AnalyticsDatabaseError(
                        msg,
                        tier=tier,
                        raw_code=raw_code,
                        retryable=False,
                    ) from e

    # -----------------------------------------------------------------
    # Query: KPI Summary Cards (§4.5, §3.3)
    # -----------------------------------------------------------------
    def get_kpi_summary(
        self,
        start_utc: Optional[datetime] = None,
        end_utc: Optional[datetime] = None,
        snapshot_now: Optional[datetime] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> KpiSummary:
        """Evaluate top-level KPI metrics across master catalog and dispatch telemetry."""
        def _query(conn: sqlite3.Connection) -> KpiSummary:
            # 1. Master course catalog stats from opened_links
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    COUNT(*) AS total_courses,
                    SUM(CASE WHEN opening_status = 'opened' THEN 1 ELSE 0 END) AS opened_courses,
                    SUM(CASE WHEN opening_status = 'unopened' THEN 1 ELSE 0 END) AS unopened_courses,
                    SUM(CASE WHEN is_favorite = 1 THEN 1 ELSE 0 END) AS starred_courses
                FROM opened_links;
            """)
            row = cur.fetchone()
            total_courses = row["total_courses"] or 0
            opened_courses = row["opened_courses"] or 0
            unopened_courses = row["unopened_courses"] or 0
            starred_courses = row["starred_courses"] or 0

            # 2. Event partition and dispatch counts within reporting window
            # If date range is specified, use candidate bounds and Python normalization
            if start_utc is not None and end_utc is not None:
                cand_start, cand_end = compute_candidate_bounds(start_utc, end_utc)
                cur.execute("""
                    SELECT id, event_type, status, opened_at
                    FROM url_opening_events
                    WHERE (:cand_start IS NULL OR opened_at >= :cand_start)
                      AND (:cand_end IS NULL OR opened_at < :cand_end);
                """, {"cand_start": cand_start, "cand_end": cand_end})

                req_cnt = 0
                fail_cnt = 0
                leg_cnt = 0
                skip_cnt = 0
                anom_cnt = 0

                for ev in cur.fetchall():
                    raw_ts = ev["opened_at"]
                    dt, cat, _ = normalize_to_utc(raw_ts, snapshot_now=snapshot_now)

                    # Range filter on normalized UTC instant: [start_utc, end_utc)
                    if dt is None or cat in (
                        TimestampCategory.INVALID_TIMESTAMP,
                        TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                    ):
                        # Flagged as anomaly; count in anomaly
                        anom_cnt += 1
                        continue

                    if not (start_utc <= dt < end_utc):
                        continue  # Candidate boundary pruning

                    # Sequential event classification (§3.3)
                    classification = classify_event(ev["event_type"], ev["status"])
                    if classification == EventCategory.REQUESTS:
                        req_cnt += 1
                    elif classification == EventCategory.FAILURES:
                        fail_cnt += 1
                    elif classification == EventCategory.LEGACY:
                        leg_cnt += 1
                    elif classification == EventCategory.SKIPPED:
                        skip_cnt += 1
                    else:
                        anom_cnt += 1

                total_attempts = req_cnt + fail_cnt
                rate = (req_cnt / total_attempts * 100.0) if total_attempts > 0 else 0.0

                return KpiSummary(
                    total_courses=total_courses,
                    opened_courses=opened_courses,
                    unopened_courses=unopened_courses,
                    starred_courses=starred_courses,
                    launch_requests=req_cnt,
                    failed_launches=fail_cnt,
                    legacy_count=leg_cnt,
                    skipped_count=skip_cnt,
                    anomaly_count=anom_cnt,
                    dispatch_rate=round(rate, 2),
                )
            else:
                # Lifetime telemetry using exact SQL partition formula (§3.3)
                cur.execute("""
                    SELECT
                        COUNT(*) AS total_events,
                        SUM(CASE 
                            WHEN event_type IS NOT 'legacy_summary'
                             AND status = 'launch_requested' 
                             AND event_type IN (
                                'initial_batch', 'reopen_session', 'reopen_selected', 
                                'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
                             )
                            THEN 1 ELSE 0 
                        END) AS requests_count,
                        SUM(CASE 
                            WHEN event_type IS NOT 'legacy_summary'
                             AND status = 'launch_failed' 
                             AND event_type IN (
                                'initial_batch', 'reopen_session', 'reopen_selected', 
                                'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
                             )
                            THEN 1 ELSE 0 
                        END) AS failures_count,
                        SUM(CASE WHEN event_type = 'legacy_summary' THEN 1 ELSE 0 END) AS legacy_count,
                        SUM(CASE 
                            WHEN event_type IS NOT 'legacy_summary'
                             AND status = 'skipped' 
                             AND event_type IN (
                                'initial_batch', 'reopen_session', 'reopen_selected', 
                                'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
                             )
                            THEN 1 ELSE 0 
                        END) AS skipped_status_count,
                        SUM(CASE
                            WHEN event_type = 'legacy_summary' THEN 0
                            WHEN status = 'launch_requested' 
                             AND event_type IN (
                                'initial_batch', 'reopen_session', 'reopen_selected', 
                                'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
                             ) THEN 0
                            WHEN status = 'launch_failed' 
                             AND event_type IN (
                                'initial_batch', 'reopen_session', 'reopen_selected', 
                                'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
                             ) THEN 0
                            WHEN status = 'skipped' 
                             AND event_type IN (
                                'initial_batch', 'reopen_session', 'reopen_selected', 
                                'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
                             ) THEN 0
                            ELSE 1
                        END) AS anomaly_count
                    FROM url_opening_events;
                """)
                erow = cur.fetchone()
                req_cnt = erow["requests_count"] or 0
                fail_cnt = erow["failures_count"] or 0
                leg_cnt = erow["legacy_count"] or 0
                skip_cnt = erow["skipped_status_count"] or 0
                anom_cnt = erow["anomaly_count"] or 0

                total_attempts = req_cnt + fail_cnt
                rate = (req_cnt / total_attempts * 100.0) if total_attempts > 0 else 0.0

                return KpiSummary(
                    total_courses=total_courses,
                    opened_courses=opened_courses,
                    unopened_courses=unopened_courses,
                    starred_courses=starred_courses,
                    launch_requests=req_cnt,
                    failed_launches=fail_cnt,
                    legacy_count=leg_cnt,
                    skipped_count=skip_cnt,
                    anomaly_count=anom_cnt,
                    dispatch_rate=round(rate, 2),
                )

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Daily Launch Velocity (§4.3)
    # -----------------------------------------------------------------
    def get_daily_velocity(
        self,
        start_utc: datetime,
        end_utc: datetime,
        target_tz: Any = timezone.utc,
        snapshot_now: Optional[datetime] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[DailyVelocityItem]:
        """
        Evaluate daily launch velocity bucketed by normalized local calendar date (§4.3).
        Excludes legacy summaries, anomalies, and future skews.
        """
        def _query(conn: sqlite3.Connection) -> List[DailyVelocityItem]:
            cand_start, cand_end = compute_candidate_bounds(start_utc, end_utc)
            cur = conn.cursor()
            cur.execute("""
                SELECT id, event_type, status, opened_at
                FROM url_opening_events
                WHERE (:cand_start IS NULL OR opened_at >= :cand_start)
                  AND (:cand_end IS NULL OR opened_at < :cand_end);
            """, {"cand_start": cand_start, "cand_end": cand_end})

            # In-memory dictionary bucketed by local date string
            buckets: Dict[str, Dict[str, int]] = {}

            for row in cur.fetchall():
                ev_type = row["event_type"]
                status = row["status"]
                raw_ts = row["opened_at"]

                # Exclude legacy summaries
                if ev_type == "legacy_summary":
                    continue

                dt_utc, cat, _ = normalize_to_utc(raw_ts, snapshot_now=snapshot_now)
                if dt_utc is None or cat in (
                    TimestampCategory.INVALID_TIMESTAMP,
                    TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                    TimestampCategory.FUTURE_SKEW,
                ):
                    continue

                if not (start_utc <= dt_utc < end_utc):
                    continue

                # Step 4: Convert UTC datetime to target reporting timezone (§4.3)
                dt_local = dt_utc.astimezone(target_tz)
                date_key = dt_local.date().isoformat()

                if date_key not in buckets:
                    buckets[date_key] = {"requests": 0, "failures": 0}

                classification = classify_event(ev_type, status)
                if classification == EventCategory.REQUESTS:
                    buckets[date_key]["requests"] += 1
                elif classification == EventCategory.FAILURES:
                    buckets[date_key]["failures"] += 1

            # Deterministic chronological ordering by date
            result: List[DailyVelocityItem] = []
            for d in sorted(buckets.keys()):
                result.append(DailyVelocityItem(
                    date_str=d,
                    launch_requests=buckets[d]["requests"],
                    failed_launches=buckets[d]["failures"],
                ))
            return result

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Day-of-Week Distribution (§4.3, §4.5)
    # -----------------------------------------------------------------
    def get_day_of_week_distribution(
        self,
        start_utc: datetime,
        end_utc: datetime,
        target_tz: Any = timezone.utc,
        snapshot_now: Optional[datetime] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> Dict[int, DayOfWeekMetric]:
        """
        Evaluate launch distribution grouped by day of the week in target timezone (0=Mon, 6=Sun).
        """
        day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        
        def _query(conn: sqlite3.Connection) -> Dict[int, DayOfWeekMetric]:
            cand_start, cand_end = compute_candidate_bounds(start_utc, end_utc)
            cur = conn.cursor()
            cur.execute("""
                SELECT id, event_type, status, opened_at
                FROM url_opening_events
                WHERE (:cand_start IS NULL OR opened_at >= :cand_start)
                  AND (:cand_end IS NULL OR opened_at < :cand_end);
            """, {"cand_start": cand_start, "cand_end": cand_end})

            counts = {i: {"requests": 0, "failures": 0} for i in range(7)}
            total_requests = 0

            for row in cur.fetchall():
                if row["event_type"] == "legacy_summary":
                    continue

                dt_utc, cat, _ = normalize_to_utc(row["opened_at"], snapshot_now=snapshot_now)
                if dt_utc is None or cat in (
                    TimestampCategory.INVALID_TIMESTAMP,
                    TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                    TimestampCategory.FUTURE_SKEW,
                ):
                    continue

                if not (start_utc <= dt_utc < end_utc):
                    continue

                dt_local = dt_utc.astimezone(target_tz)
                weekday = dt_local.weekday()

                classification = classify_event(row["event_type"], row["status"])
                if classification == EventCategory.REQUESTS:
                    counts[weekday]["requests"] += 1
                    total_requests += 1
                elif classification == EventCategory.FAILURES:
                    counts[weekday]["failures"] += 1

            metrics: Dict[int, DayOfWeekMetric] = {}
            for i in range(7):
                reqs = counts[i]["requests"]
                pct = (reqs / total_requests * 100.0) if total_requests > 0 else 0.0
                metrics[i] = DayOfWeekMetric(
                    day_index=i,
                    day_name=day_names[i],
                    launch_requests=reqs,
                    failed_launches=counts[i]["failures"],
                    percentage=round(pct, 2),
                )
            return metrics

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Session Metrics & History (§5.1, §5.2, §5.3)
    # -----------------------------------------------------------------
    def get_session_metrics(
        self,
        start_utc: datetime,
        end_utc: datetime,
        snapshot_now: Optional[datetime] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> SessionSummaryMetrics:
        """
        Evaluate session metrics adhering strictly to the Start-Time Inclusion rule (§5.3).
        A session is included iff started_at in [start_utc, end_utc).
        """
        def _query(conn: sqlite3.Connection) -> SessionSummaryMetrics:
            cand_start, cand_end = compute_candidate_bounds(start_utc, end_utc)
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    id, session_type, status, started_at, completed_at, heartbeat_at,
                    batch_size, total_requested, total_launched, total_failed, total_skipped
                FROM opening_sessions
                WHERE (:cand_start IS NULL OR started_at >= :cand_start)
                  AND (:cand_end IS NULL OR started_at < :cand_end);
            """, {"cand_start": cand_start, "cand_end": cand_end})

            tot_sess = 0
            comp_sess = 0
            stopped_sess = 0
            inter_sess = 0
            in_prog_sess = 0
            other_sess = 0
            durations: List[float] = []
            sum_batch_size = 0
            sum_actual_attempted = 0
            tot_req = 0
            tot_launch = 0
            tot_fail = 0
            tot_skip = 0

            for s in cur.fetchall():
                # Parse started_at
                dt_start, cat_start, _ = normalize_to_utc(s["started_at"], snapshot_now=snapshot_now)
                if dt_start is None or cat_start in (
                    TimestampCategory.INVALID_TIMESTAMP,
                    TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                ):
                    continue

                # Start-Time Inclusion check (§5.3)
                if not (start_utc <= dt_start < end_utc):
                    continue

                tot_sess += 1
                b_size = s["batch_size"] or 0
                launched = s["total_launched"] or 0
                failed = s["total_failed"] or 0
                skipped = s["total_skipped"] or 0
                requested = s["total_requested"] or 0

                sum_batch_size += b_size
                sum_actual_attempted += (launched + failed)
                tot_req += requested
                tot_launch += launched
                tot_fail += failed
                tot_skip += skipped

                # Duration calculation (§5.1)
                comp_raw = s["completed_at"]
                if comp_raw:
                    dt_comp, cat_comp, _ = normalize_to_utc(comp_raw, snapshot_now=snapshot_now)
                    if dt_comp is not None and cat_comp not in (
                        TimestampCategory.INVALID_TIMESTAMP,
                        TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                    ):
                        if dt_comp >= dt_start:
                            durations.append((dt_comp - dt_start).total_seconds())

                # Authoritative canonical lifecycle classification (§5.1, Milestone 3.4)
                status_raw = (s["status"] or "").strip().lower() if s["status"] is not None else ""
                if status_raw == "completed":
                    comp_sess += 1
                elif status_raw == "stopped":
                    stopped_sess += 1
                elif status_raw == "interrupted":
                    inter_sess += 1
                elif status_raw == "in_progress":
                    in_prog_sess += 1
                else:
                    other_sess += 1

            avg_dur = (sum(durations) / len(durations)) if durations else None
            avg_cfg_batch = (sum_batch_size / tot_sess) if tot_sess > 0 else 0.0
            avg_act_att = (sum_actual_attempted / tot_sess) if tot_sess > 0 else 0.0

            return SessionSummaryMetrics(
                total_sessions=tot_sess,
                completed_sessions=comp_sess,
                interrupted_sessions=inter_sess,
                avg_duration_seconds=round(avg_dur, 2) if avg_dur is not None else None,
                avg_configured_batch_size=round(avg_cfg_batch, 2),
                avg_actual_attempted=round(avg_act_att, 2),
                total_requested=tot_req,
                total_launched=tot_launch,
                total_failed=tot_fail,
                total_skipped=tot_skip,
                stopped_sessions=stopped_sess,
                in_progress_sessions=in_prog_sess,
                other_sessions=other_sess,
            )

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Failure Hotspots (§4.5, §7.2)
    # -----------------------------------------------------------------
    def get_failure_hotspots(
        self,
        start_utc: datetime,
        end_utc: datetime,
        limit: int = 50,
        offset: int = 0,
        session_type: Optional[str] = None,
        collection_id: Optional[int] = None,
        favorites_only: bool = False,
        search_query: Optional[str] = None,
        snapshot_now: Optional[datetime] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> Tuple[List[FailureHotspotItem], int]:
        """
        Evaluate failure hotspots using Strategy B in-memory candidate aggregation (§7.2, §4.6.3).
        Guarantees identical filter scope and deterministic latest-error selection via epoch_us + id DESC.
        """
        def _query(conn: sqlite3.Connection) -> Tuple[List[FailureHotspotItem], int]:
            cand_start, cand_end = compute_candidate_bounds(start_utc, end_utc)
            
            # Base query with multi-dimensional joins (§6.1)
            sql = """
                SELECT
                    e.id,
                    e.canonical_url,
                    e.original_url,
                    e.opened_at,
                    e.error_message
                FROM url_opening_events e
            """
            joins = []
            where_clauses = [
                "e.status = 'launch_failed'",
                "(:cand_start IS NULL OR e.opened_at >= :cand_start)",
                "(:cand_end IS NULL OR e.opened_at < :cand_end)",
            ]
            params: Dict[str, Any] = {
                "cand_start": cand_start,
                "cand_end": cand_end,
            }

            if session_type is not None and session_type != "All":
                if session_type == "Standalone":
                    where_clauses.append("e.session_id IS NULL")
                else:
                    joins.append("JOIN opening_sessions s ON e.session_id = s.id")
                    where_clauses.append("s.session_type = :session_type")
                    params["session_type"] = session_type

            if collection_id is not None:
                joins.append("JOIN collection_items ci ON e.canonical_url = ci.canonical_url")
                where_clauses.append("ci.collection_id = :collection_id")
                params["collection_id"] = collection_id

            if favorites_only:
                joins.append("JOIN opened_links ol_fav ON e.canonical_url = ol_fav.canonical_url")
                where_clauses.append("ol_fav.is_favorite = 1")

            if search_query:
                where_clauses.append("(e.canonical_url LIKE :sq OR e.original_url LIKE :sq)")
                params["sq"] = f"%{search_query}%"

            full_sql = f"{sql} {' '.join(joins)} WHERE {' AND '.join(where_clauses)}"
            cur = conn.cursor()
            cur.execute(full_sql, params)

            # In-memory aggregation by canonical_url (§7.2)
            hotspots: Dict[str, Dict[str, Any]] = {}

            for row in cur.fetchall():
                raw_ts = row["opened_at"]
                dt_utc, cat, _ = normalize_to_utc(raw_ts, snapshot_now=snapshot_now)

                if dt_utc is None or cat in (
                    TimestampCategory.INVALID_TIMESTAMP,
                    TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                ):
                    continue

                if not (start_utc <= dt_utc < end_utc):
                    continue

                c_url = row["canonical_url"]
                epoch_us = dt_to_utc_epoch_us(dt_utc)
                ev_id = row["id"]
                err_msg = row["error_message"]

                if c_url not in hotspots:
                    hotspots[c_url] = {
                        "canonical_url": c_url,
                        "original_url": row["original_url"],
                        "failure_count": 0,
                        "latest_failure_at": raw_ts,
                        "latest_error_message": err_msg,
                        "latest_epoch_us": epoch_us,
                        "latest_id": ev_id,
                    }

                entry = hotspots[c_url]
                entry["failure_count"] += 1

                # Update latest failure deterministically (epoch_us DESC, id DESC)
                if (epoch_us > entry["latest_epoch_us"]) or (
                    epoch_us == entry["latest_epoch_us"] and ev_id > entry["latest_id"]
                ):
                    entry["latest_epoch_us"] = epoch_us
                    entry["latest_id"] = ev_id
                    entry["latest_failure_at"] = raw_ts
                    entry["latest_error_message"] = err_msg

            # Global deterministic sort (§7.2):
            # 1. failure_count DESC
            # 2. latest_epoch_us DESC
            # 3. latest_id DESC
            # 4. canonical_url ASC
            sorted_hotspots = sorted(
                hotspots.values(),
                key=lambda x: (
                    -x["failure_count"],
                    -x["latest_epoch_us"],
                    -x["latest_id"],
                    x["canonical_url"],
                ),
            )

            total_count = len(sorted_hotspots)
            paged = sorted_hotspots[offset : offset + limit]

            items = [
                FailureHotspotItem(
                    canonical_url=h["canonical_url"],
                    original_url=h["original_url"],
                    failure_count=h["failure_count"],
                    latest_failure_at=h["latest_failure_at"],
                    latest_error_message=h["latest_error_message"],
                    latest_epoch_us=h["latest_epoch_us"],
                    latest_id=h["latest_id"],
                )
                for h in paged
            ]
            return items, total_count

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Collection Distribution (§7.1)
    # -----------------------------------------------------------------
    def get_collection_distribution(
        self,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[CollectionDistributionItem]:
        """
        Evaluate course distribution across collections using COUNT(DISTINCT) (§7.1).
        Guarantees zero double counting for courses enrolled in multiple collections.
        """
        def _query(conn: sqlite3.Connection) -> List[CollectionDistributionItem]:
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    c.id AS collection_id,
                    c.name AS collection_name,
                    COUNT(DISTINCT ci.canonical_url) AS course_count
                FROM collections c
                LEFT JOIN collection_items ci ON c.id = ci.collection_id
                GROUP BY c.id, c.name
                ORDER BY course_count DESC, c.name ASC;
            """)
            result = []
            for row in cur.fetchall():
                result.append(CollectionDistributionItem(
                    collection_id=row["collection_id"],
                    collection_name=row["collection_name"],
                    course_count=row["course_count"],
                ))
            return result

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Global Timestamp Anomaly Audit across 11 Columns in 7 Tables (§4.7)
    # -----------------------------------------------------------------
    def audit_global_timestamps(
        self,
        snapshot_now: Optional[datetime] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> GlobalTimestampAuditResult:
        """
        Execute two-phase streaming audit of all 11 timestamp columns across all 7 database tables (§4.7).
        Phase 1: Independent field-level validation (Concept B).
        Phase 2: Cross-field relational and temporal ordering invariants.
        """
        def _query(conn: sqlite3.Connection) -> GlobalTimestampAuditResult:
            anomalies: List[TimestampAnomalyRecord] = []
            total_scanned = 0
            clean_count = 0
            info_dev_count = 0

            cur = conn.cursor()

            # ---------------------------------------------------------
            # Table 1: schema_meta (applied_at)
            # ---------------------------------------------------------
            cur.execute("SELECT version, applied_at FROM schema_meta;")
            for r in cur.fetchall():
                total_scanned += 1
                val = r["applied_at"]
                dt, cat, reason = normalize_to_utc(val, snapshot_now=snapshot_now)
                if cat == TimestampCategory.VALID_CANONICAL:
                    clean_count += 1
                elif cat in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                    info_dev_count += 1
                else:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="schema_meta",
                        column_name="applied_at",
                        row_id=r["version"],
                        raw_value=val,
                        anomaly_code=cat.name,
                        diagnostic_message=reason or "Invalid migration ledger timestamp",
                    ))

            # ---------------------------------------------------------
            # Table 2: opened_links (first_opened_at, last_opened_at)
            # ---------------------------------------------------------
            cur.execute("""
                SELECT id, opening_status, first_opened_at, last_opened_at
                FROM opened_links;
            """)
            for r in cur.fetchall():
                total_scanned += 2
                status = r["opening_status"]
                f_val = r["first_opened_at"]
                l_val = r["last_opened_at"]

                # Check legitimate unopened courses: VALID_UNOPENED exemption (§4.7.1)
                is_unopened = (status == "unopened" and (f_val == "" or f_val is None) and (l_val == "" or l_val is None))
                if is_unopened:
                    clean_count += 2
                    continue

                # Phase 1: first_opened_at
                dt_first, cat_f, reason_f = normalize_to_utc(f_val, snapshot_now=snapshot_now)
                if cat_f == TimestampCategory.VALID_CANONICAL:
                    clean_count += 1
                elif cat_f in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                    info_dev_count += 1
                else:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="opened_links",
                        column_name="first_opened_at",
                        row_id=r["id"],
                        raw_value=f_val,
                        anomaly_code=cat_f.name,
                        diagnostic_message=reason_f or "Invalid first_opened_at",
                    ))

                # Phase 1: last_opened_at
                dt_last, cat_l, reason_l = normalize_to_utc(l_val, snapshot_now=snapshot_now)
                if cat_l == TimestampCategory.VALID_CANONICAL:
                    clean_count += 1
                elif cat_l in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                    info_dev_count += 1
                else:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="opened_links",
                        column_name="last_opened_at",
                        row_id=r["id"],
                        raw_value=l_val,
                        anomaly_code=cat_l.name,
                        diagnostic_message=reason_l or "Invalid last_opened_at",
                    ))

                # Phase 2: Cross-field ordering invariant (§4.7.2)
                if dt_first is not None and dt_last is not None:
                    if dt_last < dt_first:
                        anomalies.append(TimestampAnomalyRecord(
                            table_name="opened_links",
                            column_name="last_opened_at",
                            row_id=r["id"],
                            raw_value=l_val,
                            anomaly_code="LAST_OPENED_BEFORE_FIRST_OPENED",
                            diagnostic_message=f"last_opened_at ({l_val}) precedes first_opened_at ({f_val})",
                        ))
                elif dt_last is not None and dt_first is None:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="opened_links",
                        column_name="last_opened_at",
                        row_id=r["id"],
                        raw_value=l_val,
                        anomaly_code="LAST_OPENED_ORDER_INDETERMINATE",
                        diagnostic_message="last_opened_at valid but first_opened_at failed parsing",
                    ))

            # ---------------------------------------------------------
            # Table 3: url_opening_events (opened_at)
            # ---------------------------------------------------------
            cur.execute("SELECT id, opened_at FROM url_opening_events;")
            for r in cur.fetchall():
                total_scanned += 1
                val = r["opened_at"]
                dt, cat, reason = normalize_to_utc(val, snapshot_now=snapshot_now)
                if cat == TimestampCategory.VALID_CANONICAL:
                    clean_count += 1
                elif cat in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                    info_dev_count += 1
                else:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="url_opening_events",
                        column_name="opened_at",
                        row_id=r["id"],
                        raw_value=val,
                        anomaly_code=cat.name,
                        diagnostic_message=reason or "Invalid opened_at timestamp",
                    ))

            # ---------------------------------------------------------
            # Table 4: opening_sessions (started_at, completed_at, heartbeat_at)
            # ---------------------------------------------------------
            cur.execute("""
                SELECT id, started_at, completed_at, heartbeat_at
                FROM opening_sessions;
            """)
            for r in cur.fetchall():
                total_scanned += 3
                s_val = r["started_at"]
                c_val = r["completed_at"]
                h_val = r["heartbeat_at"]

                # Phase 1: started_at
                dt_s, cat_s, reason_s = normalize_to_utc(s_val, snapshot_now=snapshot_now)
                if cat_s == TimestampCategory.VALID_CANONICAL:
                    clean_count += 1
                elif cat_s in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                    info_dev_count += 1
                else:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="opening_sessions",
                        column_name="started_at",
                        row_id=r["id"],
                        raw_value=s_val,
                        anomaly_code=cat_s.name,
                        diagnostic_message=reason_s or "Invalid started_at",
                    ))

                # Phase 1: completed_at (Nullable: NULL is expected and not an anomaly)
                dt_c: Optional[datetime] = None
                if c_val is None:
                    clean_count += 1  # Expected legitimate state
                else:
                    dt_c, cat_c, reason_c = normalize_to_utc(c_val, snapshot_now=snapshot_now)
                    if cat_c == TimestampCategory.VALID_CANONICAL:
                        clean_count += 1
                    elif cat_c in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                        info_dev_count += 1
                    else:
                        anomalies.append(TimestampAnomalyRecord(
                            table_name="opening_sessions",
                            column_name="completed_at",
                            row_id=r["id"],
                            raw_value=c_val,
                            anomaly_code=cat_c.name,
                            diagnostic_message=reason_c or "Invalid completed_at",
                        ))

                # Phase 1: heartbeat_at (Nullable: NULL is expected and not an anomaly)
                dt_h: Optional[datetime] = None
                if h_val is None:
                    clean_count += 1  # Expected legitimate state
                else:
                    dt_h, cat_h, reason_h = normalize_to_utc(h_val, snapshot_now=snapshot_now)
                    if cat_h == TimestampCategory.VALID_CANONICAL:
                        clean_count += 1
                    elif cat_h in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                        info_dev_count += 1
                    else:
                        anomalies.append(TimestampAnomalyRecord(
                            table_name="opening_sessions",
                            column_name="heartbeat_at",
                            row_id=r["id"],
                            raw_value=h_val,
                            anomaly_code=cat_h.name,
                            diagnostic_message=reason_h or "Invalid heartbeat_at",
                        ))

                # Phase 2: Cross-field ordering invariants for sessions (§4.7.2)
                # Check completed_at vs started_at
                if dt_s is not None and dt_c is not None:
                    if dt_c < dt_s:
                        anomalies.append(TimestampAnomalyRecord(
                            table_name="opening_sessions",
                            column_name="completed_at",
                            row_id=r["id"],
                            raw_value=c_val,
                            anomaly_code="COMPLETED_BEFORE_STARTED",
                            diagnostic_message=f"completed_at ({c_val}) precedes started_at ({s_val})",
                        ))
                elif dt_c is not None and dt_s is None:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="opening_sessions",
                        column_name="completed_at",
                        row_id=r["id"],
                        raw_value=c_val,
                        anomaly_code="COMPLETED_ORDER_INDETERMINATE",
                        diagnostic_message="completed_at valid but started_at failed parsing",
                    ))

                # Check heartbeat_at vs started_at
                if dt_s is not None and dt_h is not None:
                    if dt_h < dt_s:
                        anomalies.append(TimestampAnomalyRecord(
                            table_name="opening_sessions",
                            column_name="heartbeat_at",
                            row_id=r["id"],
                            raw_value=h_val,
                            anomaly_code="HEARTBEAT_BEFORE_STARTED",
                            diagnostic_message=f"heartbeat_at ({h_val}) precedes started_at ({s_val})",
                        ))
                elif dt_h is not None and dt_s is None:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="opening_sessions",
                        column_name="heartbeat_at",
                        row_id=r["id"],
                        raw_value=h_val,
                        anomaly_code="HEARTBEAT_ORDER_INDETERMINATE",
                        diagnostic_message="heartbeat_at valid but started_at failed parsing",
                    ))

            # ---------------------------------------------------------
            # Table 5: collections (created_at, updated_at)
            # ---------------------------------------------------------
            cur.execute("SELECT id, created_at, updated_at FROM collections;")
            for r in cur.fetchall():
                total_scanned += 2
                c_val = r["created_at"]
                u_val = r["updated_at"]

                dt_c, cat_c, reason_c = normalize_to_utc(c_val, snapshot_now=snapshot_now)
                if cat_c == TimestampCategory.VALID_CANONICAL:
                    clean_count += 1
                elif cat_c in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                    info_dev_count += 1
                else:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="collections",
                        column_name="created_at",
                        row_id=r["id"],
                        raw_value=c_val,
                        anomaly_code=cat_c.name,
                        diagnostic_message=reason_c or "Invalid created_at",
                    ))

                dt_u, cat_u, reason_u = normalize_to_utc(u_val, snapshot_now=snapshot_now)
                if cat_u == TimestampCategory.VALID_CANONICAL:
                    clean_count += 1
                elif cat_u in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                    info_dev_count += 1
                else:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="collections",
                        column_name="updated_at",
                        row_id=r["id"],
                        raw_value=u_val,
                        anomaly_code=cat_u.name,
                        diagnostic_message=reason_u or "Invalid updated_at",
                    ))

                # Phase 2: updated_at >= created_at
                if dt_c is not None and dt_u is not None:
                    if dt_u < dt_c:
                        anomalies.append(TimestampAnomalyRecord(
                            table_name="collections",
                            column_name="updated_at",
                            row_id=r["id"],
                            raw_value=u_val,
                            anomaly_code="UPDATED_BEFORE_CREATED",
                            diagnostic_message=f"updated_at ({u_val}) precedes created_at ({c_val})",
                        ))
                elif dt_u is not None and dt_c is None:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="collections",
                        column_name="updated_at",
                        row_id=r["id"],
                        raw_value=u_val,
                        anomaly_code="UPDATED_ORDER_INDETERMINATE",
                        diagnostic_message="updated_at valid but created_at failed parsing",
                    ))

            # ---------------------------------------------------------
            # Table 6: collection_items (added_at)
            # ---------------------------------------------------------
            cur.execute("SELECT rowid, added_at FROM collection_items;")
            for r in cur.fetchall():
                total_scanned += 1
                val = r["added_at"]
                dt, cat, reason = normalize_to_utc(val, snapshot_now=snapshot_now)
                if cat == TimestampCategory.VALID_CANONICAL:
                    clean_count += 1
                elif cat in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                    info_dev_count += 1
                else:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="collection_items",
                        column_name="added_at",
                        row_id=r["rowid"],
                        raw_value=val,
                        anomaly_code=cat.name,
                        diagnostic_message=reason or "Invalid added_at",
                    ))

            # ---------------------------------------------------------
            # Table 7: app_settings (updated_at)
            # ---------------------------------------------------------
            cur.execute("SELECT rowid, key, updated_at FROM app_settings;")
            for r in cur.fetchall():
                total_scanned += 1
                val = r["updated_at"]
                dt, cat, reason = normalize_to_utc(val, snapshot_now=snapshot_now)
                if cat == TimestampCategory.VALID_CANONICAL:
                    clean_count += 1
                elif cat in (TimestampCategory.VALID_NONCANONICAL_OFFSET, TimestampCategory.VALID_NAIVE_ASSUMED_UTC):
                    info_dev_count += 1
                else:
                    anomalies.append(TimestampAnomalyRecord(
                        table_name="app_settings",
                        column_name="updated_at",
                        row_id=r["rowid"],
                        raw_value=val,
                        anomaly_code=cat.name,
                        diagnostic_message=reason or f"Invalid updated_at for key {r['key']}",
                    ))

            return GlobalTimestampAuditResult(
                total_rows_scanned=total_scanned,
                clean_timestamps_count=clean_count,
                informational_deviations_count=info_dev_count,
                anomalies_count=len(anomalies),
                anomalies=anomalies,
            )

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Session Details Table (§5.1, §8.1)
    # -----------------------------------------------------------------
    def get_session_details(
        self,
        start_utc: Optional[datetime] = None,
        end_utc: Optional[datetime] = None,
        snapshot_now: Optional[datetime] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[SessionDetailItem]:
        """
        Evaluate individual session details for tabular presentation.
        """
        def _query(conn: sqlite3.Connection) -> List[SessionDetailItem]:
            cand_start = None
            cand_end = None
            if start_utc is not None and end_utc is not None:
                cand_start, cand_end = compute_candidate_bounds(start_utc, end_utc)

            cur = conn.cursor()
            cur.execute("""
                SELECT
                    id, session_type, status, started_at, completed_at,
                    batch_size, delay_seconds,
                    total_requested, total_launched, total_failed, total_skipped
                FROM opening_sessions
                WHERE (:cand_start IS NULL OR started_at >= :cand_start)
                  AND (:cand_end IS NULL OR started_at < :cand_end)
                ORDER BY started_at DESC, id DESC;
            """, {"cand_start": cand_start, "cand_end": cand_end})

            items: List[SessionDetailItem] = []
            for s in cur.fetchall():
                started_raw = s["started_at"]
                dt_start, cat_start, _ = normalize_to_utc(started_raw, snapshot_now=snapshot_now)
                if dt_start is None or cat_start in (
                    TimestampCategory.INVALID_TIMESTAMP,
                    TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                ):
                    continue

                if start_utc is not None and end_utc is not None:
                    if not (start_utc <= dt_start < end_utc):
                        continue

                duration: Optional[float] = None
                comp_raw = s["completed_at"]
                if comp_raw:
                    dt_comp, cat_comp, _ = normalize_to_utc(comp_raw, snapshot_now=snapshot_now)
                    if dt_comp is not None and cat_comp not in (
                        TimestampCategory.INVALID_TIMESTAMP,
                        TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                    ):
                        if dt_comp >= dt_start:
                            duration = round((dt_comp - dt_start).total_seconds(), 2)

                items.append(SessionDetailItem(
                    session_id=s["id"],
                    session_type=s["session_type"] or "initial_batch",
                    status=s["status"] or "unknown",
                    started_at_str=started_raw,
                    completed_at_str=comp_raw,
                    duration_seconds=duration,
                    total_requested=s["total_requested"] or 0,
                    total_launched=s["total_launched"] or 0,
                    total_failed=s["total_failed"] or 0,
                    total_skipped=s["total_skipped"] or 0,
                    batch_size=s["batch_size"] or 0,
                    delay_seconds=float(s["delay_seconds"] or 0.0),
                ))
            return items

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Course Catalog Master Table
    # -----------------------------------------------------------------
    def get_course_catalog(
        self,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[CourseCatalogItem]:
        """
        Evaluate full course master catalog from opened_links.
        """
        def _query(conn: sqlite3.Connection) -> List[CourseCatalogItem]:
            cur = conn.cursor()
            cur.execute("""
                SELECT
                    canonical_url, original_url, opening_status, open_count,
                    first_opened_at, last_opened_at, is_favorite, tags, notes
                FROM opened_links
                ORDER BY last_opened_at DESC, canonical_url ASC;
            """)
            items: List[CourseCatalogItem] = []
            for r in cur.fetchall():
                c_url = r["canonical_url"]
                slug = extract_course_slug(c_url)
                items.append(CourseCatalogItem(
                    canonical_url=c_url,
                    original_url=r["original_url"],
                    course_slug=slug,
                    opening_status=r["opening_status"] or "unopened",
                    open_count=r["open_count"] or 0,
                    first_opened_at=r["first_opened_at"] or "",
                    last_opened_at=r["last_opened_at"] or "",
                    is_favorite=bool(r["is_favorite"]),
                    tags=r["tags"] or "",
                    notes=r["notes"] or "",
                ))
            return items

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Course Activity in Reporting Window
    # -----------------------------------------------------------------
    def get_course_activity(
        self,
        start_utc: Optional[datetime] = None,
        end_utc: Optional[datetime] = None,
        snapshot_now: Optional[datetime] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[CourseActivityItem]:
        """
        Evaluate course launch activity within reporting window from url_opening_events.
        """
        def _query(conn: sqlite3.Connection) -> List[CourseActivityItem]:
            cand_start = None
            cand_end = None
            if start_utc is not None and end_utc is not None:
                cand_start, cand_end = compute_candidate_bounds(start_utc, end_utc)

            cur = conn.cursor()
            cur.execute("""
                SELECT id, canonical_url, original_url, event_type, status, opened_at
                FROM url_opening_events
                WHERE (:cand_start IS NULL OR opened_at >= :cand_start)
                  AND (:cand_end IS NULL OR opened_at < :cand_end);
            """, {"cand_start": cand_start, "cand_end": cand_end})

            activity: Dict[str, Dict[str, Any]] = {}
            for row in cur.fetchall():
                if row["event_type"] == "legacy_summary":
                    continue

                raw_ts = row["opened_at"]
                dt_utc, cat, _ = normalize_to_utc(raw_ts, snapshot_now=snapshot_now)
                if dt_utc is None or cat in (
                    TimestampCategory.INVALID_TIMESTAMP,
                    TimestampCategory.UNREPRESENTABLE_OVERFLOW,
                ):
                    continue

                if start_utc is not None and end_utc is not None:
                    if not (start_utc <= dt_utc < end_utc):
                        continue

                c_url = row["canonical_url"]
                epoch_us = dt_to_utc_epoch_us(dt_utc)
                cls = classify_event(row["event_type"], row["status"])

                if c_url not in activity:
                    activity[c_url] = {
                        "canonical_url": c_url,
                        "original_url": row["original_url"],
                        "period_launches": 0,
                        "period_failures": 0,
                        "last_launched_at": raw_ts,
                        "latest_epoch_us": epoch_us,
                    }

                entry = activity[c_url]
                if cls == EventCategory.REQUESTS:
                    entry["period_launches"] += 1
                elif cls == EventCategory.FAILURES:
                    entry["period_failures"] += 1

                if epoch_us >= entry["latest_epoch_us"]:
                    entry["latest_epoch_us"] = epoch_us
                    entry["last_launched_at"] = raw_ts

            sorted_activity = sorted(
                activity.values(),
                key=lambda x: (-x["period_launches"], x["canonical_url"]),
            )

            return [
                CourseActivityItem(
                    canonical_url=a["canonical_url"],
                    original_url=a["original_url"],
                    period_launches=a["period_launches"],
                    period_failures=a["period_failures"],
                    last_launched_at=a["last_launched_at"],
                    latest_epoch_us=a["latest_epoch_us"],
                )
                for a in sorted_activity
            ]

        if conn is not None:
            return _query(conn)
        return self._execute_with_retry(_query)

    # -----------------------------------------------------------------
    # Query: Cohesive Multi-Tab Dashboard Snapshot Aggregation
    # -----------------------------------------------------------------
    def get_dashboard_snapshot(
        self,
        context: AnalyticsContext,
        cancel_check: Optional[Callable[[], bool]] = None,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ) -> AnalyticsDashboardSnapshot:
        """Public alias matching milestone planning terminology for fetch_dashboard_snapshot()."""
        return self.fetch_dashboard_snapshot(
            context=context,
            cancel_check=cancel_check,
            progress_callback=progress_callback,
        )

    def fetch_dashboard_snapshot(
        self,
        context: AnalyticsContext,
        cancel_check: Optional[Callable[[], bool]] = None,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ) -> AnalyticsDashboardSnapshot:
        """
        Execute full multi-tab dashboard aggregation under a single read-only WAL transaction.
        Enforces connection pinning, progress handler cancellation, and zero tearing.
        """
        if context is None or not isinstance(context, AnalyticsContext):
            raise TypeError("context must be an AnalyticsContext instance")
        if context.date_range_start_utc is not None:
            check_end = context.date_range_end_utc or context.snapshot_utc
            if context.date_range_start_utc > check_end:
                raise ValueError(
                    f"Invalid resolved date bounds: start ({context.date_range_start_utc}) > end ({check_end})"
                )

        t0 = time.perf_counter()

        def _snapshot_transaction(conn: sqlite3.Connection) -> AnalyticsDashboardSnapshot:
            # 1. Install SQLite VM progress handler (checks every 100 opcodes)
            def _progress_handler() -> int:
                if cancel_check and cancel_check():
                    return 1  # Interrupt statement
                return 0

            conn.set_progress_handler(_progress_handler, 100)
            cur = conn.cursor()
            try:
                cur.execute("BEGIN DEFERRED;")
                cur.execute("SELECT 1 FROM schema_meta LIMIT 1;")  # Pin M0 read-mark

                if cancel_check and cancel_check():
                    raise OperationCancelledError("Operation cancelled before execution.")

                # Resolve date bounds
                start_utc = context.date_range_start_utc or datetime(1970, 1, 1, tzinfo=timezone.utc)
                end_utc = context.date_range_end_utc or context.snapshot_utc

                # Stage 1: KPI Summary
                if progress_callback:
                    progress_callback(1, 8, "KPI Summary")
                if cancel_check and cancel_check():
                    raise OperationCancelledError("Cancelled at stage 1.")
                kpi = self.get_kpi_summary(
                    start_utc=context.date_range_start_utc,
                    end_utc=context.date_range_end_utc,
                    snapshot_now=context.snapshot_utc,
                    conn=conn,
                )

                # Stage 2: Daily Velocity
                if progress_callback:
                    progress_callback(2, 8, "Daily Velocity")
                if cancel_check and cancel_check():
                    raise OperationCancelledError("Cancelled at stage 2.")
                daily_vel = self.get_daily_velocity(
                    start_utc=start_utc,
                    end_utc=end_utc,
                    target_tz=context.reporting_tz,
                    snapshot_now=context.snapshot_utc,
                    conn=conn,
                )

                # Stage 3: Day of Week Distribution
                if progress_callback:
                    progress_callback(3, 8, "Day of Week Distribution")
                if cancel_check and cancel_check():
                    raise OperationCancelledError("Cancelled at stage 3.")
                dow_dict = self.get_day_of_week_distribution(
                    start_utc=start_utc,
                    end_utc=end_utc,
                    target_tz=context.reporting_tz,
                    snapshot_now=context.snapshot_utc,
                    conn=conn,
                )
                day_of_week = tuple(dow_dict[i] for i in range(7) if i in dow_dict)

                # Stage 4: Session Metrics
                if progress_callback:
                    progress_callback(4, 8, "Session Metrics")
                if cancel_check and cancel_check():
                    raise OperationCancelledError("Cancelled at stage 4.")
                sess_metrics = self.get_session_metrics(
                    start_utc=start_utc,
                    end_utc=end_utc,
                    snapshot_now=context.snapshot_utc,
                    conn=conn,
                )

                # Stage 5: Session Details
                if progress_callback:
                    progress_callback(5, 8, "Session Details")
                if cancel_check and cancel_check():
                    raise OperationCancelledError("Cancelled at stage 5.")
                sess_details = self.get_session_details(
                    start_utc=context.date_range_start_utc,
                    end_utc=context.date_range_end_utc,
                    snapshot_now=context.snapshot_utc,
                    conn=conn,
                )

                # Stage 6: Course Catalog & Activity
                if progress_callback:
                    progress_callback(6, 8, "Course Catalog & Activity")
                if cancel_check and cancel_check():
                    raise OperationCancelledError("Cancelled at stage 6.")
                course_cat = self.get_course_catalog(conn=conn)
                course_act = self.get_course_activity(
                    start_utc=start_utc,
                    end_utc=end_utc,
                    snapshot_now=context.snapshot_utc,
                    conn=conn,
                )

                # Stage 7: Failure Hotspots
                if progress_callback:
                    progress_callback(7, 8, "Failure Hotspots")
                if cancel_check and cancel_check():
                    raise OperationCancelledError("Cancelled at stage 7.")
                hotspots_items, _ = self.get_failure_hotspots(
                    start_utc=start_utc,
                    end_utc=end_utc,
                    limit=1000,
                    offset=0,
                    session_type=context.session_type_filter,
                    snapshot_now=context.snapshot_utc,
                    conn=conn,
                )

                # Stage 8: Collections & Anomaly Audit
                if progress_callback:
                    progress_callback(8, 8, "Collections & Anomaly Audit")
                if cancel_check and cancel_check():
                    raise OperationCancelledError("Cancelled at stage 8.")
                coll_dist = self.get_collection_distribution(conn=conn)
                anom_audit = self.audit_global_timestamps(
                    snapshot_now=context.snapshot_utc,
                    conn=conn,
                )

                cur.execute("COMMIT;")
                elapsed_ms = (time.perf_counter() - t0) * 1000.0

                return AnalyticsDashboardSnapshot(
                    context=context,
                    kpi=kpi,
                    daily_velocity=tuple(daily_vel),
                    day_of_week=day_of_week,
                    session_metrics=sess_metrics,
                    sessions=tuple(sess_details),
                    failure_hotspots=tuple(hotspots_items),
                    course_catalog=tuple(course_cat),
                    course_activity=tuple(course_act),
                    collection_distribution=tuple(coll_dist),
                    anomaly_audit=anom_audit,
                    generation=0,
                    elapsed_ms=round(elapsed_ms, 2),
                )
            except sqlite3.OperationalError as e:
                # Catch SQLITE_INTERRUPT (code 9)
                if getattr(e, "sqlite_errorcode", None) == 9:
                    try:
                        cur.execute("ROLLBACK;")
                    except Exception:
                        pass
                    raise OperationCancelledError("Analytics query interrupted by user cancellation.") from e
                try:
                    cur.execute("ROLLBACK;")
                except Exception:
                    pass
                raise
            except OperationCancelledError:
                try:
                    cur.execute("ROLLBACK;")
                except Exception:
                    pass
                raise
            except Exception:
                try:
                    cur.execute("ROLLBACK;")
                except Exception:
                    pass
                raise
            finally:
                try:
                    conn.set_progress_handler(None, 0)
                except Exception:
                    pass

        return self._execute_with_retry(_snapshot_transaction)
