"""
udemy_link_manager/services/analytics_json_export_service.py — Versioned JSON Analytics Exporter
=============================================================================================

Phase 5, Milestone 5.2: Versioned JSON Analytics Export Service.
Serializes an immutable AnalyticsDashboardSnapshot into a structured, versioned, and
deterministic JSON document conforming to Schema Version 1.0.0.

Features:
- Schema Version 1.0.0 with clear top-level hierarchy: schema_version, metadata, data.
- Strict JSON type and null preservation: None -> null, "" -> "", booleans, numbers.
- Zero CSV-specific leakages (no \\N sentinels, no formula-sanitizing apostrophes).
- Strict JSON compliance (rejects non-finite NaN, Infinity, -Infinity via allow_nan=False).
- Deterministic byte-for-byte serialization (stable keys, no wall-clock variance, trailing newline).
- Race-safe atomic filesystem publication with temporary sibling file and rollback.
- Complete data isolation: accepts pre-built snapshot, zero database access, zero mutation.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import uuid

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

SCHEMA_VERSION: str = "1.0.0"
EXPORTER_VERSION: str = "1.0.0"


def _format_iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """Format a timezone-aware UTC datetime to ISO-8601 string with explicit 'Z' UTC indicator."""
    if dt is None:
        return None
    utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_finite_float(val: Optional[float], field_name: str = "number") -> Optional[float]:
    """Validate that a float is finite (not NaN, +Infinity, or -Infinity)."""
    if val is None:
        return None
    if math.isnan(val) or math.isinf(val):
        raise ValueError(
            f"Non-finite floating-point value ({val}) in field '{field_name}' "
            "cannot be serialized to strict JSON."
        )
    return val


class AnalyticsJsonExporter:
    """
    Production-grade, versioned JSON export service for Link Manager Analytics.
    Serializes AnalyticsDashboardSnapshot instances into deterministic, schema-validated JSON documents.
    """

    SCHEMA_VERSION: str = SCHEMA_VERSION
    EXPORTER_VERSION: str = EXPORTER_VERSION

    # -------------------------------------------------------------------------
    # Public Export API
    # -------------------------------------------------------------------------

    @classmethod
    def export_to_dict(cls, snapshot: AnalyticsDashboardSnapshot) -> Dict[str, Any]:
        """
        Serialize an AnalyticsDashboardSnapshot into a structured Python dictionary
        conforming to Schema Version 1.0.0.

        Args:
            snapshot: Authoritative AnalyticsDashboardSnapshot to serialize.

        Returns:
            Dictionary matching the versioned JSON export schema.

        Raises:
            ValueError: If snapshot is None or contains non-finite floating-point values.
        """
        if snapshot is None:
            raise ValueError("AnalyticsDashboardSnapshot cannot be None.")

        metadata = cls._serialize_metadata(snapshot)
        data = {
            "kpi_summary": cls._serialize_kpi_summary(snapshot),
            "daily_velocity": cls._serialize_daily_velocity(snapshot),
            "day_of_week_distribution": cls._serialize_day_of_week(snapshot),
            "session_summary_metrics": cls._serialize_session_summary_metrics(snapshot),
            "sessions_detail": cls._serialize_sessions_detail(snapshot),
            "failure_hotspots": cls._serialize_failure_hotspots(snapshot),
            "course_catalog": cls._serialize_course_catalog(snapshot),
            "course_activity": cls._serialize_course_activity(snapshot),
            "collection_distribution": cls._serialize_collection_distribution(snapshot),
            "timestamp_anomalies": cls._serialize_timestamp_anomalies(snapshot),
            "global_timestamp_audit": cls._serialize_global_timestamp_audit(snapshot),
        }

        return {
            "schema_version": cls.SCHEMA_VERSION,
            "metadata": metadata,
            "data": data,
        }

    @classmethod
    def export_to_json(cls, snapshot: AnalyticsDashboardSnapshot, indent: int = 2) -> str:
        """
        Serialize an AnalyticsDashboardSnapshot into a deterministic JSON string.

        Args:
            snapshot: Authoritative AnalyticsDashboardSnapshot to serialize.
            indent: Indentation spaces for pretty-printing (default: 2).

        Returns:
            Formatted JSON string with trailing newline.
        """
        doc_dict = cls.export_to_dict(snapshot)
        json_str = json.dumps(
            doc_dict,
            ensure_ascii=False,
            indent=indent,
            allow_nan=False,
            separators=(",", ": "),
        )
        return json_str + "\n"

    @classmethod
    def export_to_bytes(cls, snapshot: AnalyticsDashboardSnapshot, indent: int = 2) -> bytes:
        """Serialize an AnalyticsDashboardSnapshot into deterministic UTF-8 encoded JSON bytes."""
        return cls.export_to_json(snapshot, indent=indent).encode("utf-8")

    @classmethod
    def export_file(
        cls,
        snapshot: AnalyticsDashboardSnapshot,
        dest_path: Union[str, Path],
        overwrite: bool = False,
        indent: int = 2,
    ) -> Path:
        """
        Export an AnalyticsDashboardSnapshot to a standalone JSON file atomically.

        Args:
            snapshot: Authoritative AnalyticsDashboardSnapshot to serialize.
            dest_path: Target filesystem path for the output JSON file.
            overwrite: If True, atomically replaces an existing file. If False, raises FileExistsError.
            indent: Indentation spaces for pretty-printing (default: 2).

        Returns:
            Resolved absolute Path to the generated JSON file.

        Raises:
            FileExistsError: If destination file exists and overwrite is False.
            ValueError: If snapshot is None or invalid.
            IOError: If filesystem operations fail.
        """
        if snapshot is None:
            raise ValueError("AnalyticsDashboardSnapshot cannot be None.")

        target = Path(dest_path).resolve()
        if target.suffix.lower() != ".json":
            target = target.with_suffix(".json")

        if target.exists() and not overwrite:
            raise FileExistsError(f"Destination file already exists: {target}")

        target.parent.mkdir(parents=True, exist_ok=True)

        temp_name = f"{target.name}.tmp_{uuid.uuid4().hex[:8]}"
        temp_path = target.parent / temp_name

        json_bytes = cls.export_to_bytes(snapshot, indent=indent)

        try:
            with open(temp_path, "wb") as f:
                f.write(json_bytes)
                f.flush()
                os.fsync(f.fileno())

            cls._publish_atomic(temp_path, target, overwrite=overwrite)
            return target
        except Exception:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass
            raise

    @classmethod
    def export_package(
        cls,
        snapshot: AnalyticsDashboardSnapshot,
        dest_path: Union[str, Path],
        overwrite: bool = False,
        indent: int = 2,
    ) -> Path:
        """Alias for export_file to maintain consistent signature across analytics exporters."""
        return cls.export_file(snapshot, dest_path, overwrite=overwrite, indent=indent)

    # -------------------------------------------------------------------------
    # Internal Publication Helper
    # -------------------------------------------------------------------------

    @classmethod
    def _publish_atomic(cls, temp_path: Path, target: Path, overwrite: bool) -> None:
        """
        Atomically publish the temporary file to target destination.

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

    # -------------------------------------------------------------------------
    # Internal Serialization Methods
    # -------------------------------------------------------------------------

    @classmethod
    def _serialize_metadata(cls, snapshot: AnalyticsDashboardSnapshot) -> Dict[str, Any]:
        """Generate structured metadata block grounded in the snapshot."""
        ctx = snapshot.context
        audit = snapshot.anomaly_audit

        return {
            "exporter": "AnalyticsJsonExporter",
            "exporter_version": cls.EXPORTER_VERSION,
            "schema_version": cls.SCHEMA_VERSION,
            "format": "JSON Analytics Document",
            "generation": snapshot.generation,
            "snapshot_utc": _format_iso_utc(ctx.snapshot_utc),
            "reporting_timezone": str(ctx.reporting_tz),
            "date_range_start_utc": _format_iso_utc(ctx.date_range_start_utc),
            "date_range_end_utc": _format_iso_utc(ctx.date_range_end_utc),
            "session_type_filter": ctx.session_type_filter,
            "elapsed_ms": _validate_finite_float(snapshot.elapsed_ms, "elapsed_ms"),
            "record_counts": {
                "kpi_summary": 1,
                "daily_velocity": len(snapshot.daily_velocity),
                "day_of_week_distribution": len(snapshot.day_of_week),
                "session_summary_metrics": 1,
                "sessions_detail": len(snapshot.sessions),
                "failure_hotspots": len(snapshot.failure_hotspots),
                "course_catalog": len(snapshot.course_catalog),
                "course_activity": len(snapshot.course_activity),
                "collection_distribution": len(snapshot.collection_distribution),
                "timestamp_anomalies": len(audit.anomalies),
            },
            "integrity_audit_summary": {
                "total_rows_scanned": audit.total_rows_scanned,
                "clean_timestamps_count": audit.clean_timestamps_count,
                "informational_deviations_count": audit.informational_deviations_count,
                "anomalies_count": audit.anomalies_count,
            },
            "notice": "This document is a read-only representation of the supplied AnalyticsDashboardSnapshot.",
        }

    @classmethod
    def _serialize_kpi_summary(cls, snapshot: AnalyticsDashboardSnapshot) -> Dict[str, Any]:
        k = snapshot.kpi
        return {
            "total_courses": k.total_courses,
            "opened_courses": k.opened_courses,
            "unopened_courses": k.unopened_courses,
            "starred_courses": k.starred_courses,
            "launch_requests": k.launch_requests,
            "failed_launches": k.failed_launches,
            "legacy_count": k.legacy_count,
            "skipped_count": k.skipped_count,
            "anomaly_count": k.anomaly_count,
            "dispatch_rate": _validate_finite_float(k.dispatch_rate, "dispatch_rate"),
        }

    @classmethod
    def _serialize_daily_velocity(cls, snapshot: AnalyticsDashboardSnapshot) -> List[Dict[str, Any]]:
        return [
            {
                "date_str": it.date_str,
                "launch_requests": it.launch_requests,
                "failed_launches": it.failed_launches,
            }
            for it in snapshot.daily_velocity
        ]

    @classmethod
    def _serialize_day_of_week(cls, snapshot: AnalyticsDashboardSnapshot) -> List[Dict[str, Any]]:
        return [
            {
                "day_index": it.day_index,
                "day_name": it.day_name,
                "launch_requests": it.launch_requests,
                "failed_launches": it.failed_launches,
                "percentage": _validate_finite_float(it.percentage, "percentage"),
            }
            for it in snapshot.day_of_week
        ]

    @classmethod
    def _serialize_session_summary_metrics(cls, snapshot: AnalyticsDashboardSnapshot) -> Dict[str, Any]:
        m = snapshot.session_metrics
        return {
            "total_sessions": m.total_sessions,
            "completed_sessions": m.completed_sessions,
            "stopped_sessions": m.stopped_sessions,
            "interrupted_sessions": m.interrupted_sessions,
            "in_progress_sessions": m.in_progress_sessions,
            "other_sessions": m.other_sessions,
            "avg_duration_seconds": _validate_finite_float(m.avg_duration_seconds, "avg_duration_seconds"),
            "avg_configured_batch_size": _validate_finite_float(m.avg_configured_batch_size, "avg_configured_batch_size"),
            "avg_actual_attempted": _validate_finite_float(m.avg_actual_attempted, "avg_actual_attempted"),
            "total_requested": m.total_requested,
            "total_launched": m.total_launched,
            "total_failed": m.total_failed,
            "total_skipped": m.total_skipped,
        }

    @classmethod
    def _serialize_sessions_detail(cls, snapshot: AnalyticsDashboardSnapshot) -> List[Dict[str, Any]]:
        return [
            {
                "session_id": it.session_id,
                "session_type": it.session_type,
                "status": it.status,
                "started_at_str": it.started_at_str,
                "completed_at_str": it.completed_at_str,
                "duration_seconds": _validate_finite_float(it.duration_seconds, "duration_seconds"),
                "total_requested": it.total_requested,
                "total_launched": it.total_launched,
                "total_failed": it.total_failed,
                "total_skipped": it.total_skipped,
                "batch_size": it.batch_size,
                "delay_seconds": _validate_finite_float(it.delay_seconds, "delay_seconds"),
            }
            for it in snapshot.sessions
        ]

    @classmethod
    def _serialize_failure_hotspots(cls, snapshot: AnalyticsDashboardSnapshot) -> List[Dict[str, Any]]:
        return [
            {
                "canonical_url": it.canonical_url,
                "original_url": it.original_url,
                "failure_count": it.failure_count,
                "latest_failure_at": it.latest_failure_at,
                "latest_error_message": it.latest_error_message,
                "latest_epoch_us": it.latest_epoch_us,
                "latest_id": it.latest_id,
            }
            for it in snapshot.failure_hotspots
        ]

    @classmethod
    def _serialize_course_catalog(cls, snapshot: AnalyticsDashboardSnapshot) -> List[Dict[str, Any]]:
        return [
            {
                "canonical_url": it.canonical_url,
                "original_url": it.original_url,
                "course_slug": it.course_slug,
                "opening_status": it.opening_status,
                "open_count": it.open_count,
                "first_opened_at": it.first_opened_at,
                "last_opened_at": it.last_opened_at,
                "is_favorite": it.is_favorite,
                "tags": it.tags,
                "notes": it.notes,
            }
            for it in snapshot.course_catalog
        ]

    @classmethod
    def _serialize_course_activity(cls, snapshot: AnalyticsDashboardSnapshot) -> List[Dict[str, Any]]:
        return [
            {
                "canonical_url": it.canonical_url,
                "original_url": it.original_url,
                "period_launches": it.period_launches,
                "period_failures": it.period_failures,
                "last_launched_at": it.last_launched_at,
                "latest_epoch_us": it.latest_epoch_us,
            }
            for it in snapshot.course_activity
        ]

    @classmethod
    def _serialize_collection_distribution(cls, snapshot: AnalyticsDashboardSnapshot) -> List[Dict[str, Any]]:
        return [
            {
                "collection_id": it.collection_id,
                "collection_name": it.collection_name,
                "course_count": it.course_count,
            }
            for it in snapshot.collection_distribution
        ]

    @classmethod
    def _serialize_anomaly_record(cls, record: TimestampAnomalyRecord) -> Dict[str, Any]:
        raw_val = record.raw_value
        if isinstance(raw_val, float):
            raw_val = _validate_finite_float(raw_val, "raw_value")

        return {
            "table_name": record.table_name,
            "column_name": record.column_name,
            "row_id": record.row_id,
            "raw_value": raw_val,
            "anomaly_code": record.anomaly_code,
            "diagnostic_message": record.diagnostic_message,
        }

    @classmethod
    def _serialize_timestamp_anomalies(cls, snapshot: AnalyticsDashboardSnapshot) -> List[Dict[str, Any]]:
        return [
            cls._serialize_anomaly_record(it)
            for it in snapshot.anomaly_audit.anomalies
        ]

    @classmethod
    def _serialize_global_timestamp_audit(cls, snapshot: AnalyticsDashboardSnapshot) -> Dict[str, Any]:
        audit = snapshot.anomaly_audit
        return {
            "total_rows_scanned": audit.total_rows_scanned,
            "clean_timestamps_count": audit.clean_timestamps_count,
            "informational_deviations_count": audit.informational_deviations_count,
            "anomalies_count": audit.anomalies_count,
            "anomalies": [
                cls._serialize_anomaly_record(it)
                for it in audit.anomalies
            ],
        }
