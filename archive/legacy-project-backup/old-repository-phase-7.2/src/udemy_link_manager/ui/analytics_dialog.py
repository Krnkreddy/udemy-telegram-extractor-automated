"""
udemy_link_manager/ui/analytics_dialog.py — Analytics & Insights Dashboard Dialog
==================================================================================

Phase 5, Milestone 4.2: Analytics Dashboard Tabs, Charts, and Table Model Integration.

Responsibilities:
- Main dialog shell (`AnalyticsDashboardDialog`) sized to 1180x760 (minimum 960x600).
- Header filter bar with Date Range selector, Timezone selector, Refresh button,
  mini progress bar, and status label.
- High-level KPI summary cards displaying library and dispatch metrics from KpiSummary.
- Tab 1: Activity & Trends (DailyVelocityBarChart + DayOfWeekDistributionChart).
- Tab 2: Session Performance (SessionSummaryTableModel in QTableView + SessionLifecycleDistributionChart).
- Tab 3: Failure Hotspots (FailureHotspotsTableModel in QTableView with in-memory substring filtering).
- Tab 4: Collections & Audit (CollectionDistributionChart + CollectionDistributionTableModel + AnomalyRegistryTableModel).
- Asynchronous query coordination via AnalyticsCoordinator (Single Query Engine).
- Loading, empty, and error presentation (non-blocking diagnostic banner).
- Single-registration application quit hook via AbandonedWorkerReaper.
- Safe lifecycle shutdown via AnalyticsCoordinator.shutdown() and AbandonedWorkerReaper.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import time
from typing import Any, List, Optional, Sequence, Union
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QThread, Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from udemy_link_manager.services.analytics_export_service import AnalyticsCsvExporter
from udemy_link_manager.services.analytics_json_export_service import AnalyticsJsonExporter
from udemy_link_manager.services.analytics_pdf_export_service import AnalyticsPdfExporter

from udemy_link_manager.services.analytics_service import (
    AnalyticsContext,
    AnalyticsDashboardSnapshot,
    AnalyticsService,
    KpiSummary,
    custom_calendar_range_to_utc,
)
from udemy_link_manager.ui.analytics_charts import (
    ChartCard,
    CollectionDistributionChart,
    DailyVelocityBarChart,
    DayOfWeekDistributionChart,
    SessionLifecycleDistributionChart,
)
from udemy_link_manager.ui.export_helpers import default_export_file_path
from udemy_link_manager.ui.analytics_models import (
    AbandonedWorkerReaper,
    AnalyticsCoordinator,
    AnomalyRegistryTableModel,
    CollectionDistributionTableModel,
    FailureHotspotsTableModel,
    SessionSummaryTableModel,
)


class KpiCard(QFrame):
    """
    Individual card widget displaying a high-level KPI metric with dark theme styling.
    """

    def __init__(
        self,
        title: str,
        value: str = "-",
        subtitle: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            """
            KpiCard {
                background-color: #1e293b;
                border: 1px solid #334155;
                border-radius: 8px;
            }
            """
        )
        self.setMinimumHeight(84)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(4)

        self.lbl_title = QLabel(title.upper())
        self.lbl_title.setStyleSheet("color: #94a3b8; font-size: 11px; font-weight: 700; letter-spacing: 0.5px;")

        self.lbl_value = QLabel(value)
        self.lbl_value.setStyleSheet("color: #f8fafc; font-size: 22px; font-weight: 800;")

        self.lbl_subtitle = QLabel(subtitle)
        self.lbl_subtitle.setStyleSheet("color: #64748b; font-size: 11px;")

        layout.addWidget(self.lbl_title)
        layout.addWidget(self.lbl_value)
        layout.addWidget(self.lbl_subtitle)

    def set_values(self, value: str, subtitle: Optional[str] = None) -> None:
        """Update value and optional subtitle text."""
        self.lbl_value.setText(value)
        if subtitle is not None:
            self.lbl_subtitle.setText(subtitle)


class AnalyticsDashboardDialog(QDialog):
    """
    Analytics & Insights Dashboard dialog window (Milestone 4.2).
    Provides the multi-tab interface integrating charts and virtualized table models.
    """

    _about_to_quit_connected: bool = False

    def __init__(
        self,
        db_path: Union[str, Path],
        service: Optional[AnalyticsService] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Udemy Link Manager — Analytics & Insights Dashboard")
        self.resize(1180, 760)
        self.setMinimumSize(960, 600)

        # Ensure dialog C++ object is scheduled for deletion upon close (Milestone 4.4 hardening)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        # Single-registration hook for application quit lifecycle
        self._ensure_about_to_quit_connected()

        self._db_path = Path(db_path).resolve()
        self.service = service or AnalyticsService(self._db_path)
        self.coordinator = AnalyticsCoordinator(service=self.service, parent=self)

        # Table Models (Qt Model/View)
        self.session_model = SessionSummaryTableModel(parent=self)
        self.failure_model = FailureHotspotsTableModel(parent=self)
        self.collection_model = CollectionDistributionTableModel(parent=self)
        self.anomaly_model = AnomalyRegistryTableModel(parent=self)

        # Canvas Painter Chart Widgets
        self.chart_daily = DailyVelocityBarChart(parent=self)
        self.chart_day_of_week = DayOfWeekDistributionChart(parent=self)
        self.chart_lifecycle = SessionLifecycleDistributionChart(parent=self)
        self.chart_collection = CollectionDistributionChart(parent=self)

        # Internal state
        self._last_snapshot: Optional[AnalyticsDashboardSnapshot] = None
        self._is_loading: bool = False
        self._is_exporting: bool = False
        self._last_exported_path: Optional[Path] = None
        self._last_applied_range_key: str = "last_30_days"
        self._applied_custom_start_date: Optional[date] = None
        self._applied_custom_end_date: Optional[date] = None

        self._init_ui()
        self._connect_signals()

        # Initial data load
        self.refresh_data()

    @classmethod
    def _ensure_about_to_quit_connected(cls) -> None:
        """Ensure AbandonedWorkerReaper.on_application_quit is hooked to aboutToQuit exactly once."""
        AbandonedWorkerReaper.ensure_hooked()
        cls._about_to_quit_connected = True

    # -------------------------------------------------------------------------
    # UI Layout Construction
    # -------------------------------------------------------------------------

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 14, 14, 14)
        main_layout.setSpacing(10)

        # 1. Header Filter Bar
        header_bar = self._build_header_bar()
        main_layout.addWidget(header_bar)

        # 1b. Inline Custom Date-Range Selector Bar (CAND-09, hidden until selected)
        self.custom_range_bar = self._build_custom_range_bar()
        main_layout.addWidget(self.custom_range_bar)
        self.custom_range_bar.setVisible(False)

        # 2. Error Diagnostic Banner (hidden by default)
        self.error_banner = self._build_error_banner()
        main_layout.addWidget(self.error_banner)
        self.error_banner.setVisible(False)

        # 3. Top KPI Summary Cards (5 cards)
        kpi_bar = self._build_kpi_bar()
        main_layout.addWidget(kpi_bar)

        # 4. Main Multi-Tab Widget (Milestone 4.2)
        self.tab_widget = QTabWidget(self)
        self.tab_widget.setStyleSheet(
            """
            QTabWidget::pane {
                border: 1px solid #334155;
                background-color: #0f172a;
                border-radius: 6px;
            }
            QTabBar::tab {
                background-color: #1e293b;
                color: #94a3b8;
                padding: 8px 16px;
                margin-right: 4px;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                font-weight: 600;
            }
            QTabBar::tab:selected {
                background-color: #0f172a;
                color: #38bdf8;
                border-top: 2px solid #38bdf8;
            }
            """
        )

        self.tab_widget.addTab(self._build_tab_activity(), "Activity & Trends")
        self.tab_widget.addTab(self._build_tab_sessions(), "Session Performance")
        self.tab_widget.addTab(self._build_tab_failures(), "Failure Hotspots")
        self.tab_widget.addTab(self._build_tab_audit(), "Collections & Audit")
        main_layout.addWidget(self.tab_widget, stretch=1)

        # 5. Footer Action Bar
        footer_bar = self._build_footer_bar()
        main_layout.addWidget(footer_bar)

    def _build_header_bar(self) -> QWidget:
        frame = QFrame(self)
        frame.setStyleSheet(
            """
            QFrame {
                background-color: #1e293b;
                border: 1px solid #334155;
                border-radius: 8px;
            }
            QLabel {
                color: #94a3b8;
                font-size: 12px;
                font-weight: 600;
            }
            QComboBox {
                background-color: #0f172a;
                color: #f8fafc;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 4px 8px;
                min-width: 130px;
            }
            QPushButton {
                background-color: #2563eb;
                color: white;
                font-weight: 600;
                border: none;
                border-radius: 4px;
                padding: 5px 14px;
            }
            QPushButton:hover {
                background-color: #1d4ed8;
            }
            QPushButton:disabled {
                background-color: #475569;
                color: #94a3b8;
            }
            """
        )
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        # Date Range Filter
        layout.addWidget(QLabel("Date Range:"))
        self.combo_date_range = QComboBox(self)
        self.combo_date_range.setAccessibleName("Analytics Date Range")
        self.combo_date_range.addItem("Last 7 Days", "last_7_days")
        self.combo_date_range.addItem("Last 30 Days", "last_30_days")
        self.combo_date_range.addItem("Last 90 Days", "last_90_days")
        self.combo_date_range.addItem("All Time", "all_time")
        self.combo_date_range.addItem("Custom Date Range...", "custom")
        self.combo_date_range.setCurrentIndex(1)  # Default: Last 30 Days
        self.combo_date_range.currentIndexChanged.connect(self._on_date_range_combo_changed)
        layout.addWidget(self.combo_date_range)

        self.lbl_active_custom_range = QLabel("", self)
        self.lbl_active_custom_range.setStyleSheet("color: #38bdf8; font-weight: 600;")
        self.lbl_active_custom_range.setVisible(False)
        layout.addWidget(self.lbl_active_custom_range)

        layout.addSpacing(8)

        # Timezone Filter
        layout.addWidget(QLabel("Timezone:"))
        self.combo_timezone = QComboBox(self)
        self.combo_timezone.addItem("System Local", "local")
        self.combo_timezone.addItem("UTC", "utc")
        self.combo_timezone.currentIndexChanged.connect(self._on_filter_changed)
        layout.addWidget(self.combo_timezone)

        layout.addSpacing(8)

        # Refresh button
        self.btn_refresh = QPushButton("Refresh", self)
        self.btn_refresh.clicked.connect(self.refresh_data)
        layout.addWidget(self.btn_refresh)

        # Export Button & Format Dropdown Menu (Milestone 5.4)
        self.btn_export = QPushButton("Export ▾", self)
        self.btn_export.setStyleSheet(
            """
            QPushButton {
                background-color: #059669;
                color: white;
                font-weight: 600;
                border: none;
                border-radius: 4px;
                padding: 5px 14px;
            }
            QPushButton:hover {
                background-color: #047857;
            }
            QPushButton:disabled {
                background-color: #475569;
                color: #94a3b8;
            }
            """
        )

        self.menu_export = QMenu(self)
        self.menu_export.setStyleSheet(
            """
            QMenu {
                background-color: #1e293b;
                color: #f8fafc;
                border: 1px solid #334155;
                border-radius: 6px;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 20px 6px 12px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #2563eb;
                color: white;
            }
            """
        )

        self.action_export_csv = self.menu_export.addAction("Export CSV Package (.zip)...")
        self.action_export_json = self.menu_export.addAction("Export JSON Report (.json)...")
        self.action_export_pdf = self.menu_export.addAction("Export PDF Report (.pdf)...")

        self.action_export_csv.triggered.connect(lambda: self.export_csv())
        self.action_export_json.triggered.connect(lambda: self.export_json())
        self.action_export_pdf.triggered.connect(lambda: self.export_pdf())

        self.btn_export.setMenu(self.menu_export)
        layout.addWidget(self.btn_export)

        # Mini Progress Bar
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedWidth(140)
        self.progress_bar.setStyleSheet(
            """
            QProgressBar {
                background-color: #0f172a;
                color: #f8fafc;
                border: 1px solid #475569;
                border-radius: 4px;
                text-align: center;
                font-size: 11px;
            }
            QProgressBar::chunk {
                background-color: #38bdf8;
                border-radius: 3px;
            }
            """
        )
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        # Status Label
        self.lbl_status = QLabel("Ready", self)
        self.lbl_status.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(self.lbl_status, stretch=1)

        return frame

    def _build_error_banner(self) -> QFrame:
        banner = QFrame(self)
        banner.setStyleSheet(
            """
            QFrame {
                background-color: #450a0a;
                border: 1px solid #dc2626;
                border-radius: 6px;
                padding: 6px;
            }
            QLabel {
                color: #fecaca;
                font-size: 12px;
            }
            QPushButton {
                background-color: transparent;
                color: #fca5a5;
                font-weight: bold;
                border: none;
                font-size: 14px;
                padding: 0 4px;
            }
            QPushButton:hover {
                color: #ffffff;
            }
            """
        )
        layout = QHBoxLayout(banner)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(8)

        self.lbl_error_msg = QLabel(banner)
        self.lbl_error_msg.setWordWrap(True)
        layout.addWidget(self.lbl_error_msg, stretch=1)

        btn_dismiss = QPushButton("×", banner)
        btn_dismiss.setToolTip("Dismiss Alert")
        btn_dismiss.clicked.connect(lambda: banner.setVisible(False))
        layout.addWidget(btn_dismiss)

        return banner

    def _build_kpi_bar(self) -> QWidget:
        container = QWidget(self)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.card_total_courses = KpiCard("Total Courses", "-", "Opened: - | Unopened: -", container)
        self.card_launch_requests = KpiCard("Launch Requests", "-", "Legacy: - | Skipped: -", container)
        self.card_failed_launches = KpiCard("Failed Launches", "-", "Anomalies: -", container)
        self.card_dispatch_rate = KpiCard("Dispatch Rate", "- %", "Dispatched vs Failed", container)
        self.card_starred_courses = KpiCard("Starred Courses", "-", "Bookmarked Courses", container)

        layout.addWidget(self.card_total_courses)
        layout.addWidget(self.card_launch_requests)
        layout.addWidget(self.card_failed_launches)
        layout.addWidget(self.card_dispatch_rate)
        layout.addWidget(self.card_starred_courses)

        return container

    def _build_tab_activity(self) -> QWidget:
        tab = QWidget(self)
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        card_daily = ChartCard(self.chart_daily, title="Daily Launch Velocity", subtitle="Dispatched Requests vs. Failed Launches")
        card_day_of_week = ChartCard(self.chart_day_of_week, title="Day-of-Week Distribution", subtitle="Activity volume by day")

        splitter = QSplitter(Qt.Orientation.Horizontal, tab)
        splitter.addWidget(card_daily)
        splitter.addWidget(card_day_of_week)
        splitter.setStretchFactor(0, 6)
        splitter.setStretchFactor(1, 4)

        layout.addWidget(splitter)
        return tab

    def _build_tab_sessions(self) -> QWidget:
        tab = QWidget(self)
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # Left: Session summary table view
        left_panel = QFrame(tab)
        left_panel.setFrameShape(QFrame.Shape.StyledPanel)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(6, 6, 6, 6)
        left_layout.setSpacing(6)

        lbl_table = QLabel("Batch Opening Sessions")
        lbl_table.setStyleSheet("color: #f8fafc; font-weight: 700; font-size: 13px;")
        left_layout.addWidget(lbl_table)

        self.table_sessions = QTableView(left_panel)
        self.table_sessions.setModel(self.session_model)
        self.table_sessions.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table_sessions.setAlternatingRowColors(True)
        self.table_sessions.setSortingEnabled(True)
        self.table_sessions.setStyleSheet(
            """
            QTableView {
                background-color: #0f172a;
                alternate-background-color: #1e293b;
                color: #f8fafc;
                gridline-color: #334155;
                border: 1px solid #334155;
                border-radius: 4px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 600;
                border: 1px solid #334155;
                padding: 4px;
            }
            """
        )
        self.table_sessions.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table_sessions.horizontalHeader().setStretchLastSection(True)
        left_layout.addWidget(self.table_sessions)

        # Right: Lifecycle Distribution Donut Chart (Preserving 5-Category State Machine)
        card_lifecycle = ChartCard(
            self.chart_lifecycle,
            title="Session Lifecycle Distribution",
            subtitle="Completed, Stopped, Interrupted, In-Progress & Other",
        )

        splitter = QSplitter(Qt.Orientation.Horizontal, tab)
        splitter.addWidget(left_panel)
        splitter.addWidget(card_lifecycle)
        splitter.setStretchFactor(0, 6)
        splitter.setStretchFactor(1, 4)

        layout.addWidget(splitter)
        return tab

    def _build_tab_failures(self) -> QWidget:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # Header bar with in-memory search filter
        filter_bar = QHBoxLayout()
        lbl_title = QLabel("Failure Hotspots by Course")
        lbl_title.setStyleSheet("color: #f8fafc; font-weight: 700; font-size: 13px;")
        filter_bar.addWidget(lbl_title)
        filter_bar.addStretch()

        self.edit_failure_search = QLineEdit(tab)
        self.edit_failure_search.setPlaceholderText("Search course or error...")
        self.edit_failure_search.setFixedWidth(240)
        self.edit_failure_search.setStyleSheet(
            """
            QLineEdit {
                background-color: #1e293b;
                color: #f8fafc;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 4px 8px;
            }
            """
        )
        self.edit_failure_search.textChanged.connect(self._on_failure_search_changed)
        filter_bar.addWidget(self.edit_failure_search)
        layout.addLayout(filter_bar)

        self.table_failures = QTableView(tab)
        self.table_failures.setModel(self.failure_model)
        self.table_failures.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table_failures.setAlternatingRowColors(True)
        self.table_failures.setSortingEnabled(True)
        self.table_failures.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table_failures.customContextMenuRequested.connect(self._on_failure_context_menu)
        self.table_failures.setStyleSheet(
            """
            QTableView {
                background-color: #0f172a;
                alternate-background-color: #1e293b;
                color: #f8fafc;
                gridline-color: #334155;
                border: 1px solid #334155;
                border-radius: 4px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 600;
                border: 1px solid #334155;
                padding: 4px;
            }
            """
        )
        self.table_failures.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table_failures.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table_failures)

        return tab

    def _build_tab_audit(self) -> QWidget:
        tab = QWidget(self)
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # Left: Collection distribution chart + table
        left_panel = QFrame(tab)
        left_panel.setFrameShape(QFrame.Shape.StyledPanel)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(6, 6, 6, 6)
        left_layout.setSpacing(6)

        card_collection = ChartCard(
            self.chart_collection,
            title="Course Collection Distribution",
            subtitle="Course count by collection",
        )
        left_layout.addWidget(card_collection, stretch=1)

        self.table_collections = QTableView(left_panel)
        self.table_collections.setModel(self.collection_model)
        self.table_collections.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table_collections.setAlternatingRowColors(True)
        self.table_collections.setSortingEnabled(True)
        self.table_collections.setMaximumHeight(180)
        self.table_collections.setStyleSheet(
            """
            QTableView {
                background-color: #0f172a;
                alternate-background-color: #1e293b;
                color: #f8fafc;
                gridline-color: #334155;
                border: 1px solid #334155;
                border-radius: 4px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 600;
                border: 1px solid #334155;
                padding: 4px;
            }
            """
        )
        self.table_collections.horizontalHeader().setStretchLastSection(True)
        left_layout.addWidget(self.table_collections)

        # Right: Anomaly audit table (using authoritative AnomalyRegistryTableModel)
        right_panel = QFrame(tab)
        right_panel.setFrameShape(QFrame.Shape.StyledPanel)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 6, 6, 6)
        right_layout.setSpacing(6)

        self.lbl_audit_summary = QLabel("Timestamp & Schema Integrity Audit")
        self.lbl_audit_summary.setStyleSheet("color: #f8fafc; font-weight: 700; font-size: 13px;")
        right_layout.addWidget(self.lbl_audit_summary)

        self.table_anomalies = QTableView(right_panel)
        self.table_anomalies.setModel(self.anomaly_model)
        self.table_anomalies.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table_anomalies.setAlternatingRowColors(True)
        self.table_anomalies.setSortingEnabled(True)
        self.table_anomalies.setStyleSheet(
            """
            QTableView {
                background-color: #0f172a;
                alternate-background-color: #1e293b;
                color: #f8fafc;
                gridline-color: #334155;
                border: 1px solid #334155;
                border-radius: 4px;
            }
            QHeaderView::section {
                background-color: #1e293b;
                color: #94a3b8;
                font-weight: 600;
                border: 1px solid #334155;
                padding: 4px;
            }
            """
        )
        self.table_anomalies.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table_anomalies.horizontalHeader().setStretchLastSection(True)
        right_layout.addWidget(self.table_anomalies)

        splitter = QSplitter(Qt.Orientation.Horizontal, tab)
        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 5)

        layout.addWidget(splitter)
        return tab

    def _build_footer_bar(self) -> QWidget:
        container = QWidget(self)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(10)

        self.lbl_footer_info = QLabel("Initializing analytics engine...", container)
        self.lbl_footer_info.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(self.lbl_footer_info, stretch=1)

        self.btn_close = QPushButton("Close", container)
        self.btn_close.setMinimumWidth(90)
        self.btn_close.setStyleSheet(
            """
            QPushButton {
                background-color: #334155;
                color: #f8fafc;
                font-weight: 600;
                border: none;
                border-radius: 4px;
                padding: 6px 16px;
            }
            QPushButton:hover {
                background-color: #475569;
            }
            """
        )
        self.btn_close.clicked.connect(self.accept)
        layout.addWidget(self.btn_close)

        return container

    # -------------------------------------------------------------------------
    # Signal Connections & Asynchronous Flow
    # -------------------------------------------------------------------------

    def _build_custom_range_bar(self) -> QFrame:
        """Build inline non-modal start/end calendar picker bar for Custom Date Range."""
        frame = QFrame(self)
        frame.setStyleSheet(
            """
            QFrame {
                background-color: #1e293b;
                border: 1px solid #334155;
                border-radius: 8px;
            }
            QLabel {
                color: #cbd5e1;
                font-size: 12px;
                font-weight: 600;
            }
            QDateEdit {
                background-color: #0f172a;
                color: #f8fafc;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 4px 8px;
                min-width: 120px;
            }
            QPushButton {
                background-color: #2563eb;
                color: white;
                font-weight: 600;
                border: none;
                border-radius: 4px;
                padding: 5px 12px;
            }
            QPushButton:hover {
                background-color: #1d4ed8;
            }
            QPushButton:disabled {
                background-color: #475569;
                color: #94a3b8;
            }
            """
        )
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        min_qdate = QDate(1970, 1, 1)
        max_qdate = QDate(9999, 12, 30)

        lbl_start = QLabel("Start Date:", frame)
        self.date_start_edit = QDateEdit(frame)
        self.date_start_edit.setCalendarPopup(True)
        self.date_start_edit.setDisplayFormat("yyyy-MM-dd")
        self.date_start_edit.setDateRange(min_qdate, max_qdate)
        self.date_start_edit.setAccessibleName("Custom Start Date")
        self.date_start_edit.setToolTip("Inclusive start calendar date (YYYY-MM-DD)")
        self.date_start_edit.dateChanged.connect(lambda _qd: self._validate_custom_date_inputs())

        lbl_end = QLabel("End Date:", frame)
        self.date_end_edit = QDateEdit(frame)
        self.date_end_edit.setCalendarPopup(True)
        self.date_end_edit.setDisplayFormat("yyyy-MM-dd")
        self.date_end_edit.setDateRange(min_qdate, max_qdate)
        self.date_end_edit.setAccessibleName("Custom End Date")
        self.date_end_edit.setToolTip("Inclusive end calendar date (YYYY-MM-DD)")
        self.date_end_edit.dateChanged.connect(lambda _qd: self._validate_custom_date_inputs())

        self.btn_apply_custom_range = QPushButton("Apply Range", frame)
        self.btn_apply_custom_range.setAccessibleName("Apply Custom Date Range")
        self.btn_apply_custom_range.clicked.connect(self.apply_custom_date_range)

        self.btn_cancel_custom_range = QPushButton("Cancel", frame)
        self.btn_cancel_custom_range.setAccessibleName("Cancel Custom Date Range")
        self.btn_cancel_custom_range.setStyleSheet(
            """
            QPushButton {
                background-color: #334155;
                color: #e2e8f0;
                font-weight: 600;
                border: none;
                border-radius: 4px;
                padding: 5px 12px;
            }
            QPushButton:hover {
                background-color: #475569;
            }
            """
        )
        self.btn_cancel_custom_range.clicked.connect(self.cancel_custom_date_range)

        self.lbl_custom_range_validation = QLabel("", frame)
        self.lbl_custom_range_validation.setStyleSheet("color: #f87171; font-weight: 600;")
        self.lbl_custom_range_validation.setVisible(False)

        layout.addWidget(lbl_start)
        layout.addWidget(self.date_start_edit)
        layout.addWidget(lbl_end)
        layout.addWidget(self.date_end_edit)
        layout.addWidget(self.btn_apply_custom_range)
        layout.addWidget(self.btn_cancel_custom_range)
        layout.addWidget(self.lbl_custom_range_validation, stretch=1)
        return frame

    def _connect_signals(self) -> None:
        self.coordinator.data_loaded.connect(self._on_data_loaded)
        self.coordinator.load_failed.connect(self._on_load_failed)
        self.coordinator.progress_changed.connect(self._on_progress_changed)
        self.coordinator.load_cancelled.connect(self._on_load_cancelled)

    def _resolve_reporting_tz(self) -> Any:
        tz_key = self.combo_timezone.currentData() or "local"
        if tz_key == "utc":
            return ZoneInfo("UTC")
        try:
            local_tz = datetime.now().astimezone().tzinfo
            return local_tz if local_tz is not None else ZoneInfo("UTC")
        except Exception:
            return ZoneInfo("UTC")

    @staticmethod
    def _qdate_to_date(qdate: QDate) -> date:
        return date(qdate.year(), qdate.month(), qdate.day())

    @staticmethod
    def _date_to_qdate(d: date) -> QDate:
        clamped = min(max(d, date(1970, 1, 1)), date(9999, 12, 30))
        return QDate(clamped.year, clamped.month, clamped.day)

    def _initialize_custom_range_pickers(self) -> None:
        """Initialize start/end pickers sensibly from the active dashboard context."""
        rep_tz = self._resolve_reporting_tz()
        now_local = datetime.now(timezone.utc).astimezone(rep_tz).date()

        init_start: Optional[date] = None
        init_end: Optional[date] = None

        if self._last_applied_range_key == "custom" and self._applied_custom_start_date and self._applied_custom_end_date:
            init_start = self._applied_custom_start_date
            init_end = self._applied_custom_end_date
        else:
            active_ctx = (
                self._last_snapshot.context
                if self._last_snapshot is not None
                else self._get_active_context()
            )
            if active_ctx.date_range_start_utc is not None:
                init_start = active_ctx.date_range_start_utc.astimezone(rep_tz).date()
                if active_ctx.date_range_end_utc is not None:
                    init_end = active_ctx.date_range_end_utc.astimezone(rep_tz).date()
                else:
                    init_end = now_local
            elif self._last_snapshot is not None and self._last_snapshot.daily_velocity:
                try:
                    init_start = date.fromisoformat(self._last_snapshot.daily_velocity[0].date_str)
                    init_end = date.fromisoformat(self._last_snapshot.daily_velocity[-1].date_str)
                except ValueError:
                    init_start = None
                    init_end = None

        if init_start is None or init_end is None:
            init_end = now_local
            init_start = now_local - timedelta(days=30)

        if init_start > init_end:
            init_start = init_end

        self.date_start_edit.blockSignals(True)
        self.date_end_edit.blockSignals(True)
        try:
            self.date_start_edit.setDate(self._date_to_qdate(init_start))
            self.date_end_edit.setDate(self._date_to_qdate(init_end))
        finally:
            self.date_start_edit.blockSignals(False)
            self.date_end_edit.blockSignals(False)

        self._validate_custom_date_inputs()

    def _validate_custom_date_inputs(self) -> bool:
        """Validate picker dates strictly cleanly before enabling acceptance."""
        start_q = self.date_start_edit.date()
        end_q = self.date_end_edit.date()
        if not start_q.isValid() or not end_q.isValid():
            self.btn_apply_custom_range.setEnabled(False)
            self.lbl_custom_range_validation.setText("Please select valid start and end dates.")
            self.lbl_custom_range_validation.setVisible(True)
            return False

        start_d = self._qdate_to_date(start_q)
        end_d = self._qdate_to_date(end_q)
        if start_d > end_d:
            self.btn_apply_custom_range.setEnabled(False)
            self.lbl_custom_range_validation.setText(
                f"Invalid range: Start Date ({start_d.isoformat()}) cannot be after End Date ({end_d.isoformat()})."
            )
            self.lbl_custom_range_validation.setVisible(True)
            return False

        self.btn_apply_custom_range.setEnabled(True)
        self.lbl_custom_range_validation.setText("")
        self.lbl_custom_range_validation.setVisible(False)
        return True

    def _update_active_custom_range_badge(self) -> None:
        if (
            self._last_applied_range_key == "custom"
            and self._applied_custom_start_date is not None
            and self._applied_custom_end_date is not None
        ):
            text = (
                f"{self._applied_custom_start_date.isoformat()} to "
                f"{self._applied_custom_end_date.isoformat()}"
            )
            self.lbl_active_custom_range.setText(f"({text})")
            self.lbl_active_custom_range.setVisible(True)
            self.combo_date_range.setToolTip(f"Active Custom Range: {text}")
        else:
            self.lbl_active_custom_range.setText("")
            self.lbl_active_custom_range.setVisible(False)
            self.combo_date_range.setToolTip("")

    def _on_date_range_combo_changed(self) -> None:
        """Handle date-range combo selection without losing current dashboard on draft cancel."""
        selected_key = self.combo_date_range.currentData() or "last_30_days"
        if selected_key == "custom":
            self._initialize_custom_range_pickers()
            self.custom_range_bar.setVisible(True)
            self.date_start_edit.setFocus()
            return

        self._last_applied_range_key = selected_key
        self.custom_range_bar.setVisible(False)
        self.lbl_custom_range_validation.setVisible(False)
        self._update_active_custom_range_badge()
        self._on_filter_changed()

    def apply_custom_date_range(self) -> bool:
        """Validate and apply inline custom calendar bounds, then refresh dashboard."""
        if not self._validate_custom_date_inputs():
            return False

        start_d = self._qdate_to_date(self.date_start_edit.date())
        end_d = self._qdate_to_date(self.date_end_edit.date())
        rep_tz = self._resolve_reporting_tz()

        try:
            custom_calendar_range_to_utc(start_d, end_d, reporting_tz=rep_tz)
        except (TypeError, ValueError) as exc:
            self.btn_apply_custom_range.setEnabled(False)
            self.lbl_custom_range_validation.setText(str(exc))
            self.lbl_custom_range_validation.setVisible(True)
            return False

        self._last_applied_range_key = "custom"
        self._applied_custom_start_date = start_d
        self._applied_custom_end_date = end_d
        self._update_active_custom_range_badge()
        self.refresh_data()
        return True

    def cancel_custom_date_range(self) -> None:
        """Discard unapplied custom date-range edits cleanly without altering active dashboard."""
        self.lbl_custom_range_validation.setText("")
        self.lbl_custom_range_validation.setVisible(False)

        if (
            self._last_applied_range_key == "custom"
            and self._applied_custom_start_date is not None
            and self._applied_custom_end_date is not None
        ):
            self.date_start_edit.blockSignals(True)
            self.date_end_edit.blockSignals(True)
            try:
                self.date_start_edit.setDate(self._date_to_qdate(self._applied_custom_start_date))
                self.date_end_edit.setDate(self._date_to_qdate(self._applied_custom_end_date))
            finally:
                self.date_start_edit.blockSignals(False)
                self.date_end_edit.blockSignals(False)
            self.btn_apply_custom_range.setEnabled(True)
            return

        idx = self.combo_date_range.findData(self._last_applied_range_key)
        if idx < 0:
            idx = 1  # Default fallback: Last 30 Days
        self.combo_date_range.blockSignals(True)
        try:
            self.combo_date_range.setCurrentIndex(idx)
        finally:
            self.combo_date_range.blockSignals(False)
        self.custom_range_bar.setVisible(False)
        self._update_active_custom_range_badge()

    def _on_filter_changed(self) -> None:
        """Triggered when active preset or timezone selection changes."""
        self.refresh_data()

    def _get_active_context(self) -> AnalyticsContext:
        """Construct an AnalyticsContext reflecting active filter selections."""
        now_utc = datetime.now(timezone.utc)
        rep_tz = self._resolve_reporting_tz()

        # Date range (presets remain unchanged; custom uses inclusive calendar day -> [start, end))
        range_key = self._last_applied_range_key or "last_30_days"
        start_utc: Optional[datetime] = None
        end_utc: Optional[datetime] = now_utc

        if (
            range_key == "custom"
            and self._applied_custom_start_date is not None
            and self._applied_custom_end_date is not None
        ):
            start_utc, end_utc = custom_calendar_range_to_utc(
                self._applied_custom_start_date,
                self._applied_custom_end_date,
                reporting_tz=rep_tz,
            )
        elif range_key == "last_7_days":
            start_utc = now_utc - timedelta(days=7)
        elif range_key == "last_30_days":
            start_utc = now_utc - timedelta(days=30)
        elif range_key == "last_90_days":
            start_utc = now_utc - timedelta(days=90)
        elif range_key == "all_time":
            start_utc = None
            end_utc = None

        return AnalyticsContext(
            snapshot_utc=now_utc,
            reporting_tz=rep_tz,
            date_range_start_utc=start_utc,
            date_range_end_utc=end_utc,
            session_type_filter=None,
        )

    def refresh_data(self) -> None:
        """Request asynchronous refresh of dashboard snapshot."""
        if not self._db_path.is_file():
            self._on_load_failed(
                f"Database file not found: {self._db_path}",
                "tier_4_missing_db",
                270,
            )
            return

        self._is_loading = True
        self.btn_refresh.setEnabled(False)
        self.btn_export.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(5)
        self.lbl_status.setText("Querying analytics...")
        self.error_banner.setVisible(False)

        context = self._get_active_context()
        self.coordinator.refresh(context)

    def _on_progress_changed(self, step: int, total_steps: int, desc: str) -> None:
        """Update mini progress bar and status text during query execution."""
        pct = int((step / max(1, total_steps)) * 100)
        self.progress_bar.setValue(pct)
        self.lbl_status.setText(f"{desc} ({pct}%)")

    def _on_data_loaded(self, snapshot: AnalyticsDashboardSnapshot) -> None:
        """Handle successfully loaded snapshot on GUI thread."""
        self._last_snapshot = snapshot
        self._is_loading = False
        self.btn_refresh.setEnabled(True)
        self.btn_export.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.lbl_status.setText("Ready")

        # 1. Update KPI Summary Cards
        kpi: KpiSummary = snapshot.kpi
        self.card_total_courses.set_values(
            f"{kpi.total_courses:,}",
            f"Opened: {kpi.opened_courses:,} | Unopened: {kpi.unopened_courses:,}",
        )
        self.card_launch_requests.set_values(
            f"{kpi.launch_requests:,}",
            f"Legacy: {kpi.legacy_count:,} | Skipped: {kpi.skipped_count:,}",
        )
        self.card_failed_launches.set_values(
            f"{kpi.failed_launches:,}",
            f"Anomalies: {kpi.anomaly_count:,}",
        )
        self.card_dispatch_rate.set_values(
            f"{kpi.dispatch_rate:.1f}%",
            "Dispatched vs Failed",
        )
        self.card_starred_courses.set_values(
            f"{kpi.starred_courses:,}",
            "Bookmarked Courses",
        )

        # 2. Update Tab 1: Activity & Trends
        tz_name = self.combo_timezone.currentText()
        self.chart_daily.set_data(snapshot.daily_velocity, timezone_name=tz_name)
        self.chart_day_of_week.set_data(snapshot.day_of_week)

        # 3. Update Tab 2: Session Performance
        self.session_model.set_items(snapshot.sessions)
        self.chart_lifecycle.set_data(snapshot.session_metrics, snapshot.sessions)

        # 4. Update Tab 3: Failure Hotspots
        self.failure_model.set_items(snapshot.failure_hotspots)
        if hasattr(self, "edit_failure_search") and self.edit_failure_search.text().strip():
            self._on_failure_search_changed(self.edit_failure_search.text())

        # 5. Update Tab 4: Collections & Audit
        self.chart_collection.set_data(snapshot.collection_distribution)
        self.collection_model.set_items(snapshot.collection_distribution)
        self.anomaly_model.set_items(snapshot.anomaly_audit.anomalies)

        audit = snapshot.anomaly_audit
        self.lbl_audit_summary.setText(
            f"Integrity Audit: {audit.total_rows_scanned:,} rows scanned | "
            f"{audit.anomalies_count:,} anomalies flagged"
        )

        # 6. Footer status info
        range_suffix = ""
        if (
            self._last_applied_range_key == "custom"
            and self._applied_custom_start_date is not None
            and self._applied_custom_end_date is not None
        ):
            range_suffix = (
                f" | Range: {self._applied_custom_start_date.isoformat()} to "
                f"{self._applied_custom_end_date.isoformat()}"
            )
        self.lbl_footer_info.setText(
            f"Loaded snapshot in {snapshot.elapsed_ms:.1f}ms | Generation: {snapshot.generation}"
            f"{range_suffix} | Database: {self._db_path.name}"
        )

    def _on_load_failed(self, error_msg: str, error_tier: str, raw_code: int) -> None:
        """Handle analytical query failure."""
        self._is_loading = False
        self.btn_refresh.setEnabled(True)
        self.btn_export.setEnabled(self._last_snapshot is not None and not self._is_exporting)
        self.progress_bar.setVisible(False)
        self.lbl_status.setText("Query failed")

        # Display non-blocking error banner
        tier_label = error_tier.replace("_", " ").title()
        self.lbl_error_msg.setText(f"[{tier_label} - Code {raw_code}] {error_msg}")
        self.error_banner.setVisible(True)

        self.lbl_footer_info.setText(f"Failed to load analytics: {error_msg}")

    def _on_load_cancelled(self) -> None:
        """Handle cancelled query."""
        self._is_loading = False
        self.btn_refresh.setEnabled(True)
        self.btn_export.setEnabled(self._last_snapshot is not None and not self._is_exporting)
        self.progress_bar.setVisible(False)
        self.lbl_status.setText("Query cancelled")

    def _on_failure_search_changed(self, text: str) -> None:
        """In-memory filter for failure hotspots table by URL or error substring without SQL."""
        if self._last_snapshot is None:
            return
        query = text.strip().lower()
        if not query:
            self.failure_model.set_items(self._last_snapshot.failure_hotspots)
            return

        filtered = [
            it
            for it in self._last_snapshot.failure_hotspots
            if query in it.canonical_url.lower()
            or query in it.original_url.lower()
            or (it.latest_error_message and query in it.latest_error_message.lower())
        ]
        self.failure_model.set_items(filtered)

    def _on_failure_context_menu(self, pos: Any) -> None:
        """Context menu for failure hotspots table."""
        index = self.table_failures.indexAt(pos)
        if not index.isValid():
            return

        item = self.failure_model.get_item(index.row())
        if item is None:
            return

        menu = QMenu(self)
        action_copy_url = menu.addAction("Copy Canonical URL")
        action_copy_error = menu.addAction("Copy Error Message")

        action = menu.exec(self.table_failures.viewport().mapToGlobal(pos))
        if action == action_copy_url:
            QApplication.clipboard().setText(item.canonical_url)
        elif action == action_copy_error and item.latest_error_message:
            QApplication.clipboard().setText(item.latest_error_message)

    # -------------------------------------------------------------------------
    # Analytics Export Actions & Execution (Milestone 5.4)
    # -------------------------------------------------------------------------

    def _set_exporting_state(self, is_exporting: bool, format_name: str = "") -> None:
        """Toggle UI controls and cursor during export execution."""
        self._is_exporting = is_exporting
        self.btn_export.setEnabled(not is_exporting and self._last_snapshot is not None)
        self.action_export_csv.setEnabled(not is_exporting)
        self.action_export_json.setEnabled(not is_exporting)
        self.action_export_pdf.setEnabled(not is_exporting)
        self.btn_refresh.setEnabled(not is_exporting and not self._is_loading)

        if is_exporting:
            self.lbl_status.setText(f"Exporting {format_name}...")
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()
            if not self._is_loading and self.lbl_status.text().startswith("Exporting"):
                self.lbl_status.setText("Ready")

    def _generate_default_export_filename(self, ext: str) -> str:
        """Generate standardized default export filename with timestamp."""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        clean_ext = ext.lstrip(".").lower()
        return f"udemy_analytics_{ts}.{clean_ext}"

    def _prompt_save_destination(
        self, format_name: str, format_ext: str, file_filter: str
    ) -> Optional[Path]:
        """Display standard QFileDialog.getSaveFileName and return resolved Path or None."""
        default_filename = self._generate_default_export_filename(format_ext)
        start_dir = str(default_export_file_path(default_filename))

        chosen_str, _ = QFileDialog.getSaveFileName(
            self,
            f"Export Analytics — {format_name}",
            start_dir,
            file_filter,
        )
        if not chosen_str:
            return None

        target = Path(chosen_str).resolve()
        expected_suffix = f".{format_ext.lstrip('.').lower()}"
        if target.suffix.lower() != expected_suffix:
            target = target.with_suffix(expected_suffix)
        return target

    def _show_export_warning(self, message: str) -> None:
        """Display an export warning via the error banner and status label."""
        self.lbl_error_msg.setText(f"[Export Notice] {message}")
        self.error_banner.setVisible(True)
        self.lbl_status.setText("Export aborted")

    def _show_export_failure(self, format_name: str, error_msg: str) -> None:
        """Display an export failure via the error banner and status label."""
        self.lbl_error_msg.setText(f"[Export Error - {format_name}] {error_msg}")
        self.error_banner.setVisible(True)
        self.lbl_status.setText("Export failed")
        self.lbl_footer_info.setText(f"Failed to export {format_name}: {error_msg}")

    def _show_export_success(self, format_name: str, target: Path, elapsed_ms: float) -> None:
        """Update status and footer labels with successful export telemetry."""
        file_size = target.stat().st_size if target.exists() else 0
        self.lbl_status.setText(f"Exported {format_name}")
        self.lbl_footer_info.setText(
            f"Successfully exported {format_name} ({file_size:,} bytes) in {elapsed_ms:.1f}ms to {target.name}"
        )
        self._last_exported_path = target

    def export_csv(self, dest_path: Optional[Union[str, Path]] = None) -> Optional[Path]:
        """Export current snapshot as a multi-table CSV ZIP package."""
        return self._execute_export(
            format_key="csv",
            format_name="CSV Package",
            format_ext="zip",
            file_filter="CSV ZIP Package (*.zip);;All Files (*)",
            exporter_fn=AnalyticsCsvExporter.export_package,
            dest_path=dest_path,
        )

    def export_json(self, dest_path: Optional[Union[str, Path]] = None) -> Optional[Path]:
        """Export current snapshot as a versioned JSON report."""
        return self._execute_export(
            format_key="json",
            format_name="JSON Report",
            format_ext="json",
            file_filter="JSON Analytics Report (*.json);;All Files (*)",
            exporter_fn=AnalyticsJsonExporter.export_file,
            dest_path=dest_path,
        )

    def export_pdf(self, dest_path: Optional[Union[str, Path]] = None) -> Optional[Path]:
        """Export current snapshot as a vector PDF report (strictly on GUI thread)."""
        # Safety checks before prompting or executing
        app = QApplication.instance()
        if app is None or not isinstance(app, QApplication):
            raise RuntimeError("PDF export requires an active QApplication GUI instance.")
        if hasattr(QThread, "currentThread") and app.thread() != QThread.currentThread():
            raise RuntimeError("PDF export must be executed on the main GUI thread.")

        return self._execute_export(
            format_key="pdf",
            format_name="PDF Report",
            format_ext="pdf",
            file_filter="PDF Analytics Report (*.pdf);;All Files (*)",
            exporter_fn=AnalyticsPdfExporter.export_file,
            dest_path=dest_path,
        )

    def _execute_export(
        self,
        format_key: str,
        format_name: str,
        format_ext: str,
        file_filter: str,
        exporter_fn: Any,
        dest_path: Optional[Union[str, Path]] = None,
    ) -> Optional[Path]:
        """Generic, safe execution harness for all export formats."""
        if self._is_exporting:
            self._show_export_warning("Another export is already in progress.")
            return None

        if self._is_loading:
            self._show_export_warning("Analytics query is in progress. Please wait for refresh to complete.")
            return None

        if self._last_snapshot is None:
            self._show_export_warning("No analytics data available to export. Please refresh data first.")
            return None

        # Resolve destination path
        if dest_path is None:
            target = self._prompt_save_destination(format_name, format_ext, file_filter)
            if target is None:
                return None  # User cancelled
        else:
            target = Path(dest_path).resolve()
            expected_suffix = f".{format_ext.lstrip('.').lower()}"
            if target.suffix.lower() != expected_suffix:
                target = target.with_suffix(expected_suffix)

        # Snapshot consistency: capture local reference to guarantee single snapshot
        snapshot = self._last_snapshot

        self._set_exporting_state(True, format_name)
        try:
            start_t = time.perf_counter()
            result_path = exporter_fn(snapshot, target, overwrite=True)
            elapsed_ms = (time.perf_counter() - start_t) * 1000.0
            self._show_export_success(format_name, result_path, elapsed_ms)
            return result_path
        except Exception as exc:
            self._show_export_failure(format_name, str(exc))
            return None
        finally:
            self._set_exporting_state(False)

    # -------------------------------------------------------------------------
    # Lifecycle Teardown
    # -------------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:
        """
        Safely shut down the coordinator without QThread.terminate().
        Cooperatively cancels active worker and reaps uncompleted threads.
        """
        if self._is_exporting:
            QApplication.restoreOverrideCursor()
        if hasattr(self, "coordinator") and self.coordinator is not None:
            self.coordinator.shutdown(timeout_ms=500)
        super().closeEvent(event)
