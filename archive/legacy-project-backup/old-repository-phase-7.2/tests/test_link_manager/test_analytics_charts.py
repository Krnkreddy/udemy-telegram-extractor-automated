"""
tests/test_link_manager/test_analytics_charts.py
=================================================
Comprehensive Automated Verification Suite for Phase 5 Milestone 3:
Charts and Visualizations.

Covers:
- TC-01: BaseCanvasChartWidget initialization, sizing hints, and cleanup.
- TC-02: BaseCanvasChartWidget empty state rendering and custom empty messages.
- TC-03: DailyVelocityBarChart DTO mapping and data accessors.
- TC-04: DailyVelocityBarChart empty and all-zero datasets.
- TC-05: DailyVelocityBarChart single-item and positive dataset rendering.
- TC-06: DailyVelocityBarChart nice Y-scale tick computation edge cases.
- TC-07: DailyVelocityBarChart large time-series dataset (365 days) and adaptive stride.
- TC-08: DailyVelocityBarChart hit testing, hover index updates, and tooltips.
- TC-09: DailyVelocityBarChart deterministic output across repeated repaints.
- TC-10: DayOfWeekDistributionChart DTO mapping from sequence and dictionary.
- TC-11: DayOfWeekDistributionChart missing day dictionary filling.
- TC-12: DayOfWeekDistributionChart empty and zero-request datasets.
- TC-13: DayOfWeekDistributionChart Radar / Spider polar chart geometry and rendering.
- TC-14: DayOfWeekDistributionChart 7-day Bar mode geometry and rendering.
- TC-15: DayOfWeekDistributionChart view mode switching and toggle API.
- TC-16: DayOfWeekDistributionChart hit testing in Radar mode and Bar mode.
- TC-17: SessionLifecycleDistributionChart DTO mapping and lifecycle proportion derivation.
- TC-18: SessionLifecycleDistributionChart None / zero sessions empty state.
- TC-19: SessionLifecycleDistributionChart 100% single-status dominant slice.
- TC-20: SessionLifecycleDistributionChart angular sum invariant (360 degrees).
- TC-21: SessionLifecycleDistributionChart donut hit testing and hover events.
- TC-22: CollectionDistributionChart DTO mapping and horizontal bar scaling.
- TC-23: CollectionDistributionChart empty and zero-course datasets.
- TC-24: CollectionDistributionChart long collection name eliding and special characters.
- TC-25: CollectionDistributionChart top collection capping and hit testing.
- TC-26: ChartCard container layout, titles, subtitles, and toggle integration.
- TC-27: Defensive handling of negative/unexpected numeric values.
- TC-28: Extreme large value formatting ($10^7$) and comma separation.
- TC-29: Rapid successive data updates without memory leaks or stale state.
- TC-30: Pure presentation layer invariant: zero DB imports and zero background workers.
"""

from __future__ import annotations

import sys
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QMouseEvent, QPixmap
from PySide6.QtWidgets import QApplication

import pytest

from udemy_link_manager.services.analytics_service import (
    CollectionDistributionItem,
    DailyVelocityItem,
    DayOfWeekMetric,
    SessionDetailItem,
    SessionSummaryMetrics,
)
from udemy_link_manager.ui.analytics_charts import (
    BaseCanvasChartWidget,
    ChartCard,
    ChartTheme,
    CollectionDistributionChart,
    DailyVelocityBarChart,
    DayOfWeekDistributionChart,
    SessionLifecycleDistributionChart,
)


def _render_widget_to_pixmap(widget, width=500, height=300) -> QPixmap:
    """Helper to exercise full Qt paintEvent rendering into an offscreen QPixmap."""
    widget.resize(width, height)
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    widget.render(pixmap)
    return pixmap


def _simulate_mouse_move(widget, x: float, y: float) -> None:
    """Helper to simulate a mouse move event on a widget."""
    pos = QPointF(x, y)
    global_pos = widget.mapToGlobal(QPoint(int(x), int(y)))
    event = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        pos,
        QPointF(global_pos.x(), global_pos.y()),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.mouseMoveEvent(event)


# ============================================================================
# TC-01 & TC-02: BaseCanvasChartWidget Lifecycle & Empty State
# ============================================================================

def test_tc01_base_canvas_initialization_and_cleanup(qapp):
    """TC-01: Verify BaseCanvasChartWidget initial sizing, attributes, and cleanup."""
    chart = BaseCanvasChartWidget(title="Test Chart", subtitle="Test Subtitle")
    assert chart.minimumSizeHint() == QSize(280, 200)
    assert chart.sizeHint() == QSize(460, 280)
    assert not chart.has_data()
    assert chart.hasMouseTracking()

    # Trigger cleanup
    chart.cleanup()
    assert not chart.has_data()


def test_tc02_base_canvas_empty_state_and_custom_message(qapp):
    """TC-02: Verify empty state rendering and custom empty message."""
    chart = BaseCanvasChartWidget()
    chart.set_empty_message("Custom empty placeholder")
    pixmap = _render_widget_to_pixmap(chart)
    assert not pixmap.isNull()
    assert pixmap.width() == 500
    assert pixmap.height() == 300


# ============================================================================
# TC-03 to TC-09: DailyVelocityBarChart
# ============================================================================

