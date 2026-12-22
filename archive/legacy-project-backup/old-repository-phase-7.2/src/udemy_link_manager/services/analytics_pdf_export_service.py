"""
udemy_link_manager/services/analytics_pdf_export_service.py — Versioned PDF Analytics Reporting Service
=======================================================================================================

Phase 5, Milestone 5.3: PDF Analytics Reporting Service.
Serializes an immutable AnalyticsDashboardSnapshot into a readable, professional,
multi-page PDF report conforming to Schema Version 1.0.0.

Architectural Guarantees:
- Uses native PySide6 QPdfWriter + QPainter (no external heavy PDF dependencies).
- Strictly reads from the supplied immutable AnalyticsDashboardSnapshot.
- Zero raw SQL queries, zero SQLite connections, zero production data mutations.
- GUI-thread execution model with deterministic offscreen QImage chart rendering.
- Immediate cleanup of all temporary chart widgets and memory buffers.
- Structured multi-page layout:
  * Page 1 — Executive Summary & Dashboard KPIs
  * Page 2 — Activity & Launch Velocity Trends
  * Page 3 — Session Performance & Lifecycle Distribution
  * Page 4 — Failure Analysis & URL Hotspots
  * Page 5 — Collections & Data Integrity Audit
  * Clean automatic pagination for large datasets.
- Race-safe atomic filesystem publication with sibling temporary files and rollback.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
import os
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union
import uuid

from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPen,
    QPdfWriter,
)
from PySide6.QtWidgets import QApplication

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
from udemy_link_manager.ui.analytics_charts import (
    ChartTheme,
    CollectionDistributionChart,
    DailyVelocityBarChart,
    DayOfWeekDistributionChart,
    SessionLifecycleDistributionChart,
)

SCHEMA_VERSION: str = "1.0.0"
EXPORTER_VERSION: str = "1.0.0"


def _format_iso_utc(dt: Optional[datetime]) -> str:
    """Format a timezone-aware UTC datetime to ISO-8601 string with explicit 'Z' UTC indicator."""
    if dt is None:
        return "N/A"
    utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.strftime("%Y-%m-%d %H:%M:%S UTC")


class PdfReportTheme:
    """Professional, print-friendly color palette for PDF report generation."""

    # Surfaces & Backgrounds
    PAGE_BG = QColor("#ffffff")
    HEADER_BG = QColor("#0f172a")       # Slate 900
    HEADER_TEXT = QColor("#ffffff")
    CARD_BG = QColor("#f8fafc")         # Slate 50
    CARD_BORDER = QColor("#e2e8f0")     # Slate 200
    TABLE_HEADER_BG = QColor("#1e293b") # Slate 800
    TABLE_HEADER_TEXT = QColor("#ffffff")
    TABLE_ROW_ALT = QColor("#f8fafc")
    TABLE_BORDER = QColor("#e2e8f0")

    # Typography
    TEXT_PRIMARY = QColor("#0f172a")    # Slate 900
    TEXT_SECONDARY = QColor("#475569")  # Slate 600
    TEXT_MUTED = QColor("#64748b")      # Slate 500

    # Accents & Semantics
    PRIMARY = QColor("#4f46e5")         # Indigo 600
    SUCCESS = QColor("#10b981")         # Emerald 500
    WARNING = QColor("#f59e0b")         # Amber 500
    DANGER = QColor("#ef4444")          # Red 500
    INFO = QColor("#3b82f6")            # Blue 500
    NOTICE_BG = QColor("#eff6ff")       # Blue 50
    NOTICE_BORDER = QColor("#bfdbfe")   # Blue 200
    NOTICE_TEXT = QColor("#1e40af")     # Blue 800

    CERT_BG = QColor("#ecfdf5")         # Emerald 50
    CERT_BORDER = QColor("#a7f3d0")     # Emerald 200
    CERT_TEXT = QColor("#065f46")       # Emerald 800


class AnalyticsPdfExporter:
    """
    Production-grade, versioned PDF reporting service for Link Manager Analytics.
    Renders AnalyticsDashboardSnapshot instances into polished, multi-page vector PDF reports.
    """

    SCHEMA_VERSION: str = SCHEMA_VERSION
    EXPORTER_VERSION: str = EXPORTER_VERSION
    DEFAULT_RESOLUTION: int = 150  # 150 DPI for crisp print and on-screen reading

    # -------------------------------------------------------------------------
    # Public Export API
    # -------------------------------------------------------------------------

    @classmethod
    def export_file(
        cls,
        snapshot: AnalyticsDashboardSnapshot,
        dest_path: Union[str, Path],
        overwrite: bool = False,
    ) -> Path:
        """
        Export an AnalyticsDashboardSnapshot to a standalone PDF report file atomically.

        Args:
            snapshot: Authoritative AnalyticsDashboardSnapshot to render.
            dest_path: Target filesystem path for the output PDF file.
            overwrite: If True, atomically replaces an existing file. If False, raises FileExistsError.

        Returns:
            Resolved absolute Path to the generated PDF file.

        Raises:
            FileExistsError: If destination file exists and overwrite is False.
            ValueError: If snapshot is None.
            IOError: If filesystem operations fail.
        """
        if snapshot is None:
            raise ValueError("AnalyticsDashboardSnapshot cannot be None.")

        # Safety: ensure QApplication and enforce GUI-thread execution
        app = cls._ensure_qapp()
        from PySide6.QtCore import QThread
        if hasattr(QThread, "currentThread") and app.thread() != QThread.currentThread():
            raise RuntimeError("PDF export must be executed on the main GUI thread.")

        target = Path(dest_path).resolve()
        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")

        if target.exists() and not overwrite:
            raise FileExistsError(f"Destination file already exists: {target}")

        target.parent.mkdir(parents=True, exist_ok=True)

        temp_name = f"{target.name}.tmp_{uuid.uuid4().hex[:8]}"
        temp_path = target.parent / temp_name

        try:
            cls._render_pdf(snapshot, temp_path)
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
    ) -> Path:
        """Alias for export_file to maintain consistent signature across analytics exporters."""
        return cls.export_file(snapshot, dest_path, overwrite=overwrite)

    @classmethod
    def export_to_bytes(cls, snapshot: AnalyticsDashboardSnapshot) -> bytes:
        """
        Serialize an AnalyticsDashboardSnapshot into in-memory PDF bytes.
        Uses a temporary sibling file in a managed location and returns byte content.
        """
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tmp_pdf = Path(td) / "report.pdf"
            cls.export_file(snapshot, tmp_pdf, overwrite=True)
            return tmp_pdf.read_bytes()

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
    # Internal PDF Generation & Multi-Page Layout Engine
    # -------------------------------------------------------------------------

    @classmethod
    def _ensure_qapp(cls) -> QApplication:
        """Ensure a QApplication instance exists on the current thread for font/canvas rendering."""
        from PySide6.QtCore import QCoreApplication

        core_app = QCoreApplication.instance()
        if core_app is not None and not isinstance(core_app, QApplication):
            raise RuntimeError(
                "AnalyticsPdfExporter cannot operate within a QCoreApplication context. "
                "A full PySide6.QtWidgets.QApplication is required for offscreen vector chart rendering."
            )

        app = QApplication.instance()
        if app is None:
            app = QApplication(["--platform", "offscreen"])
        return app

    @classmethod
    def _render_pdf(cls, snapshot: AnalyticsDashboardSnapshot, output_path: Path) -> None:
        """Render the complete multi-page PDF report to the specified file path."""
        cls._ensure_qapp()

        writer = QPdfWriter(str(output_path))
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setPageOrientation(QPageLayout.Orientation.Portrait)
        writer.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter)
        writer.setResolution(cls.DEFAULT_RESOLUTION)
        writer.setTitle("Udemy Link Manager — Analytics & Intelligence Report")
        writer.setCreator(f"AnalyticsPdfExporter v{cls.EXPORTER_VERSION}")

        # Construct paginated sections
        pages = cls._build_pages(snapshot)
        total_pages = len(pages)

        painter = QPainter(writer)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

            # Paint dimensions at 150 DPI with 15mm margins
            # Top-left of QPainter canvas on QPdfWriter is (0, 0)
            page_w = float(painter.viewport().width())
            page_h = float(painter.viewport().height())

            for i, page_fn in enumerate(pages, 1):
                if i > 1:
                    writer.newPage()

                # Running Header & Footer
                cls._draw_header(painter, i, total_pages, snapshot, page_w)
                cls._draw_footer(painter, i, total_pages, page_w, page_h)

                # Content Area: y from 50 to 1530
                content_rect = QRectF(0, 50, page_w, page_h - 95)
                page_fn(painter, content_rect, snapshot)
        finally:
            painter.end()

    @classmethod
    def _build_pages(
        cls, snapshot: AnalyticsDashboardSnapshot
    ) -> List[Callable[[QPainter, QRectF, AnalyticsDashboardSnapshot], None]]:
        """
        Assemble the ordered list of page render callables.
        Supports automatic multi-page expansion for large datasets.
        """
        pages: List[Callable[[QPainter, QRectF, AnalyticsDashboardSnapshot], None]] = []

        # 1. Page 1 — Executive Summary & KPIs
        pages.append(cls._render_page_executive_summary)

        # 2. Page 2 — Activity & Launch Velocity Trends
        pages.append(cls._render_page_activity_trends)

        # 3. Page 3 — Session Performance & Lifecycle Distribution
        sessions = snapshot.sessions
        max_first_page_sessions = 16
        sessions_per_cont_page = 26

        def render_p3_primary(p: QPainter, r: QRectF, s: AnalyticsDashboardSnapshot):
            cls._render_page_session_performance(p, r, s, slice_sessions=sessions[:max_first_page_sessions])

        pages.append(render_p3_primary)

        # Additional session detail pages if count exceeds first page capacity
        remaining_sessions = sessions[max_first_page_sessions:]
        chunk_idx = 0
        while remaining_sessions:
            chunk = remaining_sessions[:sessions_per_cont_page]
            remaining_sessions = remaining_sessions[sessions_per_cont_page:]
            chunk_idx += 1

            def make_session_cont_page(c_chunk: Sequence[SessionDetailItem], part: int):
                def render_cont(p: QPainter, r: QRectF, s: AnalyticsDashboardSnapshot):
                    cls._render_page_session_continuation(p, r, c_chunk, part)
                return render_cont

            pages.append(make_session_cont_page(chunk, chunk_idx))

        # 4. Page 4 — Failure Analysis & Hotspots
        hotspots = snapshot.failure_hotspots
        max_first_page_hotspots = 14
        hotspots_per_cont_page = 22

        def render_p4_primary(p: QPainter, r: QRectF, s: AnalyticsDashboardSnapshot):
            cls._render_page_failure_analysis(p, r, s, slice_hotspots=hotspots[:max_first_page_hotspots])

        pages.append(render_p4_primary)

        remaining_hotspots = hotspots[max_first_page_hotspots:]
        h_chunk_idx = 0
        while remaining_hotspots:
            h_chunk = remaining_hotspots[:hotspots_per_cont_page]
            remaining_hotspots = remaining_hotspots[hotspots_per_cont_page:]
            h_chunk_idx += 1

            def make_hotspot_cont_page(c_chunk: Sequence[FailureHotspotItem], part: int):
                def render_cont(p: QPainter, r: QRectF, s: AnalyticsDashboardSnapshot):
                    cls._render_page_failure_continuation(p, r, c_chunk, part)
                return render_cont

            pages.append(make_hotspot_cont_page(h_chunk, h_chunk_idx))

        # 5. Page 5 — Collections & Data Integrity Audit
        anomalies = snapshot.anomaly_audit.anomalies
        max_first_page_anomalies = 10
        anomalies_per_cont_page = 22

        def render_p5_primary(p: QPainter, r: QRectF, s: AnalyticsDashboardSnapshot):
            cls._render_page_collections_and_audit(p, r, s, slice_anomalies=anomalies[:max_first_page_anomalies])

        pages.append(render_p5_primary)

        remaining_anomalies = anomalies[max_first_page_anomalies:]
        a_chunk_idx = 0
        while remaining_anomalies:
            a_chunk = remaining_anomalies[:anomalies_per_cont_page]
            remaining_anomalies = remaining_anomalies[anomalies_per_cont_page:]
            a_chunk_idx += 1

            def make_anomaly_cont_page(c_chunk: Sequence[TimestampAnomalyRecord], part: int):
                def render_cont(p: QPainter, r: QRectF, s: AnalyticsDashboardSnapshot):
                    cls._render_page_anomaly_continuation(p, r, c_chunk, part)
                return render_cont

            pages.append(make_anomaly_cont_page(a_chunk, a_chunk_idx))

        return pages

    # -------------------------------------------------------------------------
    # Header & Footer Painting
    # -------------------------------------------------------------------------

    @classmethod
    def _draw_header(
        cls,
        painter: QPainter,
        page_num: int,
        total_pages: int,
        snapshot: AnalyticsDashboardSnapshot,
        width: float,
    ) -> None:
        """Draw running header at the top of every page."""
        painter.save()

        # Title
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_SECONDARY)
        painter.drawText(
            QRectF(0, 0, width * 0.6, 25),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "Udemy Link Manager — Analytics & Intelligence Report",
        )

        # Snapshot timestamp
        snap_str = _format_iso_utc(snapshot.context.snapshot_utc)
        painter.setFont(QFont("Segoe UI", 8))
        painter.setPen(PdfReportTheme.TEXT_MUTED)
        painter.drawText(
            QRectF(width * 0.5, 0, width * 0.5, 25),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"Snapshot: {snap_str}",
        )

        # Header rule line
        painter.setPen(QPen(PdfReportTheme.CARD_BORDER, 1.0))
        painter.drawLine(QPointF(0, 32), QPointF(width, 32))

        painter.restore()

    @classmethod
    def _draw_footer(
        cls,
        painter: QPainter,
        page_num: int,
        total_pages: int,
        width: float,
        height: float,
    ) -> None:
        """Draw running footer at the bottom of every page."""
        painter.save()

        y = height - 35.0

        # Footer rule line
        painter.setPen(QPen(PdfReportTheme.CARD_BORDER, 1.0))
        painter.drawLine(QPointF(0, y), QPointF(width, y))

        # Confidential notice
        painter.setFont(QFont("Segoe UI", 8))
        painter.setPen(PdfReportTheme.TEXT_MUTED)
        painter.drawText(
            QRectF(0, y + 4, width * 0.7, 24),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "CONFIDENTIAL & PROPRIETARY — READ-ONLY ANALYTICS EXPORT",
        )

        # Page number
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        painter.drawText(
            QRectF(width * 0.7, y + 4, width * 0.3, 24),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"Page {page_num} of {total_pages}",
        )

        painter.restore()

    # -------------------------------------------------------------------------
    # Reusable Component Drawing Helpers
    # -------------------------------------------------------------------------

    @classmethod
    def _draw_kpi_card(
        cls,
        painter: QPainter,
        rect: QRectF,
        title: str,
        value: str,
        subtitle: str,
        accent_color: QColor,
    ) -> None:
        """Render a styled KPI metric card matching desktop analytics cards."""
        painter.save()

        # Background card
        painter.setPen(QPen(PdfReportTheme.CARD_BORDER, 1.0))
        painter.setBrush(QBrush(PdfReportTheme.CARD_BG))
        painter.drawRoundedRect(rect, 6, 6)

        # Accent top bar
        accent_rect = QRectF(rect.left(), rect.top(), rect.width(), 3.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(accent_color))
        painter.drawRoundedRect(accent_rect, 2, 2)

        # Title
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_MUTED)
        painter.drawText(
            QRectF(rect.left() + 10, rect.top() + 10, rect.width() - 20, 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title.upper(),
        )

        # Big Value
        painter.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(
            QRectF(rect.left() + 10, rect.top() + 28, rect.width() - 20, 30),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            value,
        )

        # Subtitle
        painter.setFont(QFont("Segoe UI", 7.5))
        painter.setPen(PdfReportTheme.TEXT_SECONDARY)
        painter.drawText(
            QRectF(rect.left() + 10, rect.top() + 60, rect.width() - 20, 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            subtitle,
        )

        painter.restore()

    @classmethod
    def _draw_callout_box(
        cls,
        painter: QPainter,
        rect: QRectF,
        title: str,
        message: str,
        bg_color: QColor,
        border_color: QColor,
        text_color: QColor,
    ) -> None:
        """Render an alert or disclaimer callout box."""
        painter.save()

        painter.setPen(QPen(border_color, 1.0))
        painter.setBrush(QBrush(bg_color))
        painter.drawRoundedRect(rect, 5, 5)

        # Title
        painter.setFont(QFont("Segoe UI", 8.5, QFont.Weight.Bold))
        painter.setPen(text_color)
        painter.drawText(
            QRectF(rect.left() + 10, rect.top() + 6, rect.width() - 20, 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title,
        )

        # Message
        painter.setFont(QFont("Segoe UI", 7.5))
        painter.drawText(
            QRectF(rect.left() + 10, rect.top() + 24, rect.width() - 20, rect.height() - 28),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            message,
        )

        painter.restore()

    @classmethod
    def _draw_table(
        cls,
        painter: QPainter,
        rect: QRectF,
        col_headers: Sequence[str],
        col_widths: Sequence[float],
        rows: Sequence[Sequence[Any]],
        alignments: Optional[Sequence[Qt.AlignmentFlag]] = None,
        row_height: float = 24.0,
        header_height: float = 26.0,
    ) -> float:
        """
        Render a structured data table with headers and alternating row shading.
        Returns the bottom Y coordinate of the rendered table.
        """
        painter.save()

        x_start = rect.left()
        curr_y = rect.top()

        # 1. Header Row
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(PdfReportTheme.TABLE_HEADER_BG))
        painter.drawRect(QRectF(x_start, curr_y, sum(col_widths), header_height))

        col_x = x_start
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TABLE_HEADER_TEXT)
        for i, h in enumerate(col_headers):
            w = col_widths[i]
            align = alignments[i] if alignments and i < len(alignments) else Qt.AlignmentFlag.AlignLeft
            cell_rect = QRectF(col_x + 6, curr_y, w - 12, header_height)
            painter.drawText(cell_rect, align | Qt.AlignmentFlag.AlignVCenter, str(h))
            col_x += w

        curr_y += header_height

        # 2. Data Rows
        painter.setFont(QFont("Segoe UI", 7.5))
        for r_idx, row in enumerate(rows):
            is_alt = (r_idx % 2 == 1)
            row_bg = PdfReportTheme.TABLE_ROW_ALT if is_alt else PdfReportTheme.PAGE_BG

            painter.setPen(QPen(PdfReportTheme.TABLE_BORDER, 0.5))
            painter.setBrush(QBrush(row_bg))
            painter.drawRect(QRectF(x_start, curr_y, sum(col_widths), row_height))

            col_x = x_start
            painter.setPen(PdfReportTheme.TEXT_PRIMARY)
            for c_idx, val in enumerate(row):
                w = col_widths[c_idx]
                align = alignments[c_idx] if alignments and c_idx < len(alignments) else Qt.AlignmentFlag.AlignLeft
                cell_rect = QRectF(col_x + 6, curr_y, w - 12, row_height)
                val_str = "" if val is None else str(val)
                painter.drawText(
                    cell_rect,
                    align | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine,
                    val_str,
                )
                col_x += w

            curr_y += row_height

        painter.restore()
        return curr_y

    @classmethod
    def _render_chart_widget_to_image(
        cls,
        chart_creator: Callable[[], Any],
        width: int = 1000,
        height: int = 400,
        bg_color: QColor = ChartTheme.BG_CANVAS,
    ) -> QImage:
        """
        Safely instantiate, resize, render, and cleanly destroy a temporary chart widget.
        Ensures strict thread-affinity cleanup and prevents GUI object leaks.
        """
        img = QImage(width, height, QImage.Format.Format_ARGB32)
        img.fill(bg_color)

        chart = chart_creator()
        try:
            chart.resize(width, height)
            chart.render(img)
            chart.cleanup()
        finally:
            chart.deleteLater()

        return img

    # -------------------------------------------------------------------------
    # Page 1: Executive Summary & KPIs
    # -------------------------------------------------------------------------

    @staticmethod
    def _format_active_date_range(ctx: AnalyticsContext) -> str:
        """Format active date range boundaries consistently across full and partial bounds."""
        if ctx.date_range_start_utc is None and ctx.date_range_end_utc is None:
            return "All Available History"
        start_str = _format_iso_utc(ctx.date_range_start_utc)
        end_str = _format_iso_utc(ctx.date_range_end_utc)
        return f"{start_str} to {end_str}"

    @classmethod
    def _render_page_executive_summary(
        cls, painter: QPainter, rect: QRectF, snapshot: AnalyticsDashboardSnapshot
    ) -> None:
        ctx = snapshot.context
        kpi = snapshot.kpi
        w = rect.width()
        curr_y = rect.top()

        # Banner Title
        painter.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(
            QRectF(rect.left(), curr_y, w, 32),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "Analytics & Insights — Executive Summary",
        )
        curr_y += 36

        # Subtitle
        painter.setFont(QFont("Segoe UI", 9.5))
        painter.setPen(PdfReportTheme.TEXT_SECONDARY)
        painter.drawText(
            QRectF(rect.left(), curr_y, w, 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "Authoritative operational metrics and high-level health telemetry.",
        )
        curr_y += 28

        # Metadata Panel
        meta_rect = QRectF(rect.left(), curr_y, w, 54)
        painter.setPen(QPen(PdfReportTheme.CARD_BORDER, 1.0))
        painter.setBrush(QBrush(PdfReportTheme.CARD_BG))
        painter.drawRoundedRect(meta_rect, 6, 6)

        date_filter_str = cls._format_active_date_range(ctx)
        session_filter_str = ctx.session_type_filter if ctx.session_type_filter else "All Session Types"

        painter.setFont(QFont("Segoe UI", 8))
        painter.setPen(PdfReportTheme.TEXT_MUTED)
        painter.drawText(QRectF(meta_rect.left() + 14, meta_rect.top() + 8, 120, 16), "REPORTING TIMEZONE")
        painter.drawText(QRectF(meta_rect.left() + 14, meta_rect.top() + 28, 120, 18), "ACTIVE DATE RANGE")
        painter.drawText(QRectF(meta_rect.left() + w * 0.54, meta_rect.top() + 8, 130, 16), "SESSION TYPE FILTER")
        painter.drawText(QRectF(meta_rect.left() + w * 0.54, meta_rect.top() + 28, 130, 18), "REPORT GENERATION")

        painter.setFont(QFont("Segoe UI", 7.5, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        left_val_w = max(120.0, (w * 0.54) - 144.0)
        right_val_x = meta_rect.left() + w * 0.54 + 136.0
        right_val_w = max(100.0, rect.right() - right_val_x - 10.0)
        painter.drawText(
            QRectF(meta_rect.left() + 134, meta_rect.top() + 8, left_val_w, 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            str(ctx.reporting_tz),
        )
        painter.drawText(
            QRectF(meta_rect.left() + 134, meta_rect.top() + 28, left_val_w, 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            date_filter_str,
        )
        painter.drawText(
            QRectF(right_val_x, meta_rect.top() + 8, right_val_w, 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            session_filter_str,
        )
        painter.drawText(
            QRectF(right_val_x, meta_rect.top() + 28, right_val_w, 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"Gen #{snapshot.generation} ({snapshot.elapsed_ms:.1f}ms)",
        )
        curr_y += 68

        # Read-Only Notice Callout Box
        notice_rect = QRectF(rect.left(), curr_y, w, 56)
        cls._draw_callout_box(
            painter,
            notice_rect,
            "READ-ONLY AUDIT CONTRACT & BROWSER DISPATCH NOTICE",
            "This document is a read-only analytical summary generated from the Link Manager SQLite database. "
            "Browser dispatch records reflect local operating system process launch intents and do not establish "
            "whether external web pages loaded successfully or completed enrollment.",
            PdfReportTheme.NOTICE_BG,
            PdfReportTheme.NOTICE_BORDER,
            PdfReportTheme.NOTICE_TEXT,
        )
        curr_y += 70

        # Five Authoritative KPI Summary Cards
        card_w = (w - 40) / 5.0
        card_h = 82.0
        cards_data = [
            ("Total Courses", f"{kpi.total_courses:,}", f"Opened: {kpi.opened_courses:,} | Rem: {kpi.unopened_courses:,}", PdfReportTheme.PRIMARY),
            ("Launch Requests", f"{kpi.launch_requests:,}", f"Legacy: {kpi.legacy_count:,} | Skip: {kpi.skipped_count:,}", PdfReportTheme.INFO),
            ("Failed Launches", f"{kpi.failed_launches:,}", f"Anomalies: {kpi.anomaly_count:,}", PdfReportTheme.DANGER if kpi.failed_launches > 0 else PdfReportTheme.SUCCESS),
            ("Dispatch Rate", f"{kpi.dispatch_rate:.1f}%", "Dispatched vs Failed", PdfReportTheme.SUCCESS if kpi.dispatch_rate >= 95.0 else PdfReportTheme.WARNING),
            ("Starred Courses", f"{kpi.starred_courses:,}", "Bookmarked Courses", PdfReportTheme.WARNING),
        ]

        for i, (title, val, sub, color) in enumerate(cards_data):
            c_rect = QRectF(rect.left() + i * (card_w + 10), curr_y, card_w, card_h)
            cls._draw_kpi_card(painter, c_rect, title, val, sub, color)
        curr_y += card_h + 24

        # Executive Summary Narrative
        painter.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 22), "Operational Performance Overview")
        curr_y += 26

        dispatch_status = "nominal" if kpi.dispatch_rate >= 98.0 else ("acceptable" if kpi.dispatch_rate >= 90.0 else "degraded")
        narrative_text = (
            f"During the analyzed reporting window, the Udemy Link Manager library catalog tracked a total of "
            f"{kpi.total_courses:,} courses across local storage. System launch dispatches totaled {kpi.launch_requests:,} "
            f"requests against {kpi.failed_launches:,} recorded launch failures, establishing an overall dispatch rate of "
            f"{kpi.dispatch_rate:.1f}% ({dispatch_status}). A total of {kpi.opened_courses:,} courses have been opened, "
            f"with {kpi.unopened_courses:,} remaining unopened in the catalog, and {kpi.starred_courses:,} active bookmark favorites. "
            f"The underlying persistence integrity audit reported {snapshot.anomaly_audit.anomalies_count:,} timestamp anomalies "
            f"across {snapshot.anomaly_audit.total_rows_scanned:,} scanned relational records."
        )
        painter.setFont(QFont("Segoe UI", 8.5))
        painter.setPen(PdfReportTheme.TEXT_SECONDARY)
        text_rect = QRectF(rect.left(), curr_y, w, 70)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, narrative_text)
        curr_y += 76

        # Detailed KPI Metrics Table
        painter.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 22), "Authoritative KPI Metric Registry")
        curr_y += 26

        kpi_headers = ["Metric Identifier", "Telemetry Domain", "Observed Value", "Target / Standard", "Health Status"]
        kpi_widths = [w * 0.28, w * 0.22, w * 0.18, w * 0.18, w * 0.14]
        kpi_alignments = [Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignCenter]

        kpi_rows = [
            ["Total Courses Tracked", "Catalog Inventory", f"{kpi.total_courses:,}", "Complete", "NORMAL"],
            ["Opened Courses", "Dispatch History", f"{kpi.opened_courses:,}", "-", "TRACKED"],
            ["Unopened Courses", "Pending Queue", f"{kpi.unopened_courses:,}", "-", "PENDING"],
            ["Starred Favorite Courses", "User Curation", f"{kpi.starred_courses:,}", "-", "BOOKMARKED"],
            ["Launch Requests Issued", "Execution Volume", f"{kpi.launch_requests:,}", "-", "ACTIVE"],
            ["Failed Launch Dispatches", "Process Reliability", f"{kpi.failed_launches:,}", "0", "ALERT" if kpi.failed_launches > 0 else "NOMINAL"],
            ["Dispatch Success Rate", "Dispatch Efficiency", f"{kpi.dispatch_rate:.2f}%", ">= 95.0%", "OPTIMAL" if kpi.dispatch_rate >= 95.0 else "ATTENTION"],
            ["Legacy Launch Count", "Compatibility Layer", f"{kpi.legacy_count:,}", "-", "INFO"],
            ["Skipped Launch Count", "Queue Control", f"{kpi.skipped_count:,}", "-", "BYPASS"],
            ["Integrity Anomaly Count", "Database Health", f"{kpi.anomaly_count:,}", "0", "CLEAN" if kpi.anomaly_count == 0 else "ANOMALOUS"],
        ]

        cls._draw_table(
            painter,
            QRectF(rect.left(), curr_y, w, 320),
            kpi_headers,
            kpi_widths,
            kpi_rows,
            alignments=kpi_alignments,
            row_height=22.0,
            header_height=24.0,
        )

    # -------------------------------------------------------------------------
    # Page 2: Activity & Launch Velocity Trends
    # -------------------------------------------------------------------------

    @classmethod
    def _render_page_activity_trends(
        cls, painter: QPainter, rect: QRectF, snapshot: AnalyticsDashboardSnapshot
    ) -> None:
        w = rect.width()
        curr_y = rect.top()

        # Section Heading
        painter.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 28), "Activity & Launch Velocity Trends")
        curr_y += 32

        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(PdfReportTheme.TEXT_SECONDARY)
        painter.drawText(
            QRectF(rect.left(), curr_y, w, 18),
            "Temporal dispatch patterns, daily volume throughput, and 7-day cyclical distribution.",
        )
        curr_y += 24

        # 1. Daily Velocity Bar Chart
        painter.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 20), "Daily Launch Velocity (Dispatched vs. Failed Launches)")
        curr_y += 22

        def create_daily_chart():
            c = DailyVelocityBarChart()
            c.set_data(snapshot.daily_velocity, timezone_name=str(snapshot.context.reporting_tz))
            return c

        chart_img_w = 1000
        chart_img_h = 360
        daily_img = cls._render_chart_widget_to_image(create_daily_chart, width=chart_img_w, height=chart_img_h)

        chart_dest_rect1 = QRectF(rect.left(), curr_y, w, 310)
        painter.drawImage(chart_dest_rect1, daily_img)
        curr_y += 324

        # 2. Day-of-Week Distribution Chart
        painter.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 20), "Day-of-Week Cyclical Volume Distribution")
        curr_y += 22

        def create_dow_chart():
            c = DayOfWeekDistributionChart()
            c.set_data(snapshot.day_of_week)
            return c

        dow_img = cls._render_chart_widget_to_image(create_dow_chart, width=chart_img_w, height=chart_img_h)
        chart_dest_rect2 = QRectF(rect.left(), curr_y, w, 310)
        painter.drawImage(chart_dest_rect2, dow_img)
        curr_y += 324

        # 3. 7-Day Day-of-Week Distribution Table
        painter.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 20), "Day-of-Week Metric Registry")
        curr_y += 22

        dow_headers = ["Day Index", "Weekday Name", "Launch Requests", "Failed Launches", "Failure Rate", "Share of Launches"]
        dow_widths = [w * 0.12, w * 0.22, w * 0.18, w * 0.18, w * 0.15, w * 0.15]
        dow_alignments = [Qt.AlignmentFlag.AlignCenter, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignRight]

        dow_rows = []
        if snapshot.day_of_week:
            for it in snapshot.day_of_week:
                tot = it.launch_requests + it.failed_launches
                f_rate = (it.failed_launches / tot * 100.0) if tot > 0 else 0.0
                dow_rows.append([
                    f"Day {it.day_index}",
                    it.day_name,
                    f"{it.launch_requests:,}",
                    f"{it.failed_launches:,}",
                    f"{f_rate:.1f}%",
                    f"{it.percentage:.1f}%",
                ])
        else:
            dow_rows.append(["-", "No weekday data available", "0", "0", "0.0%", "0.0%"])

        cls._draw_table(
            painter,
            QRectF(rect.left(), curr_y, w, 200),
            dow_headers,
            dow_widths,
            dow_rows,
            alignments=dow_alignments,
            row_height=20.0,
            header_height=22.0,
        )

    # -------------------------------------------------------------------------
    # Page 3: Session Performance & Lifecycle Distribution
    # -------------------------------------------------------------------------

    @classmethod
    def _render_page_session_performance(
        cls,
        painter: QPainter,
        rect: QRectF,
        snapshot: AnalyticsDashboardSnapshot,
        slice_sessions: Sequence[SessionDetailItem],
    ) -> None:
        w = rect.width()
        curr_y = rect.top()
        m = snapshot.session_metrics

        painter.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 28), "Session Performance & Lifecycle Distribution")
        curr_y += 32

        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(PdfReportTheme.TEXT_SECONDARY)
        painter.drawText(
            QRectF(rect.left(), curr_y, w, 18),
            "Operational session durations, batch execution statistics, and lifecycle completion rates.",
        )
        curr_y += 24

        # Top Session Summary Metric Cards (4 cards)
        c_w = (w - 30) / 4.0
        c_h = 74.0
        avg_dur_str = f"{m.avg_duration_seconds:.1f}s" if m.avg_duration_seconds is not None else "N/A"

        cls._draw_kpi_card(painter, QRectF(rect.left() + 0 * (c_w + 10), curr_y, c_w, c_h), "Total Sessions", f"{m.total_sessions:,}", "Lifecycle Records", PdfReportTheme.PRIMARY)
        cls._draw_kpi_card(painter, QRectF(rect.left() + 1 * (c_w + 10), curr_y, c_w, c_h), "Completed", f"{m.completed_sessions:,}", f"Stopped: {m.stopped_sessions:,}", PdfReportTheme.SUCCESS)
        cls._draw_kpi_card(painter, QRectF(rect.left() + 2 * (c_w + 10), curr_y, c_w, c_h), "Interrupted", f"{m.interrupted_sessions:,}", f"Active: {m.in_progress_sessions:,} | Other: {m.other_sessions:,}", PdfReportTheme.DANGER if m.interrupted_sessions > 0 else PdfReportTheme.INFO)
        cls._draw_kpi_card(painter, QRectF(rect.left() + 3 * (c_w + 10), curr_y, c_w, c_h), "Avg Duration", avg_dur_str, f"Batch Size: {m.avg_configured_batch_size:.0f}", PdfReportTheme.INFO)
        curr_y += c_h + 20

        # Session Lifecycle Donut Chart
        painter.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 20), "Session Lifecycle Distribution (Canonical 5-Category Model)")
        curr_y += 22

        def create_lifecycle_chart():
            c = SessionLifecycleDistributionChart()
            c.set_data(metrics=m, sessions=snapshot.sessions)
            return c

        life_img = cls._render_chart_widget_to_image(create_lifecycle_chart, width=1000, height=360)
        chart_dest_rect = QRectF(rect.left(), curr_y, w, 280)
        painter.drawImage(chart_dest_rect, life_img)
        curr_y += 294

        # Recent Sessions Table
        painter.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 20), "Session Execution Registry")
        curr_y += 22

        sess_headers = ["ID", "Type", "Status", "Started At", "Completed At", "Duration", "Req", "Launched", "Failed"]
        sess_widths = [w * 0.08, w * 0.11, w * 0.13, w * 0.19, w * 0.19, w * 0.10, w * 0.06, w * 0.07, w * 0.07]
        sess_alignments = [
            Qt.AlignmentFlag.AlignCenter,
            Qt.AlignmentFlag.AlignLeft,
            Qt.AlignmentFlag.AlignLeft,
            Qt.AlignmentFlag.AlignLeft,
            Qt.AlignmentFlag.AlignLeft,
            Qt.AlignmentFlag.AlignRight,
            Qt.AlignmentFlag.AlignRight,
            Qt.AlignmentFlag.AlignRight,
            Qt.AlignmentFlag.AlignRight,
        ]

        sess_rows = []
        if slice_sessions:
            for s in slice_sessions:
                dur_str = f"{s.duration_seconds:.1f}s" if s.duration_seconds is not None else "-"
                comp_str = s.completed_at_str if s.completed_at_str else "Incomplete"
                sess_rows.append([
                    f"#{s.session_id}",
                    s.session_type,
                    s.status.upper(),
                    s.started_at_str,
                    comp_str,
                    dur_str,
                    f"{s.total_requested:,}",
                    f"{s.total_launched:,}",
                    f"{s.total_failed:,}",
                ])
        else:
            sess_rows.append(["-", "No sessions", "EMPTY", "-", "-", "-", "0", "0", "0"])

        cls._draw_table(
            painter,
            QRectF(rect.left(), curr_y, w, 400),
            sess_headers,
            sess_widths,
            sess_rows,
            alignments=sess_alignments,
            row_height=20.0,
            header_height=22.0,
        )

    @classmethod
    def _render_page_session_continuation(
        cls,
        painter: QPainter,
        rect: QRectF,
        sessions_chunk: Sequence[SessionDetailItem],
        part_idx: int,
    ) -> None:
        w = rect.width()
        curr_y = rect.top()

        painter.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 26), f"Session Execution Registry (Continued — Part {part_idx})")
        curr_y += 32

        sess_headers = ["ID", "Type", "Status", "Started At", "Completed At", "Duration", "Req", "Launched", "Failed"]
        sess_widths = [w * 0.08, w * 0.11, w * 0.13, w * 0.19, w * 0.19, w * 0.10, w * 0.06, w * 0.07, w * 0.07]
        sess_alignments = [
            Qt.AlignmentFlag.AlignCenter,
            Qt.AlignmentFlag.AlignLeft,
            Qt.AlignmentFlag.AlignLeft,
            Qt.AlignmentFlag.AlignLeft,
            Qt.AlignmentFlag.AlignLeft,
            Qt.AlignmentFlag.AlignRight,
            Qt.AlignmentFlag.AlignRight,
            Qt.AlignmentFlag.AlignRight,
            Qt.AlignmentFlag.AlignRight,
        ]

        sess_rows = []
        for s in sessions_chunk:
            dur_str = f"{s.duration_seconds:.1f}s" if s.duration_seconds is not None else "-"
            comp_str = s.completed_at_str if s.completed_at_str else "Incomplete"
            sess_rows.append([
                f"#{s.session_id}",
                s.session_type,
                s.status.upper(),
                s.started_at_str,
                comp_str,
                dur_str,
                f"{s.total_requested:,}",
                f"{s.total_launched:,}",
                f"{s.total_failed:,}",
            ])

        cls._draw_table(
            painter,
            QRectF(rect.left(), curr_y, w, 1400),
            sess_headers,
            sess_widths,
            sess_rows,
            alignments=sess_alignments,
            row_height=22.0,
            header_height=24.0,
        )

    # -------------------------------------------------------------------------
    # Page 4: Failure Analysis & URL Hotspots
    # -------------------------------------------------------------------------

    @classmethod
    def _render_page_failure_analysis(
        cls,
        painter: QPainter,
        rect: QRectF,
        snapshot: AnalyticsDashboardSnapshot,
        slice_hotspots: Sequence[FailureHotspotItem],
    ) -> None:
        w = rect.width()
        curr_y = rect.top()
        kpi = snapshot.kpi

        painter.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 28), "Failure Analysis & URL Hotspots")
        curr_y += 32

        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(PdfReportTheme.TEXT_SECONDARY)
        painter.drawText(
            QRectF(rect.left(), curr_y, w, 18),
            "Identification of recurring launch exceptions, network timeouts, and problematic course URLs.",
        )
        curr_y += 24

        # Browser Dispatch Disclaimer Box
        disclaimer_rect = QRectF(rect.left(), curr_y, w, 56)
        cls._draw_callout_box(
            painter,
            disclaimer_rect,
            "CRITICAL ARCHITECTURAL DISTINCTION: DISPATCH VS. PAGE LOAD",
            "Browser dispatch metrics record operating system process execution. External network timeouts, "
            "Cloudflare/CAPTCHA bot-protection challenges, or browser engine crashes occurring after process launch "
            "are reflected in failure hotspot tracking only when explicitly captured and logged.",
            PdfReportTheme.NOTICE_BG,
            PdfReportTheme.NOTICE_BORDER,
            PdfReportTheme.NOTICE_TEXT,
        )
        curr_y += 68

        # Summary Metric Cards (3 cards)
        c_w = (w - 20) / 3.0
        c_h = 72.0
        cls._draw_kpi_card(painter, QRectF(rect.left() + 0 * (c_w + 10), curr_y, c_w, c_h), "Total Failures", f"{kpi.failed_launches:,}", "Launch Exceptions", PdfReportTheme.DANGER if kpi.failed_launches > 0 else PdfReportTheme.SUCCESS)
        cls._draw_kpi_card(painter, QRectF(rect.left() + 1 * (c_w + 10), curr_y, c_w, c_h), "Hotspot URLs", f"{len(snapshot.failure_hotspots):,}", "Unique Problem URLs", PdfReportTheme.WARNING if snapshot.failure_hotspots else PdfReportTheme.SUCCESS)
        cls._draw_kpi_card(painter, QRectF(rect.left() + 2 * (c_w + 10), curr_y, c_w, c_h), "Failure Ratio", f"{(kpi.failed_launches / max(1, kpi.launch_requests) * 100.0):.2f}%", "Failures per Request", PdfReportTheme.INFO)
        curr_y += c_h + 24

        # Failure Hotspots Table
        painter.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 20), "Failure Hotspots Registry (Top Problematic Courses)")
        curr_y += 22

        fh_headers = ["Rank", "Course Canonical URL", "Failures", "Latest Failure Time", "Diagnostic Message"]
        fh_widths = [w * 0.08, w * 0.36, w * 0.10, w * 0.18, w * 0.28]
        fh_alignments = [Qt.AlignmentFlag.AlignCenter, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft]

        fh_rows = []
        if slice_hotspots:
            for idx, h in enumerate(slice_hotspots, 1):
                err_msg = h.latest_error_message if h.latest_error_message else "Unspecified error / Timeout"
                # Truncate long URLs gracefully
                url_str = h.canonical_url
                if len(url_str) > 48:
                    url_str = url_str[:45] + "..."
                if len(err_msg) > 42:
                    err_msg = err_msg[:39] + "..."

                fh_rows.append([
                    f"#{idx}",
                    url_str,
                    f"{h.failure_count:,}",
                    h.latest_failure_at if h.latest_failure_at else "-",
                    err_msg,
                ])
        else:
            fh_rows.append(["-", "Zero failure hotspots recorded. All launch requests completed successfully.", "0", "-", "NOMINAL"])

        cls._draw_table(
            painter,
            QRectF(rect.left(), curr_y, w, 800),
            fh_headers,
            fh_widths,
            fh_rows,
            alignments=fh_alignments,
            row_height=24.0,
            header_height=24.0,
        )

    @classmethod
    def _render_page_failure_continuation(
        cls,
        painter: QPainter,
        rect: QRectF,
        hotspots_chunk: Sequence[FailureHotspotItem],
        part_idx: int,
    ) -> None:
        w = rect.width()
        curr_y = rect.top()

        painter.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 26), f"Failure Hotspots Registry (Continued — Part {part_idx})")
        curr_y += 32

        fh_headers = ["ID", "Course Canonical URL", "Failures", "Latest Failure Time", "Diagnostic Message"]
        fh_widths = [w * 0.08, w * 0.36, w * 0.10, w * 0.18, w * 0.28]
        fh_alignments = [Qt.AlignmentFlag.AlignCenter, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft]

        fh_rows = []
        for h in hotspots_chunk:
            err_msg = h.latest_error_message if h.latest_error_message else "Unspecified error"
            url_str = h.canonical_url
            if len(url_str) > 48:
                url_str = url_str[:45] + "..."
            if len(err_msg) > 42:
                err_msg = err_msg[:39] + "..."

            fh_rows.append([
                f"#{h.latest_id}",
                url_str,
                f"{h.failure_count:,}",
                h.latest_failure_at if h.latest_failure_at else "-",
                err_msg,
            ])

        cls._draw_table(
            painter,
            QRectF(rect.left(), curr_y, w, 1400),
            fh_headers,
            fh_widths,
            fh_rows,
            alignments=fh_alignments,
            row_height=24.0,
            header_height=24.0,
        )

    # -------------------------------------------------------------------------
    # Page 5: Collections & Data Integrity Audit
    # -------------------------------------------------------------------------

    @classmethod
    def _render_page_collections_and_audit(
        cls,
        painter: QPainter,
        rect: QRectF,
        snapshot: AnalyticsDashboardSnapshot,
        slice_anomalies: Sequence[TimestampAnomalyRecord],
    ) -> None:
        w = rect.width()
        curr_y = rect.top()
        audit = snapshot.anomaly_audit

        painter.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 28), "Collections & Data Integrity Audit")
        curr_y += 32

        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(PdfReportTheme.TEXT_SECONDARY)
        painter.drawText(
            QRectF(rect.left(), curr_y, w, 18),
            "Course collection distribution breakdown and automated relational timestamp integrity verification.",
        )
        curr_y += 24

        # 1. Collection Distribution Chart
        painter.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 20), "Course Catalog Collection Distribution")
        curr_y += 22

        def create_col_chart():
            c = CollectionDistributionChart()
            c.set_data(snapshot.collection_distribution)
            return c

        col_img = cls._render_chart_widget_to_image(create_col_chart, width=1000, height=340)
        chart_dest_rect = QRectF(rect.left(), curr_y, w, 260)
        painter.drawImage(chart_dest_rect, col_img)
        curr_y += 272

        # 2. Collections Table
        total_col_courses = sum(it.course_count for it in snapshot.collection_distribution) or 1
        col_headers = ["ID", "Collection Name", "Course Count", "Percentage Share"]
        col_widths = [w * 0.12, w * 0.48, w * 0.20, w * 0.20]
        col_alignments = [Qt.AlignmentFlag.AlignCenter, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignRight]

        col_rows = []
        if snapshot.collection_distribution:
            for it in snapshot.collection_distribution:
                pct = (it.course_count / total_col_courses) * 100.0
                col_rows.append([
                    f"#{it.collection_id}",
                    it.collection_name,
                    f"{it.course_count:,}",
                    f"{pct:.1f}%",
                ])
        else:
            col_rows.append(["-", "No custom collections configured", "0", "0.0%"])

        curr_y = cls._draw_table(
            painter,
            QRectF(rect.left(), curr_y, w, 160),
            col_headers,
            col_widths,
            col_rows,
            alignments=col_alignments,
            row_height=20.0,
            header_height=22.0,
        )
        curr_y += 24

        # 3. Database Integrity Audit Summary Block
        painter.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 22), "Relational Database Integrity Audit Summary")
        curr_y += 24

        c_w = (w - 30) / 4.0
        c_h = 70.0
        cls._draw_kpi_card(painter, QRectF(rect.left() + 0 * (c_w + 10), curr_y, c_w, c_h), "Rows Scanned", f"{audit.total_rows_scanned:,}", "Timestamp Records", PdfReportTheme.PRIMARY)
        cls._draw_kpi_card(painter, QRectF(rect.left() + 1 * (c_w + 10), curr_y, c_w, c_h), "Clean Timestamps", f"{audit.clean_timestamps_count:,}", "ISO-8601 Valid", PdfReportTheme.SUCCESS)
        cls._draw_kpi_card(painter, QRectF(rect.left() + 2 * (c_w + 10), curr_y, c_w, c_h), "Info Deviations", f"{audit.informational_deviations_count:,}", "Benign Variances", PdfReportTheme.INFO)
        cls._draw_kpi_card(painter, QRectF(rect.left() + 3 * (c_w + 10), curr_y, c_w, c_h), "Anomalies Flagged", f"{audit.anomalies_count:,}", "Schema Violations", PdfReportTheme.DANGER if audit.anomalies_count > 0 else PdfReportTheme.SUCCESS)
        curr_y += c_h + 20

        # 4. Timestamp Anomalies Table or Clean Audit Certificate
        if audit.anomalies_count == 0:
            if audit.total_rows_scanned == 0:
                cert_rect = QRectF(rect.left(), curr_y, w, 56)
                cls._draw_callout_box(
                    painter,
                    cert_rect,
                    "RELATIONAL DATABASE INTEGRITY AUDIT: NO RECORDS SCANNED",
                    "No relational timestamp records were available to scan in the active reporting scope. "
                    "Database integrity verification could not be evaluated because no timestamp rows were present.",
                    PdfReportTheme.NOTICE_BG,
                    PdfReportTheme.NOTICE_BORDER,
                    PdfReportTheme.NOTICE_TEXT,
                )
            else:
                cert_rect = QRectF(rect.left(), curr_y, w, 56)
                cls._draw_callout_box(
                    painter,
                    cert_rect,
                    "✓ RELATIONAL DATABASE INTEGRITY CERTIFICATE: ZERO ANOMALIES",
                    f"All {audit.total_rows_scanned:,} relational timestamp fields strictly conform to validated "
                    "ISO-8601 UTC chronological standards. Zero malformed date strings, negative epochs, "
                    "or unexpected datatypes were discovered during database scanning.",
                    PdfReportTheme.CERT_BG,
                    PdfReportTheme.CERT_BORDER,
                    PdfReportTheme.CERT_TEXT,
                )
        else:
            painter.setFont(QFont("Segoe UI", 10.5, QFont.Weight.Bold))
            painter.setPen(PdfReportTheme.TEXT_PRIMARY)
            painter.drawText(QRectF(rect.left(), curr_y, w, 20), "Flagged Timestamp Anomalies Registry")
            curr_y += 22

            anom_headers = ["Table", "Column", "Row ID", "Raw Value", "Anomaly Code", "Diagnostic Message"]
            anom_widths = [w * 0.18, w * 0.14, w * 0.08, w * 0.18, w * 0.18, w * 0.24]
            anom_alignments = [Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignCenter, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft]

            anom_rows = []
            for an in slice_anomalies:
                anom_rows.append([
                    an.table_name,
                    an.column_name,
                    str(an.row_id),
                    str(an.raw_value),
                    an.anomaly_code,
                    an.diagnostic_message,
                ])

            cls._draw_table(
                painter,
                QRectF(rect.left(), curr_y, w, 300),
                anom_headers,
                anom_widths,
                anom_rows,
                alignments=anom_alignments,
                row_height=22.0,
                header_height=22.0,
            )

    @classmethod
    def _render_page_anomaly_continuation(
        cls,
        painter: QPainter,
        rect: QRectF,
        anomalies_chunk: Sequence[TimestampAnomalyRecord],
        part_idx: int,
    ) -> None:
        w = rect.width()
        curr_y = rect.top()

        painter.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        painter.setPen(PdfReportTheme.TEXT_PRIMARY)
        painter.drawText(QRectF(rect.left(), curr_y, w, 26), f"Flagged Timestamp Anomalies Registry (Continued — Part {part_idx})")
        curr_y += 32

        anom_headers = ["Table", "Column", "Row ID", "Raw Value", "Anomaly Code", "Diagnostic Message"]
        anom_widths = [w * 0.18, w * 0.14, w * 0.08, w * 0.18, w * 0.18, w * 0.24]
        anom_alignments = [Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignCenter, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignLeft]

        anom_rows = []
        for an in anomalies_chunk:
            anom_rows.append([
                an.table_name,
                an.column_name,
                str(an.row_id),
                str(an.raw_value),
                an.anomaly_code,
                an.diagnostic_message,
            ])

        cls._draw_table(
            painter,
            QRectF(rect.left(), curr_y, w, 1400),
            anom_headers,
            anom_widths,
            anom_rows,
            alignments=anom_alignments,
            row_height=22.0,
            header_height=24.0,
        )
