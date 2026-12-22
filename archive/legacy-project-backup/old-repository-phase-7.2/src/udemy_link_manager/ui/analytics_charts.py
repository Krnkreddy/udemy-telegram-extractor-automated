"""
udemy_link_manager/ui/analytics_charts.py — Native QPainter Analytics Visualizations
=====================================================================================

Provides high-performance, lightweight PySide6 QPainter canvas charts for the
Link Manager Analytics & Insights dashboard (Phase 5 Milestone 3):
- DailyVelocityBarChart: Time-series velocity bar chart (Dispatched vs Failed).
- DayOfWeekDistributionChart: 7-day radar and bar distribution charts.
- SessionLifecycleDistributionChart: Polished donut/pie lifecycle chart.
- CollectionDistributionChart: Horizontal ranking bar chart for collections.
- ChartCard: Themed card frame container with header, subtitle, and controls.

Strict Architectural Guarantees:
- Pure presentation layer: accepts frozen DTOs from analytics_service.
- Zero raw SQL execution, zero database connections, zero background threads.
- Deterministic rendering and mathematical correctness across all screen DPIs.
- Defensive handling of empty, single-element, zero-value, and large datasets.
- Fully compatible with the modern dark/light UI palette in styles.py.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from udemy_link_manager.services.analytics_service import (
    CollectionDistributionItem,
    DailyVelocityItem,
    DayOfWeekMetric,
    SessionDetailItem,
    SessionSummaryMetrics,
)


# ============================================================================
# Theme & Color Palette (Aligned with styles.py)
# ============================================================================

class ChartTheme:
    """Consistent color palette matching modern dark theme."""

    BG_CANVAS = QColor("#1a1c23")
    BG_CARD = QColor("#1a1c23")
    BORDER = QColor("#2d3139")
    TEXT_PRIMARY = QColor("#e2e8f0")
    TEXT_MUTED = QColor("#94a3b8")
    GRID_LINE = QColor("#262933")
    AXIS_LINE = QColor("#3b4252")
    HOVER_OVERLAY = QColor(255, 255, 255, 25)

    # Semantic Status & Series Colors
    COLOR_DISPATCHED = QColor("#10b981")     # Emerald Green
    COLOR_FAILED = QColor("#ef4444")         # Bright Red
    COLOR_COMPLETED = QColor("#10b981")      # Emerald Green
    COLOR_STOPPED = QColor("#f59e0b")        # Amber Orange
    COLOR_INTERRUPTED = QColor("#ef4444")    # Red
    COLOR_IN_PROGRESS = QColor("#3b82f6")    # Accessible Blue (Active / In Progress)
    COLOR_OTHER = QColor("#64748b")          # Slate Gray (Other / Unclassified)
    COLOR_SKIPPED = QColor("#64748b")        # Slate Gray
    COLOR_PRIMARY = QColor("#6366f1")        # Indigo
    COLOR_PRIMARY_ALPHA = QColor(99, 102, 241, 75)
    COLOR_ACCENT = QColor("#3b82f6")         # Blue

    # Distinct Categorical Palette for Collections
    COLLECTION_PALETTE = [
        QColor("#6366f1"),  # Indigo
        QColor("#3b82f6"),  # Blue
        QColor("#06b6d4"),  # Cyan
        QColor("#10b981"),  # Emerald
        QColor("#8b5cf6"),  # Purple
        QColor("#ec4899"),  # Pink
        QColor("#f59e0b"),  # Amber
        QColor("#14b8a6"),  # Teal
        QColor("#84cc16"),  # Lime
        QColor("#f97316"),  # Orange
    ]


# ============================================================================
# Base Canvas Chart Widget
# ============================================================================

class BaseCanvasChartWidget(QWidget):
    """
    Abstract base QWidget providing DPI-aware antialiased canvas painting,
    common header/legend layouts, empty-state placeholders, and hover tracking.
    """

    hover_changed = Signal(int)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        title: str = "",
        subtitle: str = "",
    ):
        super().__init__(parent)
        self._title = title
        self._subtitle = subtitle
        self._empty_message = "No data available in selected range"
        self._has_data = False
        self._hover_index = -1
        self._hover_pos: Optional[QPointF] = None

        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(QSize(280, 200))

    def sizeHint(self) -> QSize:
        return QSize(460, 280)

    def minimumSizeHint(self) -> QSize:
        return QSize(280, 200)

    def set_empty_message(self, message: str) -> None:
        self._empty_message = message
        self.update()

    def has_data(self) -> bool:
        return self._has_data

    def cleanup(self) -> None:
        """Release cached data structures and reset interactive state."""
        self._hover_index = -1
        self._hover_pos = None
        self._has_data = False
        self.update()

    def leaveEvent(self, event: Any) -> None:
        if self._hover_index != -1:
            self._hover_index = -1
            self._hover_pos = None
            self.hover_changed.emit(-1)
            self.update()
        if event is not None:
            super().leaveEvent(event)

    def draw_empty_state(self, painter: QPainter, rect: QRectF, message: Optional[str] = None) -> None:
        """Render a clean placeholder when no data is available."""
        msg = message or self._empty_message
        painter.save()

        # Dashed border box
        box_rect = rect.adjusted(12, 12, -12, -12)
        pen = QPen(ChartTheme.GRID_LINE, 1.5, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box_rect, 6, 6)

        # Muted text
        painter.setPen(ChartTheme.TEXT_MUTED)
        font = QFont(self.font())
        font.setPointSize(10)
        font.setItalic(True)
        painter.setFont(font)
        painter.drawText(box_rect, Qt.AlignmentFlag.AlignCenter, msg)

        painter.restore()

    def draw_header(self, painter: QPainter, rect: QRectF) -> float:
        """
        Draw title and subtitle at top of canvas.
        Returns the Y coordinate below the header area.
        """
        if not self._title and not self._subtitle:
            return rect.top()

        painter.save()
        y = rect.top() + 4.0

        if self._title:
            font_title = QFont(self.font())
            font_title.setPointSize(11)
            font_title.setBold(True)
            painter.setFont(font_title)
            painter.setPen(ChartTheme.TEXT_PRIMARY)
            painter.drawText(
                QRectF(rect.left() + 4, y, rect.width() - 8, 20),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                self._title,
            )
            y += 20.0

        if self._subtitle:
            font_sub = QFont(self.font())
            font_sub.setPointSize(9)
            painter.setFont(font_sub)
            painter.setPen(ChartTheme.TEXT_MUTED)
            painter.drawText(
                QRectF(rect.left() + 4, y, rect.width() - 8, 16),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                self._subtitle,
            )
            y += 18.0

        painter.restore()
        return y + 6.0


# ============================================================================
# 1. Daily Velocity Bar Chart (Activity & Trends)
# ============================================================================

class DailyVelocityBarChart(BaseCanvasChartWidget):
    """
    Renders daily launch velocity over time with stacked bars:
    - Green (Dispatched Requests)
    - Red (Failed Launches)
    - Date labels on X-axis (with collision-preventing adaptive stride)
    - Y-axis count ticks with horizontal grid lines
    - Interactive hover hit-testing and detailed tooltip
    """

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        title: str = "Launch Velocity Over Time",
        subtitle: str = "Daily Dispatched Requests vs Failed Launches",
    ):
        super().__init__(parent, title=title, subtitle=subtitle)
        self._items: Tuple[DailyVelocityItem, ...] = ()
        self._max_y: int = 10
        self._y_ticks: List[int] = [0, 5, 10]
        self._bar_rects: List[Tuple[QRectF, QRectF, DailyVelocityItem]] = []
        self._timezone_name: str = "UTC"

    def set_data(
        self,
        items: Sequence[DailyVelocityItem],
        timezone_name: str = "UTC",
    ) -> None:
        """Load velocity data and pre-calculate scale geometry."""
        self._items = tuple(items)
        self._timezone_name = timezone_name
        self._has_data = len(self._items) > 0 and any(
            (item.launch_requests > 0 or item.failed_launches > 0) for item in self._items
        )

        if self._has_data:
            max_val = max(
                (item.launch_requests + item.failed_launches) for item in self._items
            )
            self._max_y, self._y_ticks = self._calculate_nice_y_scale(max_val)
        else:
            self._max_y = 10
            self._y_ticks = [0, 5, 10]

        self._hover_index = -1
        self._bar_rects.clear()
        self.update()

    def get_items(self) -> Tuple[DailyVelocityItem, ...]:
        return self._items

    @staticmethod
    def _calculate_nice_y_scale(max_val: int) -> Tuple[int, List[int]]:
        """Calculate clean rounded Y ticks (e.g. 5, 10, 20, 50, 100)."""
        if max_val <= 0:
            return 5, [0, 1, 2, 3, 4, 5]
        if max_val <= 5:
            return 5, list(range(6))

        exp = math.floor(math.log10(max_val))
        mag = 10 ** exp
        frac = max_val / mag

        if frac <= 1.5:
            step = 0.2 * mag
        elif frac <= 3.0:
            step = 0.5 * mag
        elif frac <= 7.0:
            step = 1.0 * mag
        else:
            step = 2.0 * mag

        step_int = max(1, int(math.ceil(step)))
        top = int(math.ceil(max_val / step_int) * step_int)
        if top < max_val:
            top += step_int

        ticks = list(range(0, top + step_int, step_int))
        return top, ticks

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        rect = QRectF(self.rect())
        header_bottom = self.draw_header(painter, rect)

        # Draw Legend at top-right
        self._draw_legend(painter, rect, header_bottom)

        if not self._has_data or not self._items:
            plot_rect = QRectF(rect.left(), header_bottom, rect.width(), rect.bottom() - header_bottom)
            self.draw_empty_state(painter, plot_rect, "No launch activity recorded in selected range")
            return

        # Layout plotting area
        left_margin = 46.0
        bottom_margin = 32.0
        right_margin = 16.0
        top_margin = max(header_bottom, 36.0)

        plot_rect = QRectF(
            rect.left() + left_margin,
            top_margin,
            rect.width() - left_margin - right_margin,
            rect.bottom() - top_margin - bottom_margin,
        )

        if plot_rect.width() <= 10 or plot_rect.height() <= 10:
            return

        # 1. Horizontal grid lines & Y labels
        self._draw_y_axis(painter, plot_rect)

        # 2. Draw Stacked Bars
        self._draw_bars(painter, plot_rect)

        # 3. Baseline Axis
        painter.setPen(QPen(ChartTheme.AXIS_LINE, 1.0))
        painter.drawLine(
            QPointF(plot_rect.left(), plot_rect.bottom()),
            QPointF(plot_rect.right(), plot_rect.bottom()),
        )

    def _draw_legend(self, painter: QPainter, rect: QRectF, header_bottom: float) -> None:
        painter.save()
        font = QFont(self.font())
        font.setPointSize(9)
        painter.setFont(font)

        items = [
            ("Dispatched", ChartTheme.COLOR_DISPATCHED),
            ("Failed", ChartTheme.COLOR_FAILED),
        ]

        x = rect.right() - 16.0
        y = 12.0

        for label, color in reversed(items):
            fm = QFontMetrics(font)
            text_w = fm.horizontalAdvance(label)
            x -= text_w
            painter.setPen(ChartTheme.TEXT_MUTED)
            painter.drawText(QRectF(x, y - 2, text_w, 16), Qt.AlignmentFlag.AlignVCenter, label)

            x -= 14.0
            painter.setBrush(color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(x, y + 2, 10, 10), 2, 2)
            x -= 12.0

        painter.restore()

    def _draw_y_axis(self, painter: QPainter, plot_rect: QRectF) -> None:
        painter.save()
        font = QFont(self.font())
        font.setPointSize(8)
        painter.setFont(font)

        grid_pen = QPen(ChartTheme.GRID_LINE, 1.0, Qt.PenStyle.SolidLine)
        text_pen = ChartTheme.TEXT_MUTED

        for tick in self._y_ticks:
            frac = tick / max(1, self._max_y)
            y = plot_rect.bottom() - (frac * plot_rect.height())

            # Grid line
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(plot_rect.left(), y), QPointF(plot_rect.right(), y))

            # Label
            painter.setPen(text_pen)
            lbl = f"{tick:,}"
            painter.drawText(
                QRectF(plot_rect.left() - 44, y - 8, 38, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                lbl,
            )

        painter.restore()

    def _draw_bars(self, painter: QPainter, plot_rect: QRectF) -> None:
        painter.save()
        self._bar_rects.clear()

        n = len(self._items)
        if n == 0:
            painter.restore()
            return

        slot_width = plot_rect.width() / n
        bar_spacing = max(2.0, slot_width * 0.18)
        bar_width = max(2.0, min(36.0, slot_width - bar_spacing))

        font_x = QFont(self.font())
        font_x.setPointSize(8)
        painter.setFont(font_x)
        fm = QFontMetrics(font_x)

        # Adaptive label stride to prevent overlapping dates across arbitrary custom ranges
        label_width_est = 48.0
        max_labels = max(1, int(plot_rect.width() / label_width_est))
        stride = max(1, int(math.ceil(n / max_labels)))
        last_center_x = plot_rect.left() + (n - 0.5) * slot_width
        prev_drawn_center_x = -1e9

        for i, item in enumerate(self._items):
            center_x = plot_rect.left() + (i + 0.5) * slot_width
            bar_x = center_x - (bar_width / 2.0)

            total = item.launch_requests + item.failed_launches
            frac_total = min(1.0, total / max(1, self._max_y))
            total_h = frac_total * plot_rect.height()

            frac_dispatched = item.launch_requests / max(1, total) if total > 0 else 0.0
            dispatched_h = total_h * frac_dispatched
            failed_h = total_h - dispatched_h

            base_y = plot_rect.bottom()

            # Dispatched (Green) bottom segment
            dispatched_rect = QRectF(bar_x, base_y - dispatched_h, bar_width, dispatched_h)
            # Failed (Red) top segment
            failed_rect = QRectF(bar_x, base_y - total_h, bar_width, failed_h)

            full_bar_rect = QRectF(bar_x, base_y - total_h, bar_width, max(2.0, total_h))
            self._bar_rects.append((dispatched_rect, failed_rect, item))

            is_hover = (i == self._hover_index)

            # Draw green dispatched segment
            if dispatched_h > 0.5:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(ChartTheme.COLOR_DISPATCHED)
                painter.drawRoundedRect(dispatched_rect, 2, 2)

            # Draw red failed segment
            if failed_h > 0.5:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(ChartTheme.COLOR_FAILED)
                painter.drawRoundedRect(failed_rect, 2, 2)

            # Hover highlight outline
            if is_hover:
                painter.setPen(QPen(QColor(255, 255, 255, 180), 1.5))
                painter.setBrush(ChartTheme.HOVER_OVERLAY)
                painter.drawRoundedRect(
                    QRectF(bar_x - 1, base_y - total_h - 1, bar_width + 2, total_h + 2),
                    3,
                    3,
                )

            # X-axis Date label (prevent horizontal collision with final label on multi-day windows)
            is_last = (i == n - 1)
            can_draw_regular = (
                (i % stride == 0)
                and (center_x - prev_drawn_center_x >= label_width_est)
                and (last_center_x - center_x >= label_width_est)
            )
            can_draw_last = is_last and (center_x - prev_drawn_center_x >= label_width_est or prev_drawn_center_x < 0)
            if can_draw_regular or can_draw_last:
                prev_drawn_center_x = center_x
                # Format "YYYY-MM-DD" -> "MM-DD"
                date_display = item.date_str
                if len(date_display) == 10 and date_display[4] == "-":
                    date_display = date_display[5:]  # "MM-DD"

                painter.setPen(ChartTheme.TEXT_MUTED if not is_hover else ChartTheme.TEXT_PRIMARY)
                painter.drawText(
                    QRectF(center_x - (label_width_est / 2), plot_rect.bottom() + 4, label_width_est, 18),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                    date_display,
                )

        painter.restore()

    def mouseMoveEvent(self, event: Any) -> None:
        pos = event.position() if hasattr(event, "position") else event.pos()
        old_idx = self._hover_index
        new_idx = -1

        for i, (disp_rect, fail_rect, item) in enumerate(self._bar_rects):
            union_rect = disp_rect.united(fail_rect)
            # Expand hit-test horizontally to slot width
            hit_rect = union_rect.adjusted(-4, -10, 4, 10)
            if hit_rect.contains(pos):
                new_idx = i
                break

        if new_idx != old_idx:
            self._hover_index = new_idx
            self._hover_pos = pos
            self.hover_changed.emit(new_idx)
            self.update()

            if new_idx >= 0 and new_idx < len(self._items):
                item = self._items[new_idx]
                total = item.launch_requests + item.failed_launches
                rate = (item.launch_requests / total * 100.0) if total > 0 else 100.0
                tip = (
                    f"Date: {item.date_str} ({self._timezone_name})\n"
                    f"Dispatched: {item.launch_requests:,}\n"
                    f"Failed: {item.failed_launches:,}\n"
                    f"Total: {total:,}\n"
                    f"Success Rate: {rate:.1f}%"
                )
                global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                QToolTip.showText(global_pos, tip, self)
            else:
                QToolTip.hideText()

        super().mouseMoveEvent(event)


# ============================================================================
# 2. Day-of-Week Distribution Chart (Radar / Spider & Bar Modes)
# ============================================================================

class DayOfWeekDistributionChart(BaseCanvasChartWidget):
    """
    Renders 7-day launch distribution across Monday through Sunday.
    Supports two view modes:
    - Radar / Spider Polar Chart (as designated in §8.1 / §11.1)
    - 7-Day Clustered Bar Chart
    """

    MODE_RADAR = "radar"
    MODE_BAR = "bar"

    DAY_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        title: str = "Day-of-Week Distribution",
        subtitle: str = "Historical Launch Volume by Day of Week",
    ):
        super().__init__(parent, title=title, subtitle=subtitle)
        self._mode = self.MODE_RADAR
        self._metrics: List[DayOfWeekMetric] = []
        self._max_pct: float = 20.0
        self._vertex_points: List[Tuple[QPointF, DayOfWeekMetric]] = []
        self._bar_rects: List[Tuple[QRectF, DayOfWeekMetric]] = []

    def set_data(self, metrics: Sequence[DayOfWeekMetric] | Dict[int, DayOfWeekMetric]) -> None:
        """Load 7-day metrics dictionary or sequence and calculate bounds."""
        if isinstance(metrics, dict):
            # Sort by day_index 0..6 (Mon..Sun)
            sorted_items = [metrics.get(i) for i in range(7)]
            self._metrics = [
                m if m is not None else DayOfWeekMetric(i, self.DAY_LABELS[i], 0, 0, 0.0)
                for i, m in enumerate(sorted_items)
            ]
        else:
            self._metrics = list(metrics)

        total_reqs = sum(m.launch_requests for m in self._metrics)
        self._has_data = len(self._metrics) > 0 and total_reqs > 0

        if self._has_data:
            max_p = max((m.percentage for m in self._metrics), default=0.0)
            self._max_pct = max(10.0, math.ceil(max_p / 5.0) * 5.0)
        else:
            self._max_pct = 20.0

        self._hover_index = -1
        self._vertex_points.clear()
        self._bar_rects.clear()
        self.update()

    def set_view_mode(self, mode: str) -> None:
        if mode in (self.MODE_RADAR, self.MODE_BAR) and mode != self._mode:
            self._mode = mode
            self._hover_index = -1
            self.update()

    def toggle_view_mode(self) -> str:
        new_mode = self.MODE_BAR if self._mode == self.MODE_RADAR else self.MODE_RADAR
        self.set_view_mode(new_mode)
        return new_mode

    def get_view_mode(self) -> str:
        return self._mode

    def get_metrics(self) -> Tuple[DayOfWeekMetric, ...]:
        return tuple(self._metrics)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        rect = QRectF(self.rect())
        header_bottom = self.draw_header(painter, rect)

        if not self._has_data or not self._metrics:
            plot_rect = QRectF(rect.left(), header_bottom, rect.width(), rect.bottom() - header_bottom)
            self.draw_empty_state(painter, plot_rect, "No launch activity recorded for day distribution")
            return

        plot_rect = QRectF(
            rect.left() + 16,
            header_bottom,
            rect.width() - 32,
            rect.bottom() - header_bottom - 12,
        )

        if self._mode == self.MODE_RADAR:
            self._paint_radar_chart(painter, plot_rect)
        else:
            self._paint_bar_chart(painter, plot_rect)

    def _paint_radar_chart(self, painter: QPainter, rect: QRectF) -> None:
        painter.save()
        self._vertex_points.clear()

        cx = rect.center().x()
        cy = rect.center().y()
        radius = min(rect.width(), rect.height()) / 2.0 - 32.0

        if radius <= 10.0:
            painter.restore()
            return

        num_spokes = 7
        angles = [-math.pi / 2.0 + (i * 2.0 * math.pi / num_spokes) for i in range(num_spokes)]

        # 1. Concentric Grid Polygons (25%, 50%, 75%, 100%)
        grid_pen = QPen(ChartTheme.GRID_LINE, 1.0, Qt.PenStyle.SolidLine)
        for ring_frac in (0.25, 0.50, 0.75, 1.0):
            ring_r = radius * ring_frac
            poly = QPolygonF()
            for angle in angles:
                px = cx + ring_r * math.cos(angle)
                py = cy + ring_r * math.sin(angle)
                poly.append(QPointF(px, py))

            painter.setPen(grid_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolygon(poly)

            # Ring percentage label on top spoke
            top_y = cy - ring_r
            pct_val = self._max_pct * ring_frac
            font_pct = QFont(self.font())
            font_pct.setPointSize(7)
            painter.setFont(font_pct)
            painter.setPen(ChartTheme.TEXT_MUTED)
            painter.drawText(
                QRectF(cx + 4, top_y - 6, 32, 12),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{pct_val:.0f}%",
            )

        # 2. Radial Spokes & Day Labels
        spoke_pen = QPen(ChartTheme.AXIS_LINE, 1.0, Qt.PenStyle.DashLine)
        font_label = QFont(self.font())
        font_label.setPointSize(9)
        font_label.setBold(True)
        painter.setFont(font_label)

        for i, angle in enumerate(angles):
            px = cx + radius * math.cos(angle)
            py = cy + radius * math.sin(angle)

            painter.setPen(spoke_pen)
            painter.drawLine(QPointF(cx, cy), QPointF(px, py))

            # External Label Position
            lx = cx + (radius + 20.0) * math.cos(angle)
            ly = cy + (radius + 18.0) * math.sin(angle)

            day_name = self.DAY_LABELS[i] if i < len(self.DAY_LABELS) else f"D{i}"
            is_hover = (i == self._hover_index)
            painter.setPen(ChartTheme.TEXT_PRIMARY if is_hover else ChartTheme.TEXT_MUTED)
            painter.drawText(
                QRectF(lx - 20, ly - 8, 40, 16),
                Qt.AlignmentFlag.AlignCenter,
                day_name,
            )

        # 3. Data Polygon
        data_poly = QPolygonF()
        for i, metric in enumerate(self._metrics):
            if i >= num_spokes:
                break
            angle = angles[i]
            frac = min(1.0, max(0.0, metric.percentage / max(1.0, self._max_pct)))
            r = radius * frac
            pt = QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle))
            data_poly.append(pt)
            self._vertex_points.append((pt, metric))

        # Fill & Stroke Data Polygon
        painter.setPen(QPen(ChartTheme.COLOR_PRIMARY, 2.0))
        painter.setBrush(QBrush(ChartTheme.COLOR_PRIMARY_ALPHA))
        painter.drawPolygon(data_poly)

        # 4. Vertex Markers
        for i, (pt, metric) in enumerate(self._vertex_points):
            is_hover = (i == self._hover_index)
            marker_r = 5.0 if is_hover else 3.5
            painter.setPen(QPen(QColor("#ffffff") if is_hover else ChartTheme.COLOR_PRIMARY, 1.5))
            painter.setBrush(ChartTheme.COLOR_PRIMARY if not is_hover else QColor("#ffffff"))
            painter.drawEllipse(pt, marker_r, marker_r)

        painter.restore()

    def _paint_bar_chart(self, painter: QPainter, rect: QRectF) -> None:
        painter.save()
        self._bar_rects.clear()

        n = len(self._metrics)
        if n == 0:
            painter.restore()
            return

        slot_w = rect.width() / n
        bar_w = min(42.0, max(12.0, slot_w * 0.65))
        base_y = rect.bottom() - 24.0

        font = QFont(self.font())
        font.setPointSize(8)
        painter.setFont(font)

        for i, metric in enumerate(self._metrics):
            cx = rect.left() + (i + 0.5) * slot_w
            bx = cx - (bar_w / 2.0)

            frac = min(1.0, max(0.0, metric.percentage / max(1.0, self._max_pct)))
            bh = frac * (base_y - rect.top() - 16.0)

            bar_rect = QRectF(bx, base_y - bh, bar_w, max(2.0, bh))
            self._bar_rects.append((bar_rect, metric))

            is_hover = (i == self._hover_index)

            # Draw bar
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ChartTheme.COLOR_PRIMARY if not is_hover else ChartTheme.COLOR_ACCENT)
            painter.drawRoundedRect(bar_rect, 3, 3)

            # Top percentage label
            painter.setPen(ChartTheme.TEXT_MUTED if not is_hover else ChartTheme.TEXT_PRIMARY)
            painter.drawText(
                QRectF(cx - 24, base_y - bh - 16, 48, 14),
                Qt.AlignmentFlag.AlignCenter,
                f"{metric.percentage:.1f}%",
            )

            # Day label below
            painter.drawText(
                QRectF(cx - 20, base_y + 4, 40, 16),
                Qt.AlignmentFlag.AlignCenter,
                metric.day_name[:3],
            )

        # Baseline
        painter.setPen(QPen(ChartTheme.AXIS_LINE, 1.0))
        painter.drawLine(QPointF(rect.left(), base_y), QPointF(rect.right(), base_y))

        painter.restore()

    def mouseMoveEvent(self, event: Any) -> None:
        pos = event.position() if hasattr(event, "position") else event.pos()
        old_idx = self._hover_index
        new_idx = -1

        if self._mode == self.MODE_RADAR:
            # Vertex proximity check
            best_dist = 22.0
            for i, (pt, _) in enumerate(self._vertex_points):
                d = math.hypot(pos.x() - pt.x(), pos.y() - pt.y())
                if d < best_dist:
                    best_dist = d
                    new_idx = i
        else:
            # Bar rect containment
            for i, (b_rect, _) in enumerate(self._bar_rects):
                if b_rect.adjusted(-4, -10, 4, 10).contains(pos):
                    new_idx = i
                    break

        if new_idx != old_idx:
            self._hover_index = new_idx
            self.hover_changed.emit(new_idx)
            self.update()

            if new_idx >= 0 and new_idx < len(self._metrics):
                m = self._metrics[new_idx]
                tip = (
                    f"{m.day_name}\n"
                    f"Dispatched: {m.launch_requests:,}\n"
                    f"Failed: {m.failed_launches:,}\n"
                    f"Share: {m.percentage:.1f}%"
                )
                global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                QToolTip.showText(global_pos, tip, self)
            else:
                QToolTip.hideText()

        super().mouseMoveEvent(event)


# ============================================================================
# 3. Session Lifecycle Distribution Chart (Session Performance)
# ============================================================================

class SessionLifecycleDistributionChart(BaseCanvasChartWidget):
    """
    Renders session lifecycle status breakdown as a polished Donut / Pie chart:
    - Completed (Emerald Green)
    - Stopped (Amber Orange)
    - Interrupted (Red)
    - Center stat card displaying total session count
    - Right-hand side status legend with percentages
    """

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        title: str = "Session Lifecycle Distribution",
        subtitle: str = "Completed vs Stopped vs Interrupted Sessions",
    ):
        super().__init__(parent, title=title, subtitle=subtitle)
        self._metrics: Optional[SessionSummaryMetrics] = None
        self._slices: List[Tuple[str, int, float, QColor, float, float]] = []  # name, count, pct, color, start_deg, span_deg
        self._total_sessions: int = 0
        self._center_pt = QPointF(0, 0)
        self._outer_radius = 50.0
        self._inner_radius = 30.0

    def set_data(
        self,
        metrics: Optional[SessionSummaryMetrics] = None,
        sessions: Optional[Sequence[SessionDetailItem]] = None,
    ) -> None:
        """
        Load session lifecycle telemetry using canonical status classification (§5.1, §8.1, Milestone 3.4).

        Authoritative Classification Rules:
        1. When `sessions` is explicitly supplied as an empty sequence (`sessions == []`):
           - Explicitly renders a clean empty state (`has_data = False`, `total_sessions = 0`).
           - Does NOT fall back to unrelated aggregate metrics.
        2. When individual session records (`sessions`) are provided and non-empty:
           - Ground truth denominator is strictly `len(sessions)`.
           - Canonical 5-category partitioning:
             * 'completed'   -> Completed (Emerald Green)
             * 'stopped'     -> Stopped (Amber Orange)
             * 'interrupted' -> Interrupted (Bright Red)
             * 'in_progress' -> In Progress (Accessible Blue)
             * NULL, empty, or unrecognized -> Other (Slate Gray)
        3. When `sessions is None` (individual records not supplied) and `metrics` is provided:
           - Reads canonical 5 categories directly from DTO:
             `completed_sessions`, `stopped_sessions`, `interrupted_sessions`,
             `in_progress_sessions`, and `other_sessions`.
           - Authoritative denominator is the sum of parts (`parts_sum`).
           - If `parts_sum <= 0`, renders clean empty state.
           - Ensures equivalent datasets yield matching slices and percentages across both paths.
        4. When both `sessions` and `metrics` are None, or total sessions evaluate to <= 0:
           - Renders a clean empty state with `has_data = False`.
        """
        self._metrics = metrics
        self._slices.clear()

        # Contract 1: Explicitly supplied empty session collection (sessions == [])
        if sessions is not None and len(sessions) == 0:
            self._has_data = False
            self._total_sessions = 0
            self._hover_index = -1
            self.update()
            return

        # Contract 2: Individual Session Records Available
        if sessions is not None and len(sessions) > 0:
            self._total_sessions = len(sessions)
            comp_count = 0
            stopped_count = 0
            inter_count = 0
            in_prog_count = 0
            other_count = 0

            for s in sessions:
                st = (s.status or "").strip().lower() if s.status is not None else ""
                if st == "completed":
                    comp_count += 1
                elif st == "stopped":
                    stopped_count += 1
                elif st == "interrupted":
                    inter_count += 1
                elif st == "in_progress":
                    in_prog_count += 1
                else:
                    other_count += 1

            raw_items = [
                ("Completed", comp_count, ChartTheme.COLOR_COMPLETED),
                ("Stopped", stopped_count, ChartTheme.COLOR_STOPPED),
                ("Interrupted", inter_count, ChartTheme.COLOR_INTERRUPTED),
                ("In Progress", in_prog_count, ChartTheme.COLOR_IN_PROGRESS),
            ]
            if other_count > 0:
                raw_items.append(("Other", other_count, ChartTheme.COLOR_OTHER))

        # Contract 3: Aggregate Metrics Fallback (sessions is None)
        elif metrics is not None and metrics.total_sessions > 0:
            comp_count = max(0, metrics.completed_sessions)
            stopped_count = max(0, getattr(metrics, "stopped_sessions", 0))
            inter_count = max(0, metrics.interrupted_sessions)
            in_prog_count = max(0, getattr(metrics, "in_progress_sessions", 0))
            other_count = max(0, getattr(metrics, "other_sessions", 0))

            parts_sum = comp_count + stopped_count + inter_count + in_prog_count + other_count
            if parts_sum <= 0:
                self._has_data = False
                self._total_sessions = 0
                self._hover_index = -1
                self.update()
                return

            self._total_sessions = parts_sum

            raw_items = [
                ("Completed", comp_count, ChartTheme.COLOR_COMPLETED),
                ("Stopped", stopped_count, ChartTheme.COLOR_STOPPED),
                ("Interrupted", inter_count, ChartTheme.COLOR_INTERRUPTED),
                ("In Progress", in_prog_count, ChartTheme.COLOR_IN_PROGRESS),
            ]
            if other_count > 0:
                raw_items.append(("Other", other_count, ChartTheme.COLOR_OTHER))

        # Contract 4: Empty / Zero / None
        else:
            self._has_data = False
            self._total_sessions = 0
            self._hover_index = -1
            self.update()
            return

        # Slices geometry calculation (360 degrees partitioned proportionally)
        start_angle = 90.0  # Top
        for name, count, color in raw_items:
            pct = (count / self._total_sessions * 100.0) if self._total_sessions > 0 else 0.0
            span = (count / self._total_sessions * 360.0) if self._total_sessions > 0 else 0.0
            self._slices.append((name, count, pct, color, start_angle, span))
            start_angle += span

        self._has_data = self._total_sessions > 0 and any(count > 0 for _, count, _ in raw_items)
        self._hover_index = -1
        self.update()

    def get_slices(self) -> List[Tuple[str, int, float, QColor, float, float]]:
        return list(self._slices)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        rect = QRectF(self.rect())
        header_bottom = self.draw_header(painter, rect)

        if not self._has_data or self._total_sessions <= 0:
            plot_rect = QRectF(rect.left(), header_bottom, rect.width(), rect.bottom() - header_bottom)
            self.draw_empty_state(painter, plot_rect, "No session lifecycle telemetry recorded")
            return

        # Layout: Donut on Left, Legend on Right
        avail_rect = QRectF(
            rect.left() + 16,
            header_bottom,
            rect.width() - 32,
            rect.bottom() - header_bottom - 12,
        )

        donut_width = min(avail_rect.width() * 0.55, avail_rect.height())
        donut_rect = QRectF(avail_rect.left(), avail_rect.top(), donut_width, avail_rect.height())
        legend_rect = QRectF(
            donut_rect.right() + 12,
            avail_rect.top(),
            avail_rect.right() - donut_rect.right() - 12,
            avail_rect.height(),
        )

        self._paint_donut(painter, donut_rect)
        self._paint_legend(painter, legend_rect)

    def _paint_donut(self, painter: QPainter, rect: QRectF) -> None:
        painter.save()
        cx = rect.center().x()
        cy = rect.center().y()
        self._center_pt = QPointF(cx, cy)

        self._outer_radius = min(rect.width(), rect.height()) / 2.0 - 12.0
        self._inner_radius = self._outer_radius * 0.60

        if self._outer_radius <= 10.0:
            painter.restore()
            return

        donut_box = QRectF(
            cx - self._outer_radius,
            cy - self._outer_radius,
            self._outer_radius * 2,
            self._outer_radius * 2,
        )

        # Draw Slices
        for i, (name, count, pct, color, start_deg, span_deg) in enumerate(self._slices):
            if span_deg <= 0.1:
                continue

            is_hover = (i == self._hover_index)
            draw_box = donut_box.adjusted(-2, -2, 2, 2) if is_hover else donut_box

            path = QPainterPath()
            # Qt angles: in 1/16th of a degree
            path.arcMoveTo(draw_box, start_deg)
            path.arcTo(draw_box, start_deg, span_deg)
            inner_box = QRectF(
                cx - self._inner_radius,
                cy - self._inner_radius,
                self._inner_radius * 2,
                self._inner_radius * 2,
            )
            path.arcTo(inner_box, start_deg + span_deg, -span_deg)
            path.closeSubpath()

            painter.setPen(QPen(ChartTheme.BG_CANVAS, 2.0))
            painter.setBrush(color if not is_hover else color.lighter(115))
            painter.drawPath(path)

        # Center Hole
        hole_path = QPainterPath()
        hole_path.addEllipse(QPointF(cx, cy), self._inner_radius, self._inner_radius)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ChartTheme.BG_CARD)
        painter.drawPath(hole_path)

        # Center Text: Total Sessions
        font_total = QFont(self.font())
        font_total.setPointSize(14)
        font_total.setBold(True)
        painter.setFont(font_total)
        painter.setPen(ChartTheme.TEXT_PRIMARY)
        painter.drawText(
            QRectF(cx - self._inner_radius, cy - 14, self._inner_radius * 2, 18),
            Qt.AlignmentFlag.AlignCenter,
            f"{self._total_sessions:,}",
        )

        font_lbl = QFont(self.font())
        font_lbl.setPointSize(8)
        painter.setFont(font_lbl)
        painter.setPen(ChartTheme.TEXT_MUTED)
        painter.drawText(
            QRectF(cx - self._inner_radius, cy + 4, self._inner_radius * 2, 14),
            Qt.AlignmentFlag.AlignCenter,
            "SESSIONS",
        )

        painter.restore()

    def _paint_legend(self, painter: QPainter, rect: QRectF) -> None:
        painter.save()
        y = rect.top() + (rect.height() - (len(self._slices) * 28.0)) / 2.0
        y = max(rect.top() + 8.0, y)

        font_name = QFont(self.font())
        font_name.setPointSize(9)
        painter.setFont(font_name)

        for i, (name, count, pct, color, _, _) in enumerate(self._slices):
            is_hover = (i == self._hover_index)

            # Color Pill
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(rect.left(), y + 3, 12, 12), 2, 2)

            # Name Label
            painter.setPen(ChartTheme.TEXT_PRIMARY if is_hover else ChartTheme.TEXT_MUTED)
            painter.drawText(
                QRectF(rect.left() + 18, y, rect.width() - 80, 18),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                name,
            )

            # Count & Percentage Label
            val_str = f"{count:,} ({pct:.0f}%)"
            painter.setPen(ChartTheme.TEXT_PRIMARY)
            painter.drawText(
                QRectF(rect.right() - 84, y, 80, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                val_str,
            )

            y += 26.0

        painter.restore()

    def mouseMoveEvent(self, event: Any) -> None:
        pos = event.position() if hasattr(event, "position") else event.pos()
        dx = pos.x() - self._center_pt.x()
        dy = -(pos.y() - self._center_pt.y())  # inverted Y for standard Cartesian
        dist = math.hypot(dx, dy)

        old_idx = self._hover_index
        new_idx = -1

        if self._inner_radius <= dist <= (self._outer_radius + 4):
            # Calculate angle in degrees [0..360) starting from positive X-axis
            angle_rad = math.atan2(dy, dx)
            angle_deg = math.degrees(angle_rad)
            if angle_deg < 0:
                angle_deg += 360.0

            for i, (name, count, pct, _, start_deg, span_deg) in enumerate(self._slices):
                # Normalize start_deg to [0..360)
                norm_start = start_deg % 360.0
                norm_end = (start_deg + span_deg) % 360.0

                if span_deg >= 359.9:
                    new_idx = i
                    break

                if norm_start <= norm_end:
                    if norm_start <= angle_deg <= norm_end:
                        new_idx = i
                        break
                else:
                    if angle_deg >= norm_start or angle_deg <= norm_end:
                        new_idx = i
                        break

        if new_idx != old_idx:
            self._hover_index = new_idx
            self.hover_changed.emit(new_idx)
            self.update()

            if new_idx >= 0 and new_idx < len(self._slices):
                name, count, pct, _, _, _ = self._slices[new_idx]
                tip = f"{name} Sessions\nCount: {count:,}\nShare: {pct:.1f}%"
                global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                QToolTip.showText(global_pos, tip, self)
            else:
                QToolTip.hideText()

        super().mouseMoveEvent(event)


# ============================================================================
# 4. Collection Distribution Chart (Course Insights & Collections)
# ============================================================================

class CollectionDistributionChart(BaseCanvasChartWidget):
    """
    Renders distribution of distinct courses across user collections:
    - Horizontal ranked bars
    - Proportional length matching course count
    - Categorical palette styling
    - Course count badges and interactive tooltips
    """

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        title: str = "Collection Distribution",
        subtitle: str = "Distinct Courses per Collection",
    ):
        super().__init__(parent, title=title, subtitle=subtitle)
        self._items: Tuple[CollectionDistributionItem, ...] = ()
        self._max_count: int = 1
        self._row_rects: List[Tuple[QRectF, CollectionDistributionItem]] = []

    def set_data(self, items: Sequence[CollectionDistributionItem]) -> None:
        """Load collection distribution items and calculate scaling."""
        self._items = tuple(items)
        self._has_data = len(self._items) > 0 and any(item.course_count > 0 for item in self._items)

        if self._has_data:
            self._max_count = max(1, max(item.course_count for item in self._items))
        else:
            self._max_count = 1

        self._hover_index = -1
        self._row_rects.clear()
        self.update()

    def get_items(self) -> Tuple[CollectionDistributionItem, ...]:
        return self._items

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        rect = QRectF(self.rect())
        header_bottom = self.draw_header(painter, rect)

        if not self._has_data or not self._items:
            plot_rect = QRectF(rect.left(), header_bottom, rect.width(), rect.bottom() - header_bottom)
            self.draw_empty_state(painter, plot_rect, "No collections configured or courses assigned")
            return

        plot_rect = QRectF(
            rect.left() + 16,
            header_bottom,
            rect.width() - 32,
            rect.bottom() - header_bottom - 8,
        )

        self._paint_horizontal_bars(painter, plot_rect)

    def _paint_horizontal_bars(self, painter: QPainter, rect: QRectF) -> None:
        painter.save()
        self._row_rects.clear()

        n = min(len(self._items), 12)  # Cap visible bars to top 12
        if n == 0:
            painter.restore()
            return

        row_h = rect.height() / n
        bar_h = min(20.0, max(8.0, row_h * 0.55))

        label_w = min(120.0, rect.width() * 0.32)
        count_w = 44.0
        bar_avail_w = rect.width() - label_w - count_w - 16.0

        font = QFont(self.font())
        font.setPointSize(9)
        painter.setFont(font)

        for i in range(n):
            item = self._items[i]
            y = rect.top() + i * row_h
            cy = y + (row_h / 2.0)
            by = cy - (bar_h / 2.0)

            is_hover = (i == self._hover_index)
            color = ChartTheme.COLLECTION_PALETTE[i % len(ChartTheme.COLLECTION_PALETTE)]

            # 1. Collection Name Label
            painter.setPen(ChartTheme.TEXT_PRIMARY if is_hover else ChartTheme.TEXT_MUTED)
            fm = QFontMetrics(font)
            elided_name = fm.elidedText(item.collection_name, Qt.TextElideMode.ElideRight, int(label_w - 8))
            painter.drawText(
                QRectF(rect.left(), y, label_w - 8, row_h),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                elided_name,
            )

            # 2. Horizontal Bar
            frac = min(1.0, max(0.0, item.course_count / max(1, self._max_count)))
            bw = frac * bar_avail_w
            bar_x = rect.left() + label_w
            bar_rect = QRectF(bar_x, by, max(4.0, bw), bar_h)
            self._row_rects.append((bar_rect, item))

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color if not is_hover else color.lighter(115))
            painter.drawRoundedRect(bar_rect, 3, 3)

            # 3. Count Badge
            painter.setPen(ChartTheme.TEXT_PRIMARY)
            painter.drawText(
                QRectF(bar_x + bw + 8, y, count_w, row_h),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{item.course_count:,}",
            )

        painter.restore()

    def mouseMoveEvent(self, event: Any) -> None:
        pos = event.position() if hasattr(event, "position") else event.pos()
        old_idx = self._hover_index
        new_idx = -1

        for i, (b_rect, _) in enumerate(self._row_rects):
            # Expand hit-test vertically to full row height
            if b_rect.adjusted(-60, -4, 50, 4).contains(pos):
                new_idx = i
                break

        if new_idx != old_idx:
            self._hover_index = new_idx
            self.hover_changed.emit(new_idx)
            self.update()

            if new_idx >= 0 and new_idx < len(self._items):
                item = self._items[new_idx]
                tip = f"Collection: {item.collection_name}\nDistinct Courses: {item.course_count:,}"
                global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                QToolTip.showText(global_pos, tip, self)
            else:
                QToolTip.hideText()

        super().mouseMoveEvent(event)


# ============================================================================
# 5. Chart Card Container Frame (Themed Card Container)
# ============================================================================

class ChartCard(QFrame):
    """
    Standard card container widget wrapping any BaseCanvasChartWidget:
    - Stylized container with border matching #metricCard
    - Header with title, optional subtitle/badge, and action toggle buttons
    """

    def __init__(
        self,
        chart_widget: BaseCanvasChartWidget,
        title: str = "",
        subtitle: str = "",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("metricCard")
        self.chart = chart_widget

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        # Header Row
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("metricTitle")
        header_layout.addWidget(self.title_label)

        header_layout.addStretch()

        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setStyleSheet("color: #94a3b8; font-size: 11px;")
        header_layout.addWidget(self.subtitle_label)

        # Mode Toggle button if DayOfWeekDistributionChart
        if isinstance(chart_widget, DayOfWeekDistributionChart):
            self.toggle_btn = QPushButton("Toggle Radar / Bar")
            self.toggle_btn.setStyleSheet(
                "padding: 2px 8px; font-size: 10px; min-height: 16px; border-radius: 4px;"
            )
            self.toggle_btn.clicked.connect(self._on_toggle_clicked)
            header_layout.addWidget(self.toggle_btn)

        layout.addLayout(header_layout)
        layout.addWidget(self.chart)

    def _on_toggle_clicked(self) -> None:
        if isinstance(self.chart, DayOfWeekDistributionChart):
            self.chart.toggle_view_mode()

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)

    def set_subtitle(self, subtitle: str) -> None:
        self.subtitle_label.setText(subtitle)