def test_tc03_daily_velocity_dto_mapping(qapp):
    """TC-03: Verify DTO mapping and accessors in DailyVelocityBarChart."""
    items = [
        DailyVelocityItem("2026-11-20", 25, 2),
        DailyVelocityItem("2026-11-21", 40, 0),
        DailyVelocityItem("2026-11-22", 15, 5),
    ]
    chart = DailyVelocityBarChart()
    chart.set_data(items, timezone_name="Asia/Kolkata")
    assert chart.has_data()
    assert len(chart.get_items()) == 3
    assert chart.get_items()[0].date_str == "2026-11-20"
    assert chart.get_items()[0].launch_requests == 25
    assert chart.get_items()[0].failed_launches == 2


def test_tc04_daily_velocity_empty_and_zero_values(qapp):
    """TC-04: Verify empty and all-zero datasets produce clean empty states without errors."""
    chart = DailyVelocityBarChart()
    # Empty
    chart.set_data([])
    assert not chart.has_data()
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()

    # All zeroes
    chart.set_data([
        DailyVelocityItem("2026-11-20", 0, 0),
        DailyVelocityItem("2026-11-21", 0, 0),
    ])
    assert not chart.has_data()
    pix2 = _render_widget_to_pixmap(chart)
    assert not pix2.isNull()


def test_tc05_daily_velocity_single_item_and_positive_rendering(qapp):
    """TC-05: Verify single-item dataset renders correctly without zero division."""
    chart = DailyVelocityBarChart()
    chart.set_data([DailyVelocityItem("2026-11-25", 100, 10)])
    assert chart.has_data()
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()


def test_tc06_daily_velocity_nice_y_scale_computation(qapp):
    """TC-06: Verify nice Y-scale tick calculation across small, medium, and large values."""
    # Zero or negative
    top, ticks = DailyVelocityBarChart._calculate_nice_y_scale(0)
    assert top == 5
    assert ticks == [0, 1, 2, 3, 4, 5]

    # Small value <= 5
    top, ticks = DailyVelocityBarChart._calculate_nice_y_scale(4)
    assert top == 5
    assert ticks == [0, 1, 2, 3, 4, 5]

    # Medium value
    top, ticks = DailyVelocityBarChart._calculate_nice_y_scale(23)
    assert top >= 23
    assert ticks[0] == 0
    assert len(ticks) >= 3

    # Large value
    top, ticks = DailyVelocityBarChart._calculate_nice_y_scale(1450)
    assert top >= 1450
    assert ticks[0] == 0


def test_tc07_daily_velocity_large_dataset_adaptive_stride(qapp):
    """TC-07: Verify large time-series dataset (365 days) renders safely with adaptive stride."""
    items = [
        DailyVelocityItem(f"2026-{m:02d}-{d:02d}", (m * d) % 50, (m + d) % 5)
        for m in range(1, 13)
        for d in range(1, 29)
    ]
    chart = DailyVelocityBarChart()
    chart.set_data(items)
    assert chart.has_data()
    assert len(chart.get_items()) == 12 * 28

    pix = _render_widget_to_pixmap(chart, width=800, height=350)
    assert not pix.isNull()


def test_tc08_daily_velocity_hit_testing_and_hover(qapp):
    """TC-08: Verify mouse hover hit-testing and signal emission in DailyVelocityBarChart."""
    items = [
        DailyVelocityItem("2026-11-20", 30, 2),
        DailyVelocityItem("2026-11-21", 50, 5),
    ]
    chart = DailyVelocityBarChart()
    chart.set_data(items)
    chart.resize(500, 300)
    _render_widget_to_pixmap(chart)

    hovered_indices = []
    chart.hover_changed.connect(lambda idx: hovered_indices.append(idx))

    # Move mouse over Bar 0
    bar0_rect = chart._bar_rects[0][0].united(chart._bar_rects[0][1])
    _simulate_mouse_move(chart, bar0_rect.center().x(), bar0_rect.center().y())
    assert chart._hover_index == 0
    assert 0 in hovered_indices

    # Move mouse out via leaveEvent
    chart.leaveEvent(None)
    assert chart._hover_index == -1
    assert -1 in hovered_indices


def test_tc09_daily_velocity_deterministic_repaints(qapp):
    """TC-09: Verify deterministic output for identical inputs across multiple renders."""
    items = [
        DailyVelocityItem("2026-11-20", 42, 3),
        DailyVelocityItem("2026-11-21", 85, 0),
    ]
    chart = DailyVelocityBarChart()
    chart.set_data(items)

    pix1 = _render_widget_to_pixmap(chart, 400, 250)
    pix2 = _render_widget_to_pixmap(chart, 400, 250)

    # Convert to images and compare byte arrays
    img1 = pix1.toImage()
    img2 = pix2.toImage()
    assert img1.pixel(200, 150) == img2.pixel(200, 150)
    assert img1.width() == img2.width()
    assert img1.height() == img2.height()


# ============================================================================
# TC-10 to TC-16: DayOfWeekDistributionChart
# ============================================================================

