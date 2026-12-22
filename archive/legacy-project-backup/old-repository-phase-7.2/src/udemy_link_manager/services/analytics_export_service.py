"""
udemy_link_manager/services/analytics_export_service.py — Analytics CSV Export Service
====================================================================================

Phase 5, Milestone 5.1 & 5.1.1: Multi-Table CSV Analytics Exporter.
Serializes an AnalyticsDashboardSnapshot into a standard ZIP package containing 9
dedicated CSV domain tables and a descriptive metadata manifest.

Features:
- RFC 4180 compliant CSV generation using standard library `csv` module.
- UTF-8 with BOM (`utf-8-sig`) encoding for seamless Microsoft Excel compatibility.
- Defense-in-depth mitigation against CSV Formula Injection (CWE-1236) covering ASCII,
  Unicode whitespace, and BOM prefixes.
- Documented, reversible NULL-sentinel convention (\\N for null, "" for empty string,
  escaping literal \\N as \\\\N).
- Race-safe atomic archive creation with platform-exclusive publication and rollback.
- Byte-for-byte reproducible ZIP archives via normalized ZipInfo timestamps and manifest.
- Strict data completeness preserving all authoritative DTO fields.
- Zero dependency on GUI widgets or production database connections.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import uuid
import zipfile

from udemy_link_manager.services.analytics_service import (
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

# Characters that trigger spreadsheet formula evaluation in Excel/LibreOffice/Calc
FORMULA_PREFIXES: Tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")

# ASCII and Unicode whitespace characters (including BOM) stripped to detect hidden formula prefixes
WHITESPACE_CHARS: str = (
    " \t\r\n\f\v"
    "\u0085"  # Next Line (NEL, U+0085)
    "\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000\ufeff"
)

# Documented NULL sentinel convention (PostgreSQL/MySQL COPY standard)
NULL_SENTINEL: str = r"\N"
ESCAPED_NULL_SENTINEL: str = r"\\N"

# Deterministic member file ordering within the ZIP archive
ZIP_MEMBER_ORDER: Tuple[str, ...] = (
    "export_metadata.txt",
    "kpi_summary.csv",
    "daily_velocity.csv",
    "day_of_week_distribution.csv",
    "sessions_detail.csv",
    "failure_hotspots.csv",
    "course_catalog.csv",
    "course_activity.csv",
    "collection_distribution.csv",
    "timestamp_anomalies.csv",
)

UTF8_BOM: bytes = b"\xef\xbb\xbf"


def sanitize_csv_string(value: Optional[str]) -> str:
    """
    Sanitize an untrusted text value against CSV formula injection (CWE-1236)
    and apply reversible NULL-sentinel encoding.

    Null Semantics:
    - If value is None, returns standard database NULL sentinel r"\\N".
    - If value is empty string "", returns "".
    - If value is literal r"\\N" or a sequence of backslashes before 'N' (matching r"^\\\\+N$"),
      escapes it with a leading backslash (e.g. r"\\N" becomes r"\\\\N", r"\\\\N" becomes r"\\\\\\N")
      to guarantee complete reversibility and differentiate nulls from literal sentinel strings.

    Spreadsheet Formula Injection Mitigation (CWE-1236):
    - Formula Triggers (FORMULA_PREFIXES): '=', '+', '-', '@', '\\t', '\\r'.
    - Stripped Whitespace (WHITESPACE_CHARS):
        - ASCII: ' ' (0x20), '\\t' (0x09), '\\n' (0x0A), '\\v' (0x0B), '\\f' (0x0C), '\\r' (0x0D)
        - Unicode: Next Line (U+0085), Non-Breaking Space (U+00A0), Ogham Space Mark (U+1680),
          En Quad through Hair Space (U+2000..U+200A), Line Separator (U+2028),
          Paragraph Separator (U+2029), Narrow No-Break Space (U+202F),
          Medium Mathematical Space (U+205F), Ideographic Space (U+3000),
          Zero-Width No-Break Space / BOM (U+FEFF).
    - If the raw string or its whitespace-stripped prefix starts with any formula trigger,
      prepends a single quote "'" to force spreadsheet engines (Excel, Calc, Sheets) to treat
      the cell content strictly as a literal text label and suppress formula evaluation.
    - Preserves all original characters without truncation.

    Limitations of CSV Formula Injection Mitigation:
    - Universal spreadsheet security cannot be claimed: CSV is plain text without in-band type metadata.
      Different spreadsheet applications, versions, and locale settings vary in command execution features.
    - The protective apostrophe is a visual/parsing directive for spreadsheet viewers. Downstream consumers
      reading raw CSV bytes will observe the leading apostrophe literally.
    - The transformation is non-injective (lossy): both '=1+1' (formula) and ''=1+1' (literal string starting
      with apostrophe) map to the cell value ''=1+1'. Therefore, no decoder can distinguish a protective apostrophe
      from a legitimate original leading apostrophe solely from the CSV text.
    """
    if value is None:
        return NULL_SENTINEL

    val_str = str(value)
    if not val_str:
        return ""

    # Reversible escaping for literal \N or \\N...
    if re.fullmatch(r"\\+N", val_str):
        val_str = "\\" + val_str

    # Formula injection mitigation
    stripped = val_str.lstrip(WHITESPACE_CHARS)
    if (val_str[0] in FORMULA_PREFIXES) or (stripped and stripped[0] in FORMULA_PREFIXES):
        return f"'{val_str}"

    return val_str


def decode_csv_value(cell: str, unescape_formula_quote: bool = False) -> Optional[str]:
    """
    Decode a CSV cell value, primarily restoring SQL NULL sentinels.

    Authoritative Reversibility Contract (unescape_formula_quote=False, default):
    - r"\\N" -> None (lossless restoration of SQL NULL)
    - "" -> "" (lossless restoration of empty string)
    - r"\\\\N" -> r"\\N" (lossless unescaping of literal sentinel)
    - r"^\\\\{2,}N$" -> one leading backslash removed (lossless sentinel unescaping)
    - All other strings -> returned verbatim as stored in the CSV.
      Guarantees zero data corruption: legitimate leading apostrophes (e.g. "'=1+1",
      "'+1-2", "''=1+1", "'Title") are strictly preserved.

    Optional Formula-Quote Unescaping (unescape_formula_quote=True):
    - If enabled and the cell starts with an apostrophe followed by a formula trigger character
      (or whitespace then formula trigger), the single leading apostrophe is stripped.
    - KNOWN LIMITATION & AMBIGUITY: Because standard CSV formula sanitization maps both "=1+1"
      and "'=1+1" to "'=1+1", this heuristic CANNOT distinguish a protective apostrophe from a
      legitimate original leading apostrophe. When enabled, legitimate strings starting with an
      apostrophe before a formula operator (e.g. "'=1+1") will have their apostrophe stripped.
      For lossless, non-corrupting data processing, keep unescape_formula_quote=False.
    """
    if cell == NULL_SENTINEL:
        return None
    if re.fullmatch(r"\\{2,}N", cell):
        return cell[1:]
    if unescape_formula_quote and cell.startswith("'") and len(cell) > 1:
        rest = cell[1:]
        stripped = rest.lstrip(WHITESPACE_CHARS)
        if (rest[0] in FORMULA_PREFIXES) or (stripped and stripped[0] in FORMULA_PREFIXES):
            return rest
    return cell


def format_raw_value(val: Any) -> str:
    """Format anomaly raw_value cleanly, distinguishing numbers, booleans, nulls, and untrusted strings."""
    if val is None:
        return NULL_SENTINEL
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    return sanitize_csv_string(str(val))


class AnalyticsCsvExporter:
    """
    Production-grade CSV export service for Link Manager Analytics.
    Serializes AnalyticsDashboardSnapshot instances into deterministic multi-table ZIP packages.
    """

    @classmethod
    def export_package(
        cls,
        snapshot: AnalyticsDashboardSnapshot,
        dest_path: Union[str, Path],
        overwrite: bool = False,
    ) -> Path:
        """
        Export full analytics snapshot to a multi-table ZIP package containing 9 CSV tables.

        Args:
            snapshot: Authoritative AnalyticsDashboardSnapshot to serialize.
            dest_path: Target filesystem path for the output ZIP archive.
            overwrite: If True, allows replacing an existing file. If False, raises FileExistsError.

        Returns:
            Resolved absolute Path to the generated ZIP package.

        Raises:
            FileExistsError: If destination file exists and overwrite is False.
            ValueError: If snapshot is None or invalid.
            IOError: If filesystem operations fail.
        """
        if snapshot is None:
            raise ValueError("AnalyticsDashboardSnapshot cannot be None.")

        target = Path(dest_path).resolve()
        if target.suffix.lower() != ".zip":
            target = target.with_suffix(".zip")

        if target.exists() and not overwrite:
            raise FileExistsError(f"Destination archive already exists: {target}")

        target.parent.mkdir(parents=True, exist_ok=True)

        # Atomic generation using a temporary file in the same parent directory
        temp_name = f"{target.name}.tmp_{uuid.uuid4().hex[:8]}"
        temp_path = target.parent / temp_name

        # Fixed normalized timestamp for byte-for-byte archive reproducibility
        dt = snapshot.context.snapshot_utc.astimezone(timezone.utc)
        year = max(1980, min(2099, dt.year))
        dt_tuple = (year, dt.month, dt.day, dt.hour, dt.minute, dt.second)

        try:
            with zipfile.ZipFile(temp_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                # 1. Metadata manifest
                cls._write_member(zf, "export_metadata.txt", cls._serialize_metadata(snapshot), dt_tuple)

                # 2. KPI Summary Table
                cls._write_member(zf, "kpi_summary.csv", cls._serialize_kpi_summary(snapshot), dt_tuple)

                # 3. Daily Velocity Table
                cls._write_member(zf, "daily_velocity.csv", cls._serialize_daily_velocity(snapshot), dt_tuple)

                # 4. Day of Week Distribution Table
                cls._write_member(zf, "day_of_week_distribution.csv", cls._serialize_day_of_week(snapshot), dt_tuple)

                # 5. Session History Details Table
                cls._write_member(zf, "sessions_detail.csv", cls._serialize_sessions_detail(snapshot), dt_tuple)

                # 6. Failure Hotspots Table
                cls._write_member(zf, "failure_hotspots.csv", cls._serialize_failure_hotspots(snapshot), dt_tuple)

                # 7. Course Catalog Table
                cls._write_member(zf, "course_catalog.csv", cls._serialize_course_catalog(snapshot), dt_tuple)

                # 8. Course Period Activity Table
                cls._write_member(zf, "course_activity.csv", cls._serialize_course_activity(snapshot), dt_tuple)

                # 9. Collection Distribution Table
                cls._write_member(zf, "collection_distribution.csv", cls._serialize_collection_distribution(snapshot), dt_tuple)

                # 10. Timestamp Anomalies Registry Table
                cls._write_member(zf, "timestamp_anomalies.csv", cls._serialize_timestamp_anomalies(snapshot), dt_tuple)

            # Atomic publication with race-safe no-overwrite guarantee
            cls._publish_atomic(temp_path, target, overwrite=overwrite)
            return target
        except Exception:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass
            raise

    # -------------------------------------------------------------------------
    # Internal Publication & Archive Helpers
    # -------------------------------------------------------------------------

    @classmethod
    def _publish_atomic(cls, temp_path: Path, target: Path, overwrite: bool) -> None:
        """
        Atomically publish the temporary archive to the target destination.

        - When overwrite=True: uses os.replace() to atomically overwrite target if it exists.
        - When overwrite=False: guarantees race-safe publication without TOCTOU window:
            - On Windows: os.rename() atomically moves and fails with FileExistsError if target exists.
            - On POSIX: os.link() atomically links and fails with FileExistsError if target exists,
              followed by os.unlink(temp_path).
        """
        if overwrite:
            os.replace(temp_path, target)
        else:
            if os.name == "nt":
                os.rename(temp_path, target)
            else:
                try:
                    os.link(temp_path, target)
                    os.unlink(temp_path)
                except FileExistsError:
                    raise

    @classmethod
    def _write_member(
        cls,
        zf: zipfile.ZipFile,
        member_name: str,
        data: bytes,
        dt_tuple: Tuple[int, int, int, int, int, int],
    ) -> None:
        """Write a member file with deterministic timestamps and permissions for reproducible ZIP archives."""
        zinfo = zipfile.ZipInfo(filename=member_name, date_time=dt_tuple)
        zinfo.compress_type = zipfile.ZIP_DEFLATED
        zinfo.create_system = 0
        zinfo.external_attr = 0o644 << 16
        zf.writestr(zinfo, data)

    @classmethod
    def _create_csv_buffer(cls, headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
        """Helper to serialize headers and rows into UTF-8 BOM encoded CSV bytes."""
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
        writer.writerow(headers)
        for row in rows:
            writer.writerow(row)
        csv_text = stream.getvalue()
        return UTF8_BOM + csv_text.encode("utf-8")

    @classmethod
    def _serialize_metadata(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        """Generate human-readable metadata text manifest."""
        ctx = snapshot.context
        audit = snapshot.anomaly_audit

        start_str = ctx.date_range_start_utc.isoformat() if ctx.date_range_start_utc else "None (All-Time)"
        end_str = ctx.date_range_end_utc.isoformat() if ctx.date_range_end_utc else "None (All-Time)"
        type_str = ctx.session_type_filter if ctx.session_type_filter else "None (All Types)"

        lines = [
            "UDEMY LINK MANAGER — ANALYTICS EXPORT METADATA",
            "===============================================",
            "Exporter: AnalyticsCsvExporter",
            "Exporter Version: 1.1.0",
            "Schema Version: 1.1.0",
            "Format: CSV Multi-Table Archive (ZIP)",
            "Encoding: UTF-8 with BOM (utf-8-sig)",
            f"Generation: {snapshot.generation}",
            f"Snapshot UTC: {ctx.snapshot_utc.isoformat()}",
            f"Reporting Timezone: {ctx.reporting_tz}",
            f"Date Range Start UTC: {start_str}",
            f"Date Range End UTC: {end_str}",
            f"Session Type Filter: {type_str}",
            f"Exported At UTC: {ctx.snapshot_utc.isoformat()}",
            f"Elapsed Query Time (ms): {snapshot.elapsed_ms:.2f}",
            "",
            "TABLE RECORD COUNTS:",
            "  kpi_summary.csv: 1 record",
            f"  daily_velocity.csv: {len(snapshot.daily_velocity)} records",
            f"  day_of_week_distribution.csv: {len(snapshot.day_of_week)} records",
            f"  sessions_detail.csv: {len(snapshot.sessions)} records",
            f"  failure_hotspots.csv: {len(snapshot.failure_hotspots)} records",
            f"  course_catalog.csv: {len(snapshot.course_catalog)} records",
            f"  course_activity.csv: {len(snapshot.course_activity)} records",
            f"  collection_distribution.csv: {len(snapshot.collection_distribution)} records",
            f"  timestamp_anomalies.csv: {len(audit.anomalies)} records",
            "",
            "INTEGRITY AUDIT SUMMARY:",
            f"  Total Rows Scanned: {audit.total_rows_scanned}",
            f"  Clean Timestamps: {audit.clean_timestamps_count}",
            f"  Informational Deviations: {audit.informational_deviations_count}",
            f"  Anomalies Flagged: {audit.anomalies_count}",
            "",
            "SECURITY NOTICE:",
            "  Formula Injection Protection (CWE-1236) is active.",
            "  Untrusted text cells beginning with '=', '+', '-', '@', '\\t', or '\\r' are prefixed with a single quote.",
            "",
            "NULL CONVENTION NOTICE:",
            "  SQL NULL values are serialized as standard PostgreSQL/MySQL '\\N' sentinels.",
            "  Empty strings are serialized as empty cells \"\". Literal '\\N' strings are escaped as '\\\\N'.",
        ]
        return "\r\n".join(lines).encode("utf-8")

    @classmethod
    def _serialize_kpi_summary(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        headers = [
            "total_courses",
            "opened_courses",
            "unopened_courses",
            "starred_courses",
            "launch_requests",
            "failed_launches",
            "legacy_count",
            "skipped_count",
            "anomaly_count",
            "dispatch_rate",
        ]
        k = snapshot.kpi
        rows = [
            [
                k.total_courses,
                k.opened_courses,
                k.unopened_courses,
                k.starred_courses,
                k.launch_requests,
                k.failed_launches,
                k.legacy_count,
                k.skipped_count,
                k.anomaly_count,
                f"{k.dispatch_rate:.2f}",
            ]
        ]
        return cls._create_csv_buffer(headers, rows)

    @classmethod
    def _serialize_daily_velocity(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        headers = ["date_str", "launch_requests", "failed_launches"]
        rows = [
            [it.date_str, it.launch_requests, it.failed_launches]
            for it in snapshot.daily_velocity
        ]
        return cls._create_csv_buffer(headers, rows)

    @classmethod
    def _serialize_day_of_week(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        headers = ["day_index", "day_name", "launch_requests", "failed_launches", "percentage"]
        rows = [
            [
                it.day_index,
                sanitize_csv_string(it.day_name),
                it.launch_requests,
                it.failed_launches,
                f"{it.percentage:.2f}",
            ]
            for it in snapshot.day_of_week
        ]
        return cls._create_csv_buffer(headers, rows)

    @classmethod
    def _serialize_sessions_detail(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        headers = [
            "session_id",
            "session_type",
            "status",
            "started_at_str",
            "completed_at_str",
            "duration_seconds",
            "total_requested",
            "total_launched",
            "total_failed",
            "total_skipped",
            "batch_size",
            "delay_seconds",
        ]
        rows = [
            [
                it.session_id,
                sanitize_csv_string(it.session_type),
                sanitize_csv_string(it.status),
                it.started_at_str,
                sanitize_csv_string(it.completed_at_str),
                f"{it.duration_seconds:.2f}" if it.duration_seconds is not None else NULL_SENTINEL,
                it.total_requested,
                it.total_launched,
                it.total_failed,
                it.total_skipped,
                it.batch_size,
                f"{it.delay_seconds:.2f}",
            ]
            for it in snapshot.sessions
        ]
        return cls._create_csv_buffer(headers, rows)

    @classmethod
    def _serialize_failure_hotspots(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        headers = [
            "canonical_url",
            "original_url",
            "failure_count",
            "latest_failure_at",
            "latest_error_message",
            "latest_epoch_us",
            "latest_id",
        ]
        rows = [
            [
                sanitize_csv_string(it.canonical_url),
                sanitize_csv_string(it.original_url),
                it.failure_count,
                it.latest_failure_at,
                sanitize_csv_string(it.latest_error_message),
                it.latest_epoch_us,
                it.latest_id,
            ]
            for it in snapshot.failure_hotspots
        ]
        return cls._create_csv_buffer(headers, rows)

    @classmethod
    def _serialize_course_catalog(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        headers = [
            "canonical_url",
            "original_url",
            "course_slug",
            "opening_status",
            "open_count",
            "first_opened_at",
            "last_opened_at",
            "is_favorite",
            "tags",
            "notes",
        ]
        rows = [
            [
                sanitize_csv_string(it.canonical_url),
                sanitize_csv_string(it.original_url),
                sanitize_csv_string(it.course_slug),
                sanitize_csv_string(it.opening_status),
                it.open_count,
                sanitize_csv_string(it.first_opened_at),
                sanitize_csv_string(it.last_opened_at),
                "true" if it.is_favorite else "false",
                sanitize_csv_string(it.tags),
                sanitize_csv_string(it.notes),
            ]
            for it in snapshot.course_catalog
        ]
        return cls._create_csv_buffer(headers, rows)

    @classmethod
    def _serialize_course_activity(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        headers = [
            "canonical_url",
            "original_url",
            "period_launches",
            "period_failures",
            "last_launched_at",
            "latest_epoch_us",
        ]
        rows = [
            [
                sanitize_csv_string(it.canonical_url),
                sanitize_csv_string(it.original_url),
                it.period_launches,
                it.period_failures,
                it.last_launched_at,
                it.latest_epoch_us,
            ]
            for it in snapshot.course_activity
        ]
        return cls._create_csv_buffer(headers, rows)

    @classmethod
    def _serialize_collection_distribution(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        headers = ["collection_id", "collection_name", "course_count"]
        rows = [
            [
                it.collection_id,
                sanitize_csv_string(it.collection_name),
                it.course_count,
            ]
            for it in snapshot.collection_distribution
        ]
        return cls._create_csv_buffer(headers, rows)

    @classmethod
    def _serialize_timestamp_anomalies(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        headers = [
            "table_name",
            "column_name",
            "row_id",
            "raw_value",
            "anomaly_code",
            "diagnostic_message",
        ]
        rows = [
            [
                sanitize_csv_string(it.table_name),
                sanitize_csv_string(it.column_name),
                it.row_id,
                format_raw_value(it.raw_value),
                sanitize_csv_string(it.anomaly_code),
                sanitize_csv_string(it.diagnostic_message),
            ]
            for it in snapshot.anomaly_audit.anomalies
        ]
        return cls._create_csv_buffer(headers, rows)
