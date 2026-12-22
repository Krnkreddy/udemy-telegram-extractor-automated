"""
tests/test_link_manager/test_cand09_custom_date_range.py
========================================================

Focused verification suite for CAND-09 (Milestone 6.5):
Analytics Custom Date-Range Filtering & Visualization Polish.

Uses temporary SQLite databases, deterministic UTC/local timestamps, and
offscreen Qt widgets exclusively.
"""

from __future__ import annotations

import json
import os
import sqlite3
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import List, Tuple
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDate, QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.services.analytics_export_service import AnalyticsCsvExporter
from udemy_link_manager.services.analytics_json_export_service import AnalyticsJsonExporter
from udemy_link_manager.services.analytics_pdf_export_service import AnalyticsPdfExporter
from udemy_link_manager.services.analytics_service import (
    AnalyticsContext,
    AnalyticsService,
    DailyVelocityItem,
    custom_calendar_range_to_utc,
)
from udemy_link_manager.ui.analytics_charts import DailyVelocityBarChart
from udemy_link_manager.ui.analytics_dialog import AnalyticsDashboardDialog


@pytest.fixture(autouse=True)
def ensure_qapp(qapp):
    """Ensure offscreen QApplication is active for all UI & PDF tests."""
    yield qapp


def _seed_event(
    db_path: Path,
    canonical_url: str,
    opened_at_iso: str,
    status: str = "launch_requested",
    event_type: str = "initial_batch",
    error_message: str | None = None,
    session_id: int | None = None,
) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO opened_links (
                canonical_url, original_url, source_file,
                first_opened_at, last_opened_at, opening_status, open_count
            ) VALUES (?, ?, 'test_src', ?, ?, 'opened', 1);
            """,
            (canonical_url, canonical_url, opened_at_iso, opened_at_iso),
        )
        conn.execute(
            """
            INSERT INTO url_opening_events (
                session_id, canonical_url, original_url, opened_at,
                event_type, status, error_message, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL);
            """,
            (session_id, canonical_url, canonical_url, opened_at_iso, event_type, status, error_message),
        )
        conn.commit()
    finally:
        conn.close()


def _seed_session(db_path: Path, started_at_iso: str, completed_at_iso: str, status: str = "completed") -> int:
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.execute(
            """
            INSERT INTO opening_sessions (
                started_at, completed_at, heartbeat_at, session_type, status,
                batch_size, delay_seconds, total_requested, total_launched, total_failed, total_skipped
            ) VALUES (?, ?, ?, 'initial_batch', ?, 5, 1.0, 1, 1, 0, 0);
            """,
            (started_at_iso, completed_at_iso, completed_at_iso, status),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _make_seeded_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "cand09_analytics.sqlite3"
    TrackingDatabase(db_path=db_path)  # Initialize Schema V2 cleanly
    return db_path


# -----------------------------------------------------------------------------
# 1. Pure Boundary Conversion, Leap-Day, Month/Year, Overflow & End-of-Day
# -----------------------------------------------------------------------------


def test_custom_calendar_range_to_utc_same_day_month_year_and_leap_day():
    # Same-day UTC -> [00:00:00Z, next_day 00:00:00Z)
    s, e = custom_calendar_range_to_utc(date(2026, 11, 15), date(2026, 11, 15), timezone.utc)
    assert s == datetime(2026, 11, 15, 0, 0, 0, tzinfo=timezone.utc)
    assert e == datetime(2026, 11, 16, 0, 0, 0, tzinfo=timezone.utc)

    # Month boundary (Jan 31 -> Feb 1, non-leap Feb 28 -> Mar 1)
    ms, me = custom_calendar_range_to_utc(date(2026, 1, 31), date(2026, 2, 28), timezone.utc)
    assert ms == datetime(2026, 1, 31, 0, 0, 0, tzinfo=timezone.utc)
    assert me == datetime(2026, 3, 1, 0, 0, 0, tzinfo=timezone.utc)

    # Year boundary
    ys, ye = custom_calendar_range_to_utc(date(2026, 12, 31), date(2027, 1, 1), timezone.utc)
    assert ys == datetime(2026, 12, 31, 0, 0, 0, tzinfo=timezone.utc)
    assert ye == datetime(2027, 1, 2, 0, 0, 0, tzinfo=timezone.utc)

    # Leap day exact boundary (2024-02-29)
    ls, le = custom_calendar_range_to_utc(date(2024, 2, 29), date(2024, 2, 29), timezone.utc)
    assert ls == datetime(2024, 2, 29, 0, 0, 0, tzinfo=timezone.utc)
    assert le == datetime(2024, 3, 1, 0, 0, 0, tzinfo=timezone.utc)

    # Extreme date.max handled safely without unhandled OverflowError
    xs, xe = custom_calendar_range_to_utc(date(9999, 12, 30), date(9999, 12, 31), timezone.utc)
    assert xs == datetime(9999, 12, 30, 0, 0, 0, tzinfo=timezone.utc)
    assert xe == datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)


def test_custom_calendar_range_to_utc_timezone_dst_and_reversed_rejection():
    # +05:30 local day 2026-11-10 -> [2026-11-09T18:30:00Z, 2026-11-10T18:30:00Z)
    ist = ZoneInfo("Asia/Kolkata")
    s_ist, e_ist = custom_calendar_range_to_utc(date(2026, 11, 10), date(2026, 11, 10), ist)
    assert s_ist == datetime(2026, 11, 9, 18, 30, 0, tzinfo=timezone.utc)
    assert e_ist == datetime(2026, 11, 10, 18, 30, 0, tzinfo=timezone.utc)

    # DST transition day in America/New_York (2026-11-01 fall-back 25-hour day)
    ny = ZoneInfo("America/New_York")
    s_ny, e_ny = custom_calendar_range_to_utc(date(2026, 11, 1), date(2026, 11, 1), ny)
    assert s_ny == datetime(2026, 11, 1, 4, 0, 0, tzinfo=timezone.utc)  # EDT (-04:00)
    assert e_ny == datetime(2026, 11, 2, 5, 0, 0, tzinfo=timezone.utc)  # EST (-05:00)
    assert (e_ny - s_ny) == timedelta(hours=25)

    # Reversed dates raise predictable ValueError
    with pytest.raises(ValueError, match="cannot be after"):
        custom_calendar_range_to_utc(date(2026, 11, 15), date(2026, 11, 10), timezone.utc)


# -----------------------------------------------------------------------------
# 2. AnalyticsService End-of-Day, Timezone Bucketing, Empty Ranges & Aliasing
# -----------------------------------------------------------------------------


def test_analytics_service_inclusive_end_of_day_leap_year_and_timezone(tmp_path: Path):
    db_path = _make_seeded_db(tmp_path)

    # Boundary timestamps around 2024-02-29 (leap day)
    _seed_event(db_path, "https://www.udemy.com/course/before/", "2024-02-28T23:59:59.999999+00:00")
    s_leap = _seed_session(db_path, "2024-02-29T00:00:00.000000+00:00", "2024-02-29T00:05:00+00:00")
    _seed_event(db_path, "https://www.udemy.com/course/leap-start/", "2024-02-29T00:00:00.000000+00:00", session_id=s_leap)
    _seed_event(db_path, "https://www.udemy.com/course/leap-eod/", "2024-02-29T23:59:59.999999+00:00", status="launch_failed", error_message="timeout", session_id=s_leap)
    _seed_event(db_path, "https://www.udemy.com/course/after/", "2024-03-01T00:00:00.000000+00:00")

    svc = AnalyticsService(db_path)
    start_utc, end_utc = custom_calendar_range_to_utc(date(2024, 2, 29), date(2024, 2, 29), timezone.utc)
    ctx = AnalyticsContext(
        snapshot_utc=datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc),
        reporting_tz=ZoneInfo("UTC"),
        date_range_start_utc=start_utc,
        date_range_end_utc=end_utc,
    )

    # get_dashboard_snapshot alias returns identical cohesive snapshot to fetch_dashboard_snapshot
    snap = svc.get_dashboard_snapshot(ctx)
    assert snap.kpi.launch_requests == 1
    assert snap.kpi.failed_launches == 1
    assert len(snap.daily_velocity) == 1
    assert snap.daily_velocity[0].date_str == "2024-02-29"
    assert snap.daily_velocity[0].launch_requests == 1
    assert snap.daily_velocity[0].failed_launches == 1
    assert len(snap.sessions) == 1
    assert snap.session_metrics.total_sessions == 1
    assert len(snap.failure_hotspots) == 1
    assert "leap-eod" in snap.failure_hotspots[0].canonical_url
    assert {item.canonical_url for item in snap.course_activity} == {
        "https://www.udemy.com/course/leap-start/",
        "https://www.udemy.com/course/leap-eod/",
    }


def test_analytics_service_non_utc_timezone_alignment_and_empty_range(tmp_path: Path):
    db_path = _make_seeded_db(tmp_path)
    # 2026-11-09T19:00:00Z is 2026-11-10 00:30:00+05:30 in Asia/Kolkata -> MUST appear in 2026-11-10 IST!
    _seed_event(db_path, "https://www.udemy.com/course/ist-day/", "2026-11-09T19:00:00+00:00")
    # 2026-11-10T18:30:00Z is 2026-11-11 00:00:00+05:30 in Asia/Kolkata -> MUST be excluded from 2026-11-10 IST!
    _seed_event(db_path, "https://www.udemy.com/course/ist-next/", "2026-11-10T18:30:00+00:00")

    svc = AnalyticsService(db_path)
    ist = ZoneInfo("Asia/Kolkata")
    start_utc, end_utc = custom_calendar_range_to_utc(date(2026, 11, 10), date(2026, 11, 10), ist)
    snap = svc.get_dashboard_snapshot(
        AnalyticsContext(
            snapshot_utc=datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc),
            reporting_tz=ist,
            date_range_start_utc=start_utc,
            date_range_end_utc=end_utc,
        )
    )
    assert snap.kpi.launch_requests == 1
    assert [d.date_str for d in snap.daily_velocity] == ["2026-11-10"]
    assert {item.canonical_url for item in snap.course_activity} == {"https://www.udemy.com/course/ist-day/"}

    # Empty custom range in 2025 -> clean zeros with no errors
    es, ee = custom_calendar_range_to_utc(date(2025, 6, 1), date(2025, 6, 30), timezone.utc)
    empty_snap = svc.get_dashboard_snapshot(
        AnalyticsContext(
            snapshot_utc=datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc),
            reporting_tz=ZoneInfo("UTC"),
            date_range_start_utc=es,
            date_range_end_utc=ee,
        )
    )
    assert empty_snap.kpi.launch_requests == 0
    assert empty_snap.kpi.failed_launches == 0
    assert empty_snap.daily_velocity == ()
    assert empty_snap.sessions == ()
    assert empty_snap.failure_hotspots == ()
    assert empty_snap.course_activity == ()

    # Invalid start > snapshot_utc when end is None fails safely and predictably
    with pytest.raises(ValueError, match="Invalid resolved date bounds"):
        svc.fetch_dashboard_snapshot(
            AnalyticsContext(
                snapshot_utc=datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc),
                reporting_tz=ZoneInfo("UTC"),
                date_range_start_utc=datetime(2026, 12, 5, 0, 0, 0, tzinfo=timezone.utc),
                date_range_end_utc=None,
            )
        )


# -----------------------------------------------------------------------------
# 3. Dashboard UI Workflow: Init, Validation, Cancellation, Apply, Refresh, Presets
# -----------------------------------------------------------------------------


def test_dashboard_custom_date_range_ui_validation_cancel_apply_refresh_and_presets(tmp_path: Path):
    db_path = _make_seeded_db(tmp_path)
    _seed_event(db_path, "https://www.udemy.com/course/c1/", "2026-11-12T10:00:00+00:00")
    _seed_event(db_path, "https://www.udemy.com/course/c2/", "2026-11-28T23:59:59+00:00")

    dlg = AnalyticsDashboardDialog(db_path=db_path)
    try:
        # Wait briefly for initial load
        deadline = datetime.now(timezone.utc) + timedelta(seconds=3)
        while dlg._is_loading and datetime.now(timezone.utc) < deadline:
            QApplication.processEvents()

        # Verify Custom Date Range option exists while default preset remains Last 30 Days
        idx_custom = dlg.combo_date_range.findData("custom")
        assert idx_custom >= 0
        assert "Custom Date Range" in dlg.combo_date_range.itemText(idx_custom)
        assert dlg.combo_date_range.currentData() == "last_30_days"
        assert dlg.custom_range_bar.isHidden() is True

        dlg.coordinator.refresh = MagicMock(return_value=10)
        initial_snapshot = dlg._last_snapshot

        # 1. Selecting "Custom Date Range..." opens inline pickers without dispatching query yet
        dlg.combo_date_range.setCurrentIndex(idx_custom)
        assert dlg.custom_range_bar.isHidden() is False
        assert dlg.coordinator.refresh.call_count == 0
        assert dlg._last_applied_range_key == "last_30_days"

        # 2. Reversed dates show validation warning, disable Apply, and block acceptance
        dlg.date_start_edit.setDate(QDate(2026, 11, 20))
        dlg.date_end_edit.setDate(QDate(2026, 11, 10))
        assert dlg.btn_apply_custom_range.isEnabled() is False
        assert dlg.lbl_custom_range_validation.isHidden() is False
        assert "cannot be after" in dlg.lbl_custom_range_validation.text()
        assert dlg.apply_custom_date_range() is False
        assert dlg.coordinator.refresh.call_count == 0
        assert dlg._last_snapshot is initial_snapshot

        # 3. Cancelled selection reverts cleanly without disturbing displayed dashboard
        dlg.btn_cancel_custom_range.click()
        assert dlg.combo_date_range.currentData() == "last_30_days"
        assert dlg.custom_range_bar.isHidden() is True
        assert dlg.lbl_custom_range_validation.isHidden() is True
        assert dlg.coordinator.refresh.call_count == 0
        assert dlg._last_snapshot is initial_snapshot

        # 4. Valid custom selection (2026-11-10 to 2026-11-15 in UTC) applies & propagates exact bounds
        dlg.combo_timezone.setCurrentIndex(dlg.combo_timezone.findData("utc"))
        dlg.coordinator.refresh.reset_mock()

        dlg.combo_date_range.setCurrentIndex(idx_custom)
        dlg.date_start_edit.setDate(QDate(2026, 11, 10))
        dlg.date_end_edit.setDate(QDate(2026, 11, 15))
        assert dlg.btn_apply_custom_range.isEnabled() is True
        assert dlg.lbl_custom_range_validation.isHidden() is True

        dlg.btn_apply_custom_range.click()
        assert dlg.coordinator.refresh.call_count == 1
        ctx_applied = dlg.coordinator.refresh.call_args[0][0]
        assert ctx_applied.date_range_start_utc == datetime(2026, 11, 10, 0, 0, 0, tzinfo=timezone.utc)
        assert ctx_applied.date_range_end_utc == datetime(2026, 11, 16, 0, 0, 0, tzinfo=timezone.utc)
        assert dlg.lbl_active_custom_range.text() == "(2026-11-10 to 2026-11-15)"

        # 5. Editing draft dates while custom is already active and clicking Cancel preserves applied dates
        dlg.date_start_edit.setDate(QDate(2026, 12, 1))
        dlg.date_end_edit.setDate(QDate(2026, 12, 2))
        dlg.btn_cancel_custom_range.click()
        assert dlg.date_start_edit.date() == QDate(2026, 11, 10)
        assert dlg.date_end_edit.date() == QDate(2026, 11, 15)
        assert dlg.coordinator.refresh.call_count == 1  # No extra refresh on cancel

        # 6. Complete simulated load cleanly (re-enables btn_refresh), then click Refresh while custom is active
        assert initial_snapshot is not None
        dlg._on_data_loaded(initial_snapshot)
        assert dlg.btn_refresh.isEnabled() is True
        dlg.btn_refresh.click()
        assert dlg.coordinator.refresh.call_count == 2
        ctx_refreshed = dlg.coordinator.refresh.call_args[0][0]
        assert ctx_refreshed.date_range_start_utc == datetime(2026, 11, 10, 0, 0, 0, tzinfo=timezone.utc)
        assert ctx_refreshed.date_range_end_utc == datetime(2026, 11, 16, 0, 0, 0, tzinfo=timezone.utc)

        # 7. Switching back to preset (All Time / Last 7 Days) restores preset behavior seamlessly
        dlg.combo_date_range.setCurrentIndex(dlg.combo_date_range.findData("all_time"))
        assert dlg.custom_range_bar.isHidden() is True
        assert dlg.lbl_active_custom_range.isHidden() is True
        ctx_all = dlg.coordinator.refresh.call_args[0][0]
        assert ctx_all.date_range_start_utc is None
        assert ctx_all.date_range_end_utc is None
    finally:
        dlg.close()


def test_dashboard_real_async_custom_range_refresh_timezone_and_exports(tmp_path: Path):
    """Real end-to-end dialog query -> KPI/chart update -> Refresh -> Export across CSV/JSON/PDF."""
    db_path = _make_seeded_db(tmp_path)
    _seed_event(db_path, "https://www.udemy.com/course/target-day/", "2026-11-12T10:00:00+00:00")
    _seed_event(db_path, "https://www.udemy.com/course/other-day/", "2026-11-28T10:00:00+00:00")

    def _pump_loaded(dialog: AnalyticsDashboardDialog) -> None:
        deadline = datetime.now(timezone.utc) + timedelta(seconds=5)
        while dialog._is_loading and datetime.now(timezone.utc) < deadline:
            QApplication.processEvents()
        QApplication.processEvents()
        assert dialog._is_loading is False

    dlg = AnalyticsDashboardDialog(db_path=db_path)
    try:
        _pump_loaded(dlg)
        dlg.combo_timezone.setCurrentIndex(dlg.combo_timezone.findData("utc"))
        _pump_loaded(dlg)

        dlg.combo_date_range.setCurrentIndex(dlg.combo_date_range.findData("custom"))
        dlg.date_start_edit.setDate(QDate(2026, 11, 10))
        dlg.date_end_edit.setDate(QDate(2026, 11, 15))
        assert dlg.apply_custom_date_range() is True
        _pump_loaded(dlg)

        assert dlg.card_launch_requests.lbl_value.text() == "1"
        assert "Range: 2026-11-10 to 2026-11-15" in dlg.lbl_footer_info.text()
        assert len(dlg.chart_daily.get_items()) == 1
        assert dlg.chart_daily.get_items()[0].date_str == "2026-11-12"

        # Refresh button retains active custom range against real DB
        dlg.btn_refresh.click()
        _pump_loaded(dlg)
        assert dlg.card_launch_requests.lbl_value.text() == "1"
        assert dlg._last_snapshot.context.date_range_start_utc == datetime(2026, 11, 10, 0, 0, 0, tzinfo=timezone.utc)
        assert dlg._last_snapshot.context.date_range_end_utc == datetime(2026, 11, 16, 0, 0, 0, tzinfo=timezone.utc)

        # Export all 3 formats directly from dialog snapshot and reconcile bounds
        z = dlg.export_csv(tmp_path / "ui_custom.zip")
        j = dlg.export_json(tmp_path / "ui_custom.json")
        p = dlg.export_pdf(tmp_path / "ui_custom.pdf")
        assert z is not None and z.exists()
        assert j is not None and j.exists()
        assert p is not None and p.exists()
        with zipfile.ZipFile(z, "r") as zf:
            manifest = zf.read("export_metadata.txt").decode("utf-8")
        assert "2026-11-10T00:00:00+00:00" in manifest
        assert "2026-11-16T00:00:00+00:00" in manifest
        j_doc = json.loads(j.read_text(encoding="utf-8"))
        assert j_doc["metadata"]["date_range_start_utc"] == "2026-11-10T00:00:00Z"
        assert j_doc["metadata"]["date_range_end_utc"] == "2026-11-16T00:00:00Z"
    finally:
        dlg.close()


# -----------------------------------------------------------------------------
# 4. Exporter Metadata Reconciliation & Visualization Polish
# -----------------------------------------------------------------------------


def test_exporters_reconcile_custom_date_range_across_csv_json_and_pdf(tmp_path: Path):
    db_path = _make_seeded_db(tmp_path)
    _seed_event(db_path, "https://www.udemy.com/course/in-range/", "2026-11-10T14:22:00+00:00")
    _seed_event(db_path, "https://www.udemy.com/course/out-range/", "2026-11-20T14:22:00+00:00")

    svc = AnalyticsService(db_path)
    s_utc, e_utc = custom_calendar_range_to_utc(date(2026, 11, 10), date(2026, 11, 12), timezone.utc)
    ctx = AnalyticsContext(
        snapshot_utc=datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc),
        reporting_tz=ZoneInfo("UTC"),
        date_range_start_utc=s_utc,
        date_range_end_utc=e_utc,
    )
    snap = svc.get_dashboard_snapshot(ctx)

    # 1. CSV ZIP Manifest
    csv_zip = AnalyticsCsvExporter.export_package(snap, tmp_path / "custom_report.zip", overwrite=True)
    with zipfile.ZipFile(csv_zip, "r") as zf:
        manifest = zf.read("export_metadata.txt").decode("utf-8")
    assert "Date Range Start UTC: 2026-11-10T00:00:00+00:00" in manifest
    assert "Date Range End UTC: 2026-11-13T00:00:00+00:00" in manifest

    # 2. JSON Metadata
    json_path = AnalyticsJsonExporter.export_file(snap, tmp_path / "custom_report.json", overwrite=True)
    doc = json.loads(json_path.read_text(encoding="utf-8"))
    assert doc["metadata"]["date_range_start_utc"] == "2026-11-10T00:00:00Z"
    assert doc["metadata"]["date_range_end_utc"] == "2026-11-13T00:00:00Z"

    # 3. PDF Generation & Rendered Executive Summary Metadata String
    pdf_path = AnalyticsPdfExporter.export_file(snap, tmp_path / "custom_report.pdf", overwrite=True)
    assert pdf_path.exists() and pdf_path.read_bytes().startswith(b"%PDF-")

    expected_pdf_range = "2026-11-10 00:00:00 UTC to 2026-11-13 00:00:00 UTC"
    assert AnalyticsPdfExporter._format_active_date_range(ctx) == expected_pdf_range

    # Partial bound fix: open start + bounded end no longer claims "All Available History"
    partial_ctx = AnalyticsContext(
        snapshot_utc=datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc),
        reporting_tz=ZoneInfo("UTC"),
        date_range_start_utc=None,
        date_range_end_utc=e_utc,
    )
    assert AnalyticsPdfExporter._format_active_date_range(partial_ctx) == "N/A to 2026-11-13 00:00:00 UTC"

    # Verify PDF metadata drawText bounding rect stays left of right-hand column cleanly
    img = QImage(1063, 1500, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    drawn_calls: List[Tuple[QRectF, str]] = []
    orig_draw_text = painter.drawText

    def spy_draw_text(*args, **kwargs):
        if args and isinstance(args[0], QRectF):
            drawn_calls.append((args[0], str(args[-1])))
        return orig_draw_text(*args, **kwargs)

    try:
        with patch.object(painter, "drawText", side_effect=spy_draw_text):
            AnalyticsPdfExporter._render_page_executive_summary(
                painter, QRectF(0, 50, 1063.0, 1400.0), snap
            )
    finally:
        painter.end()

    range_rects = [r for r, txt in drawn_calls if txt == expected_pdf_range]
    gen_rects = [r for r, txt in drawn_calls if txt in ("SESSION TYPE FILTER", "REPORT GENERATION")]
    assert len(range_rects) == 1
    assert gen_rects
    assert range_rects[0].right() < min(r.left() for r in gen_rects)


def test_daily_velocity_chart_x_labels_never_overlap_across_custom_window():
    chart = DailyVelocityBarChart()
    items = [
        DailyVelocityItem(date_str=f"2026-11-{d:02d}", launch_requests=d % 7 + 1, failed_launches=d % 2)
        for d in range(1, 31)  # n=30 days previously collided on i=27 and i=29
    ]
    chart.set_data(items, timezone_name="UTC")
    chart.resize(480, 260)

    img = QImage(480, 260, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    x_label_rects: List[QRectF] = []
    orig_draw_text = painter.drawText

    def spy_draw_text(*args, **kwargs):
        if len(args) >= 3 and isinstance(args[0], QRectF) and len(str(args[2])) == 5 and "-" in str(args[2]):
            x_label_rects.append(QRectF(args[0]))
        return orig_draw_text(*args, **kwargs)

    try:
        with patch.object(painter, "drawText", side_effect=spy_draw_text):
            chart._draw_bars(painter, QRectF(46.0, 44.0, 418.0, 184.0))
    finally:
        painter.end()

    assert len(x_label_rects) >= 2
    for idx in range(len(x_label_rects) - 1):
        assert not x_label_rects[idx].intersects(x_label_rects[idx + 1]), (
            f"Overlapping chart X-axis labels: {x_label_rects[idx]} vs {x_label_rects[idx + 1]}"
        )