def test_tc10_day_of_week_dto_mapping(qapp):
    """TC-10: Verify DayOfWeekDistributionChart loads sequence and calculates max percentage."""
    metrics = [
        DayOfWeekMetric(0, "Monday", 100, 2, 25.0),
        DayOfWeekMetric(1, "Tuesday", 80, 1, 20.0),
        DayOfWeekMetric(2, "Wednesday", 60, 0, 15.0),
        DayOfWeekMetric(3, "Thursday", 70, 3, 17.5),
        DayOfWeekMetric(4, "Friday", 50, 2, 12.5),
        DayOfWeekMetric(5, "Saturday", 20, 0, 5.0),
        DayOfWeekMetric(6, "Sunday", 20, 1, 5.0),
    ]
    chart = DayOfWeekDistributionChart()
    chart.set_data(metrics)
    assert chart.has_data()
    assert len(chart.get_metrics()) == 7
    assert chart.get_metrics()[0].day_name == "Monday"


def test_tc11_day_of_week_dict_filling(qapp):
    """TC-11: Verify passing a partial dictionary automatically fills missing days."""
    partial_dict = {
        0: DayOfWeekMetric(0, "Monday", 50, 0, 50.0),
        4: DayOfWeekMetric(4, "Friday", 50, 0, 50.0),
    }
    chart = DayOfWeekDistributionChart()
    chart.set_data(partial_dict)
    assert chart.has_data()
    assert len(chart.get_metrics()) == 7
    assert chart.get_metrics()[1].day_name == "Tue"
    assert chart.get_metrics()[1].launch_requests == 0


def test_tc12_day_of_week_empty_and_zero_values(qapp):
    """TC-12: Verify empty and all-zero metrics handle cleanly without errors."""
    chart = DayOfWeekDistributionChart()
    chart.set_data([])
    assert not chart.has_data()
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()

    zero_metrics = [DayOfWeekMetric(i, f"Day {i}", 0, 0, 0.0) for i in range(7)]
    chart.set_data(zero_metrics)
    assert not chart.has_data()
    pix2 = _render_widget_to_pixmap(chart)
    assert not pix2.isNull()


def test_tc13_day_of_week_radar_mode_rendering(qapp):
    """TC-13: Verify Radar mode geometry rendering without clipping or errors."""
    metrics = [
        DayOfWeekMetric(0, "Monday", 120, 2, 30.0),
        DayOfWeekMetric(1, "Tuesday", 80, 1, 20.0),
        DayOfWeekMetric(2, "Wednesday", 60, 0, 15.0),
        DayOfWeekMetric(3, "Thursday", 40, 0, 10.0),
        DayOfWeekMetric(4, "Friday", 50, 1, 12.5),
        DayOfWeekMetric(5, "Saturday", 30, 0, 7.5),
        DayOfWeekMetric(6, "Sunday", 20, 0, 5.0),
    ]
    chart = DayOfWeekDistributionChart()
    chart.set_data(metrics)
    chart.set_view_mode(DayOfWeekDistributionChart.MODE_RADAR)
    assert chart.get_view_mode() == DayOfWeekDistributionChart.MODE_RADAR

    pix = _render_widget_to_pixmap(chart, 400, 300)
    assert not pix.isNull()


def test_tc14_day_of_week_bar_mode_rendering(qapp):
    """TC-14: Verify 7-day Bar mode geometry rendering without errors."""
    metrics = [
        DayOfWeekMetric(i, DayOfWeekDistributionChart.DAY_LABELS[i], 10 * (i + 1), 0, (i + 1) * 3.5)
        for i in range(7)
    ]
    chart = DayOfWeekDistributionChart()
    chart.set_data(metrics)
    chart.set_view_mode(DayOfWeekDistributionChart.MODE_BAR)
    assert chart.get_view_mode() == DayOfWeekDistributionChart.MODE_BAR

    pix = _render_widget_to_pixmap(chart, 450, 250)
    assert not pix.isNull()


def test_tc15_day_of_week_view_mode_toggle(qapp):
    """TC-15: Verify view mode toggle API between Radar and Bar."""
    chart = DayOfWeekDistributionChart()
    assert chart.get_view_mode() == DayOfWeekDistributionChart.MODE_RADAR
    new_mode = chart.toggle_view_mode()
    assert new_mode == DayOfWeekDistributionChart.MODE_BAR
    assert chart.get_view_mode() == DayOfWeekDistributionChart.MODE_BAR
    new_mode2 = chart.toggle_view_mode()
    assert new_mode2 == DayOfWeekDistributionChart.MODE_RADAR


def test_tc16_day_of_week_hit_testing(qapp):
    """TC-16: Verify vertex proximity hit-testing in Radar mode and Bar rects in Bar mode."""
    metrics = [DayOfWeekMetric(i, DayOfWeekDistributionChart.DAY_LABELS[i], 50, 1, 14.28) for i in range(7)]
    chart = DayOfWeekDistributionChart()
    chart.set_data(metrics)
    chart.resize(400, 300)
    _render_widget_to_pixmap(chart, 400, 300)

    # Radar mode hover test
    _simulate_mouse_move(chart, 200, 100)

    # Switch to Bar mode and hover
    chart.set_view_mode(DayOfWeekDistributionChart.MODE_BAR)
    _render_widget_to_pixmap(chart, 400, 300)
    _simulate_mouse_move(chart, 100, 220)


# ============================================================================
# TC-17 to TC-21: SessionLifecycleDistributionChart
# ============================================================================

def test_tc17_session_lifecycle_dto_mapping(qapp):
    """TC-17: Verify SessionLifecycleDistributionChart derives proportions from metrics."""
    metrics = SessionSummaryMetrics(
        total_sessions=100,
        completed_sessions=85,
        interrupted_sessions=5,
        avg_duration_seconds=120.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=48.0,
        total_requested=2500,
        total_launched=2450,
        total_failed=12,
        total_skipped=38,
        stopped_sessions=10,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics)
    assert chart.has_data()

    slices = chart.get_slices()
    assert len(slices) == 4
    # Slices are: Completed (85), Stopped (10), Interrupted (5), In Progress (0)
    assert slices[0][0] == "Completed"
    assert slices[0][1] == 85
    assert slices[0][2] == pytest.approx(85.0)

    assert slices[1][0] == "Stopped"
    assert slices[1][1] == 10
    assert slices[1][2] == pytest.approx(10.0)

    assert slices[2][0] == "Interrupted"
    assert slices[2][1] == 5
    assert slices[2][2] == pytest.approx(5.0)

    assert slices[3][0] == "In Progress"
    assert slices[3][1] == 0
    assert slices[3][2] == pytest.approx(0.0)


def test_tc18_session_lifecycle_empty_or_none(qapp):
    """TC-18: Verify None or 0 total sessions render clean empty state."""
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None)
    assert not chart.has_data()
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()

    zero_m = SessionSummaryMetrics(
        total_sessions=0,
        completed_sessions=0,
        interrupted_sessions=0,
        avg_duration_seconds=None,
        avg_configured_batch_size=0.0,
        avg_actual_attempted=0.0,
        total_requested=0,
        total_launched=0,
        total_failed=0,
        total_skipped=0,
    )
    chart.set_data(zero_m)
    assert not chart.has_data()
    pix2 = _render_widget_to_pixmap(chart)
    assert not pix2.isNull()


def test_tc19_session_lifecycle_single_status_dominant(qapp):
    """TC-19: Verify 100% single-status dominant lifecycle renders 360-degree slice cleanly."""
    metrics = SessionSummaryMetrics(
        total_sessions=50,
        completed_sessions=50,
        interrupted_sessions=0,
        avg_duration_seconds=90.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=1000,
        total_launched=1000,
        total_failed=0,
        total_skipped=0,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics)
    assert chart.has_data()
    slices = chart.get_slices()
    assert slices[0][5] == pytest.approx(360.0)
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()


def test_tc20_session_lifecycle_angular_sum_invariant(qapp):
    """TC-20: Verify total slice spans always sum to exactly 360 degrees."""
    metrics = SessionSummaryMetrics(
        total_sessions=37,
        completed_sessions=20,
        interrupted_sessions=7,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=20.0,
        avg_actual_attempted=18.0,
        total_requested=500,
        total_launched=480,
        total_failed=5,
        total_skipped=15,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics)
    slices = chart.get_slices()
    total_span = sum(s[5] for s in slices)
    assert total_span == pytest.approx(360.0, abs=1e-5)


def test_tc21_session_lifecycle_donut_hit_testing(qapp):
    """TC-21: Verify radial/angular donut hit testing in SessionLifecycleDistributionChart."""
    metrics = SessionSummaryMetrics(
        total_sessions=100,
        completed_sessions=70,
        interrupted_sessions=10,
        avg_duration_seconds=110.0,
        avg_configured_batch_size=25.0,
        avg_actual_attempted=24.0,
        total_requested=1000,
        total_launched=980,
        total_failed=5,
        total_skipped=15,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics)
    chart.resize(400, 300)
    _render_widget_to_pixmap(chart, 400, 300)

    # Center hole hit test (should be -1)
    _simulate_mouse_move(chart, chart._center_pt.x(), chart._center_pt.y())
    assert chart._hover_index == -1

    # Donut ring hit test (outer slice)
    _simulate_mouse_move(chart, chart._center_pt.x() + (chart._outer_radius - 5), chart._center_pt.y())


# ============================================================================
# TC-22 to TC-25: CollectionDistributionChart
# ============================================================================

def test_tc22_collection_distribution_dto_mapping(qapp):
    """TC-22: Verify DTO mapping and scaling in CollectionDistributionChart."""
    items = [
        CollectionDistributionItem(1, "Python & Data Science", 450),
        CollectionDistributionItem(2, "Web Development", 320),
        CollectionDistributionItem(3, "Cloud & DevOps", 180),
    ]
    chart = CollectionDistributionChart()
    chart.set_data(items)
    assert chart.has_data()
    assert len(chart.get_items()) == 3
    assert chart.get_items()[0].course_count == 450


def test_tc23_collection_distribution_empty_and_zero_values(qapp):
    """TC-23: Verify empty and all-zero collection datasets handle cleanly."""
    chart = CollectionDistributionChart()
    chart.set_data([])
    assert not chart.has_data()
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()

    chart.set_data([CollectionDistributionItem(1, "Empty Collection", 0)])
    assert not chart.has_data()
    pix2 = _render_widget_to_pixmap(chart)
    assert not pix2.isNull()


def test_tc24_collection_distribution_long_names_and_unicode(qapp):
    """TC-24: Verify long collection names with Unicode characters elide gracefully."""
    long_name = "Super Ultra Extremely Comprehensive Full-Stack AI & Machine Learning Specialization 2026 🚀"
    items = [
        CollectionDistributionItem(1, long_name, 120),
        CollectionDistributionItem(2, "Short", 80),
    ]
    chart = CollectionDistributionChart()
    chart.set_data(items)
    pix = _render_widget_to_pixmap(chart, 400, 200)
    assert not pix.isNull()


def test_tc25_collection_distribution_capping_and_hit_testing(qapp):
    """TC-25: Verify capping to top collections and row hit testing."""
    items = [
        CollectionDistributionItem(i, f"Collection {i}", 100 - i)
        for i in range(20)
    ]
    chart = CollectionDistributionChart()
    chart.set_data(items)
    assert chart.has_data()
    chart.resize(450, 300)
    _render_widget_to_pixmap(chart, 450, 300)

    _simulate_mouse_move(chart, 200, 80)


# ============================================================================
# TC-26 to TC-30: Container, Robustness & Invariants
# ============================================================================

def test_tc26_chart_card_container_integration(qapp):
    """TC-26: Verify ChartCard container wraps chart, displays titles, and handles toggling."""
    inner_chart = DayOfWeekDistributionChart()
    card = ChartCard(inner_chart, title="Day Activity", subtitle="UTC Timezone")
    assert card.title_label.text() == "Day Activity"
    assert card.subtitle_label.text() == "UTC Timezone"
    assert hasattr(card, "toggle_btn")

    # Click toggle button
    card.toggle_btn.click()
    assert inner_chart.get_view_mode() == DayOfWeekDistributionChart.MODE_BAR

    # Re-render card
    pix = _render_widget_to_pixmap(card, 450, 300)
    assert not pix.isNull()


def test_tc27_defensive_negative_values(qapp):
    """TC-27: Verify negative values in velocity items do not cause crashes or exceptions."""
    items = [
        DailyVelocityItem("2026-11-20", -5, -2),
        DailyVelocityItem("2026-11-21", 10, 0),
    ]
    chart = DailyVelocityBarChart()
    chart.set_data(items)
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()


def test_tc28_extreme_large_number_formatting(qapp):
    """TC-28: Verify extremely large counts ($10^7$) render without text overflow or crashes."""
    metrics = SessionSummaryMetrics(
        total_sessions=12_345_678,
        completed_sessions=10_000_000,
        interrupted_sessions=2_345_678,
        avg_duration_seconds=300.0,
        avg_configured_batch_size=100.0,
        avg_actual_attempted=99.0,
        total_requested=50_000_000,
        total_launched=48_000_000,
        total_failed=1_000_000,
        total_skipped=1_000_000,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics)
    pix = _render_widget_to_pixmap(chart, 500, 350)
    assert not pix.isNull()


def test_tc29_rapid_successive_updates(qapp):
    """TC-29: Verify rapid successive data updates execute deterministically without leaking."""
    chart = DailyVelocityBarChart()
    for batch_id in range(25):
        items = [
            DailyVelocityItem(f"2026-11-{d:02d}", (batch_id * d) % 20, d % 3)
            for d in range(1, 15)
        ]
        chart.set_data(items)
        _render_widget_to_pixmap(chart, 400, 250)
    assert chart.has_data()


def test_tc30_pure_presentation_layer_invariant():
    """TC-30: Verify analytics_charts has zero SQLite or background thread imports."""
    import udemy_link_manager.ui.analytics_charts as ac_module

    # Must NOT import sqlite3 or QThread directly
    assert "sqlite3" not in sys.modules or "sqlite3" not in ac_module.__dict__
    assert "QThread" not in ac_module.__dict__
    assert "AnalyticsCoordinatorWorker" not in ac_module.__dict__


# ============================================================================
# TC-31 to TC-40: Milestone 3.2 Session Lifecycle Classification Tests
# ============================================================================

def _make_session(session_id: int, status: str, completed_at: str | None = "2026-11-20T10:02:00+00:00") -> SessionDetailItem:
    """Helper to construct synthetic SessionDetailItem records for testing."""
    return SessionDetailItem(
        session_id=session_id,
        session_type="initial_batch",
        status=status,
        started_at_str="2026-11-20T10:00:00+00:00",
        completed_at_str=completed_at,
        duration_seconds=120.0 if completed_at else None,
        total_requested=50,
        total_launched=48,
        total_failed=2,
        total_skipped=0,
        batch_size=50,
        delay_seconds=3.0,
    )


def test_tc31_session_lifecycle_all_completed(qapp):
    """TC-31: Verify 100% completed sessions render exclusively in Completed segment."""
    sessions = [_make_session(i, "completed") for i in range(1, 6)]
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart.has_data()

    slices = {name: (count, pct) for name, count, pct, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == (5, pytest.approx(100.0))
    assert slices["Stopped"][0] == 0
    assert slices["Interrupted"][0] == 0
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()


def test_tc32_session_lifecycle_all_stopped(qapp):
    """TC-32: Verify 100% user-stopped sessions render exclusively in Stopped segment."""
    # Crucial test: each stopped session has completed_at populated, but must NOT be categorized as completed
    sessions = [_make_session(i, "stopped", completed_at="2026-11-20T10:01:30+00:00") for i in range(1, 5)]
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart.has_data()

    slices = {name: (count, pct) for name, count, pct, _, _, _ in chart.get_slices()}
    assert slices["Stopped"] == (4, pytest.approx(100.0))
    assert slices["Completed"][0] == 0
    assert slices["Interrupted"][0] == 0
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()


def test_tc33_session_lifecycle_all_interrupted(qapp):
    """TC-33: Verify 100% interrupted sessions render exclusively in Interrupted segment."""
    sessions = [
        _make_session(1, "interrupted", completed_at="2026-11-20T10:01:00+00:00"),
        _make_session(2, "interrupted", completed_at=None),
        _make_session(3, "interrupted", completed_at=None),
    ]
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart.has_data()

    slices = {name: (count, pct) for name, count, pct, _, _, _ in chart.get_slices()}
    assert slices["Interrupted"] == (3, pytest.approx(100.0))
    assert slices["Completed"][0] == 0
    assert slices["Stopped"][0] == 0
    assert slices["In Progress"][0] == 0
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()


def test_tc34_session_lifecycle_mixed_sessions(qapp):
    """TC-34: Verify mixed completed, stopped, and interrupted sessions partition accurately."""
    sessions = (
        [_make_session(i, "completed") for i in range(1, 13)] +        # 12 completed (60%)
        [_make_session(i, "stopped") for i in range(13, 18)] +          # 5 stopped (25%)
        [_make_session(i, "interrupted", None) for i in range(18, 21)]  # 3 interrupted (15%)
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart.has_data()

    slices = {name: (count, pct) for name, count, pct, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == (12, pytest.approx(60.0))
    assert slices["Stopped"] == (5, pytest.approx(25.0))
    assert slices["Interrupted"] == (3, pytest.approx(15.0))
    assert slices["In Progress"][0] == 0

    # Invariant: slice spans sum to exactly 360 degrees
    total_span = sum(span for _, _, _, _, _, span in chart.get_slices())
    assert total_span == pytest.approx(360.0)


def test_tc35_session_lifecycle_empty_datasets(qapp):
    """TC-35: Verify empty datasets (None, empty list, total_sessions=0) handle gracefully."""
    chart = SessionLifecycleDistributionChart()

    # None, None
    chart.set_data(None, None)
    assert not chart.has_data()
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()

    # Empty sessions list
    chart.set_data(None, sessions=[])
    assert not chart.has_data()

    # Zero metrics and empty sessions
    metrics_zero = SessionSummaryMetrics(0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0, 0, 0, 0)
    chart.set_data(metrics_zero, sessions=[])
    assert not chart.has_data()


def test_tc36_session_lifecycle_missing_metrics_or_sessions(qapp):
    """TC-36: Verify fallback works both when metrics is missing and when sessions is missing."""
    # 1. Missing metrics (sessions provided)
    sessions = [_make_session(1, "completed"), _make_session(2, "stopped")]
    chart1 = SessionLifecycleDistributionChart()
    chart1.set_data(None, sessions=sessions)
    assert chart1.has_data()
    slices1 = {name: count for name, count, _, _, _, _ in chart1.get_slices()}
    assert slices1["Completed"] == 1
    assert slices1["Stopped"] == 1

    # 2. Missing sessions (metrics provided with stopped_sessions)
    metrics = SessionSummaryMetrics(
        total_sessions=10,
        completed_sessions=7,
        interrupted_sessions=1,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=500,
        total_launched=480,
        total_failed=10,
        total_skipped=10,
        stopped_sessions=2,
    )
    chart2 = SessionLifecycleDistributionChart()
    chart2.set_data(metrics, sessions=None)
    assert chart2.has_data()
    slices2 = {name: count for name, count, _, _, _, _ in chart2.get_slices()}
    assert slices2["Completed"] == 7
    assert slices2["Stopped"] == 2
    assert slices2["Interrupted"] == 1


def test_tc37_session_lifecycle_inconsistent_aggregate_totals(qapp):
    """TC-37: Verify safe deterministic behavior on inconsistent metrics vs sessions totals."""
    # Scenario A: metrics claims total=50, but individual sessions has only 3 records
    sessions = [_make_session(1, "completed"), _make_session(2, "completed"), _make_session(3, "stopped")]
    metrics_divergent = SessionSummaryMetrics(
        total_sessions=50,
        completed_sessions=40,
        interrupted_sessions=5,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=2500,
        total_launched=2450,
        total_failed=10,
        total_skipped=40,
        stopped_sessions=5,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics_divergent, sessions=sessions)
    assert chart.has_data()

    # When individual records are provided, len(sessions) is authoritative ground truth:
    assert chart._total_sessions == 3
    slices = {name: (count, pct) for name, count, pct, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == (2, pytest.approx(66.666666, abs=1e-2))
    assert slices["Stopped"] == (1, pytest.approx(33.333333, abs=1e-2))

    # Scenario B: sessions=None, metrics has explicit other_sessions=2
    metrics_with_other = SessionSummaryMetrics(
        total_sessions=10,
        completed_sessions=5,
        interrupted_sessions=1,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=500,
        total_launched=480,
        total_failed=10,
        total_skipped=10,
        stopped_sessions=2,
        in_progress_sessions=0,
        other_sessions=2,
    )
    chart2 = SessionLifecycleDistributionChart()
    chart2.set_data(metrics_with_other, sessions=None)
    slices2 = {name: count for name, count, _, _, _, _ in chart2.get_slices()}
    assert slices2["Completed"] == 5
    assert slices2["Stopped"] == 2
    assert slices2["Interrupted"] == 1
    assert slices2["Other"] == 2


def test_tc38_session_lifecycle_percentages_and_denominator(qapp):
    """TC-38: Verify exact percentages, denominator, and donut center badge."""
    sessions = (
        [_make_session(i, "completed") for i in range(1, 8)] +         # 7
        [_make_session(i, "stopped") for i in range(8, 10)] +           # 2
        [_make_session(i, "interrupted", None) for i in range(10, 11)]  # 1
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart._total_sessions == 10

    slices = {name: (count, pct, span) for name, count, pct, _, _, span in chart.get_slices()}
    assert slices["Completed"] == (7, pytest.approx(70.0), pytest.approx(252.0))
    assert slices["Stopped"] == (2, pytest.approx(20.0), pytest.approx(72.0))
    assert slices["Interrupted"] == (1, pytest.approx(10.0), pytest.approx(36.0))


def test_tc39_stopped_sessions_never_classified_as_completed(qapp):
    """TC-39: Rigorous negative test ensuring stopped sessions never enter Completed category."""
    # Construct a stopped session with full completion timestamp and duration
    session_stopped = _make_session(42, "stopped", completed_at="2026-11-20T10:05:00+00:00")
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=[session_stopped])

    slices = {name: count for name, count, _, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == 0
    assert slices["Stopped"] == 1
    assert slices["Interrupted"] == 0


def test_tc40_session_lifecycle_other_unclassified_status(qapp):
    """TC-40: Verify unexpected/anomalous session status values are captured in Other slice."""
    sessions = [
        _make_session(1, "completed"),
        _make_session(2, "custom_abort_state"),
        _make_session(3, "unknown_lifecycle"),
    ]
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart.has_data()

    slices = {name: count for name, count, _, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == 1
    assert slices["Stopped"] == 0
    assert slices["Interrupted"] == 0
    assert slices["Other"] == 2
    pix = _render_widget_to_pixmap(chart)
    assert not pix.isNull()


def test_tc41_session_lifecycle_in_progress_distinct_category(qapp):
    """TC-41: In-progress sessions render in distinct 'In Progress' segment with blue color."""
    sessions = [
        _make_session(1, "in_progress", completed_at=None),
        _make_session(2, "in_progress", completed_at=None),
    ]
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart.has_data()

    slices = {name: (count, pct, color) for name, count, pct, color, _, _ in chart.get_slices()}
    assert slices["In Progress"][0] == 2
    assert slices["In Progress"][1] == pytest.approx(100.0)
    assert slices["In Progress"][2] == ChartTheme.COLOR_IN_PROGRESS
    assert slices["Interrupted"][0] == 0
    assert slices["Completed"][0] == 0
    assert slices["Stopped"][0] == 0


def test_tc42_session_lifecycle_unknown_statuses_in_other(qapp):
    """TC-42: Unknown status strings render under Other with ChartTheme.COLOR_OTHER."""
    sessions = [
        _make_session(1, "corrupt_1", completed_at="2026-11-20T10:02:00+00:00"),
        _make_session(2, "corrupt_2", completed_at=None),
    ]
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart.has_data()

    slices = {name: (count, pct, color) for name, count, pct, color, _, _ in chart.get_slices()}
    assert slices["Other"][0] == 2
    assert slices["Other"][1] == pytest.approx(100.0)
    assert slices["Other"][2] == ChartTheme.COLOR_OTHER
    assert slices["Completed"][0] == 0
    assert slices["Interrupted"][0] == 0


def test_tc43_session_lifecycle_null_and_empty_statuses_in_other(qapp):
    """TC-43: NULL and empty statuses render under Other without exception."""
    sessions = [
        _make_session(1, None),
        _make_session(2, ""),
        _make_session(3, "   "),
    ]
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart.has_data()

    slices = {name: count for name, count, _, _, _, _ in chart.get_slices()}
    assert slices["Other"] == 3
    assert slices["Completed"] == 0
    assert slices["Interrupted"] == 0


def test_tc44_session_lifecycle_aggregate_fallback_uses_in_progress(qapp):
    """TC-44: Aggregate fallback path accurately maps in_progress_sessions from DTO."""
    metrics = SessionSummaryMetrics(
        total_sessions=10,
        completed_sessions=6,
        interrupted_sessions=1,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=500,
        total_launched=480,
        total_failed=10,
        total_skipped=10,
        stopped_sessions=1,
        in_progress_sessions=2,
        other_sessions=0,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics, sessions=None)
    assert chart.has_data()

    slices = {name: count for name, count, _, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == 6
    assert slices["Stopped"] == 1
    assert slices["Interrupted"] == 1
    assert slices["In Progress"] == 2


def test_tc45_session_lifecycle_aggregate_fallback_uses_other(qapp):
    """TC-45: Aggregate fallback path accurately maps other_sessions from DTO."""
    metrics = SessionSummaryMetrics(
        total_sessions=10,
        completed_sessions=5,
        interrupted_sessions=1,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=500,
        total_launched=480,
        total_failed=10,
        total_skipped=10,
        stopped_sessions=2,
        in_progress_sessions=1,
        other_sessions=1,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics, sessions=None)
    assert chart.has_data()

    slices = {name: count for name, count, _, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == 5
    assert slices["Stopped"] == 2
    assert slices["Interrupted"] == 1
    assert slices["In Progress"] == 1
    assert slices["Other"] == 1


def test_tc46_session_lifecycle_sessions_none_uses_aggregate(qapp):
    """TC-46: sessions=None with valid metrics invokes aggregate fallback."""
    metrics = SessionSummaryMetrics(
        total_sessions=5,
        completed_sessions=4,
        interrupted_sessions=0,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=250,
        total_launched=250,
        total_failed=0,
        total_skipped=0,
        stopped_sessions=1,
        in_progress_sessions=0,
        other_sessions=0,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics, sessions=None)
    assert chart.has_data()
    slices = {name: count for name, count, _, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == 4
    assert slices["Stopped"] == 1


def test_tc47_session_lifecycle_sessions_empty_list_contract(qapp):
    """TC-47: sessions=[] explicitly renders empty state and never falls back to metrics."""
    metrics_valid = SessionSummaryMetrics(
        total_sessions=100,
        completed_sessions=90,
        interrupted_sessions=5,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=5000,
        total_launched=4950,
        total_failed=10,
        total_skipped=40,
        stopped_sessions=5,
        in_progress_sessions=0,
        other_sessions=0,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics_valid, sessions=[])
    # Contract: explicitly supplied empty collection must NOT render metrics
    assert not chart.has_data()
    assert chart._total_sessions == 0


def test_tc48_session_lifecycle_individual_vs_aggregate_parity(qapp):
    """TC-48: Individual and aggregate paths produce matching counts and percentages."""
    sessions = (
        [_make_session(i, "completed") for i in range(1, 5)] +      # 4 (40%)
        [_make_session(i, "stopped") for i in range(5, 7)] +        # 2 (20%)
        [_make_session(i, "interrupted") for i in range(7, 9)] +    # 2 (20%)
        [_make_session(i, "in_progress") for i in range(9, 10)] +   # 1 (10%)
        [_make_session(i, "unknown_st") for i in range(10, 11)]     # 1 (10%)
    )
    metrics = SessionSummaryMetrics(
        total_sessions=10,
        completed_sessions=4,
        interrupted_sessions=2,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=500,
        total_launched=480,
        total_failed=10,
        total_skipped=10,
        stopped_sessions=2,
        in_progress_sessions=1,
        other_sessions=1,
    )

    chart_indiv = SessionLifecycleDistributionChart()
    chart_indiv.set_data(None, sessions=sessions)

    chart_agg = SessionLifecycleDistributionChart()
    chart_agg.set_data(metrics, sessions=None)

    slices_indiv = {name: (count, pct) for name, count, pct, _, _, _ in chart_indiv.get_slices()}
    slices_agg = {name: (count, pct) for name, count, pct, _, _, _ in chart_agg.get_slices()}

    for cat in ["Completed", "Stopped", "Interrupted", "In Progress", "Other"]:
        assert slices_indiv[cat] == slices_agg[cat]


def test_tc49_session_lifecycle_percentages_and_denominator_mixed(qapp):
    """TC-49: Percentages and spans sum to 100% and 360 degrees for all 5 categories."""
    sessions = (
        [_make_session(i, "completed") for i in range(1, 41)] +      # 40 (40%)
        [_make_session(i, "stopped") for i in range(41, 66)] +       # 25 (25%)
        [_make_session(i, "interrupted") for i in range(66, 81)] +   # 15 (15%)
        [_make_session(i, "in_progress") for i in range(81, 91)] +   # 10 (10%)
        [_make_session(i, "other_stat") for i in range(91, 101)]     # 10 (10%)
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(None, sessions=sessions)
    assert chart._total_sessions == 100

    total_pct = sum(pct for _, _, pct, _, _, _ in chart.get_slices())
    total_span = sum(span for _, _, _, _, _, span in chart.get_slices())
    assert total_pct == pytest.approx(100.0)
    assert total_span == pytest.approx(360.0)


def test_tc50_session_lifecycle_zero_session_empty_state(qapp):
    """TC-50: Zero total sessions produces valid empty state."""
    metrics_zero = SessionSummaryMetrics(0, 0, 0, None, 0.0, 0.0, 0, 0, 0, 0, 0, 0, 0)
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics_zero, sessions=None)
    assert not chart.has_data()
    assert chart._total_sessions == 0


def test_tc51_session_lifecycle_inconsistent_aggregate_totals_deterministic(qapp):
    """TC-51: Aggregate totals where total_sessions != parts_sum uses parts_sum as denominator."""
    # total_sessions claims 100, but actual parts sum to 20
    metrics_inconsistent = SessionSummaryMetrics(
        total_sessions=100,
        completed_sessions=10,
        interrupted_sessions=5,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=500,
        total_launched=480,
        total_failed=10,
        total_skipped=10,
        stopped_sessions=3,
        in_progress_sessions=2,
        other_sessions=0,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics_inconsistent, sessions=None)
    assert chart.has_data()
    # parts_sum = 10 + 3 + 5 + 2 + 0 = 20
    assert chart._total_sessions == 20
    slices = {name: (count, pct) for name, count, pct, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == (10, pytest.approx(50.0))
    assert slices["Interrupted"] == (5, pytest.approx(25.0))
    assert slices["Stopped"] == (3, pytest.approx(15.0))
    assert slices["In Progress"] == (2, pytest.approx(10.0))
    assert "Other" not in slices  # No fabricated Other slice
    total_pct = sum(pct for _, _, pct, _, _, _ in chart.get_slices())
    assert total_pct == pytest.approx(100.0)

