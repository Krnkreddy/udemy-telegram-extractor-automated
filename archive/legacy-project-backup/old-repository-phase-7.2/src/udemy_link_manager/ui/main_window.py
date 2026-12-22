"""
udemy_link_manager/ui/main_window.py — Main desktop application window
======================================================================

Modern, responsive desktop interface for managing, filtering, and batch-opening
Udemy course coupon links with persistent opened-link tracking.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

from PySide6.QtCore import QItemSelectionModel, QModelIndex, Qt
from PySide6.QtGui import QAction, QClipboard, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStatusBar,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from udemy_link_manager.config import (
    APP_NAME,
    APP_VERSION,
    BATCH_SIZE_OPTIONS,
    DEFAULT_BATCH_SIZE,
    DEFAULT_DELAY_SECONDS,
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    DELAY_OPTIONS,
    LATEST_RUN_FILE,
    PERMANENT_ARCHIVE_FILE,
)
from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import DashboardStats, EventType, LinkItem, LinkStatus
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.services.browser_service import (
    BrowserDiscoveryService,
    BrowserLauncherInterface,
    ConfiguredBrowserLauncher,
)
from udemy_link_manager.services.file_watcher import (
    ScraperFileWatcher,
    resolve_authoritative_paths,
)
from udemy_link_manager.services.link_loader import LinkLoader, SourceLoadError
from udemy_link_manager.services.preferences_service import BrowserPreferenceManager
from udemy_link_manager.services.scraper_runner import (
    ScraperRunResult,
    ScraperRunner,
    ScraperState,
)
from udemy_link_manager.ui.analytics_dialog import AnalyticsDashboardDialog
from udemy_link_manager.ui.curation_dialogs import (
    AddToCollectionDialog,
    CollectionManagerDialog,
    CourseDetailsDialog,
    CourseNotesDialog,
    TagEditorDialog,
)
from udemy_link_manager.ui.dashboard_widget import DashboardWidget
from udemy_link_manager.ui.dialogs import (
    ConfirmRemainingDialog,
    ExportDialog,
    ResetHistoryDialog,
    SessionHistoryDialog,
)
from udemy_link_manager.ui.export_helpers import get_default_export_directory
from udemy_link_manager.ui.filter_proxy_model import LinkFilterProxyModel
from udemy_link_manager.ui.link_table_model import LinkTableModel
from udemy_link_manager.ui.preferences_dialog import PreferencesDialog
from udemy_link_manager.ui.scraper_dialog import ScraperRunnerDialog
from udemy_link_manager.ui.styles import DARK_THEME_QSS, LIGHT_THEME_QSS


class MainWindow(QMainWindow):
    """The central application window for Udemy Link Manager."""

    def __init__(
        self,
        db: Optional[TrackingDatabase] = None,
        launcher: Optional[BrowserLauncherInterface] = None,
        parent: Optional[QWidget] = None,
        recovered_sessions: int = 0,
        scraper_runner: Optional[ScraperRunner] = None,
        browser_discovery: Optional[BrowserDiscoveryService] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT)

        from udemy_link_manager.ui.analytics_models import AbandonedWorkerReaper
        AbandonedWorkerReaper.ensure_hooked()

        self.db = db or TrackingDatabase()
        self.browser_discovery = browser_discovery or BrowserDiscoveryService()
        self.preferences_manager = BrowserPreferenceManager(
            db=self.db,
            discovery_service=self.browser_discovery,
        )
        self.launcher = (
            launcher
            if launcher is not None
            else ConfiguredBrowserLauncher(
                preference_manager=self.preferences_manager,
                discovery_service=self.browser_discovery,
            )
        )
        self.loader = LinkLoader(self.db)
        self.batch_manager = BatchManager(self.db)

        self.is_dark_theme = True
        self.current_source_type = "permanent"
        self.current_custom_path: Optional[Path] = None
        self._active_worker_gen: int = 0
        self._analytics_dialog: Optional[AnalyticsDashboardDialog] = None
        self._scraper_dialog: Optional[ScraperRunnerDialog] = None
        self._last_close_blocked_reason: Optional[str] = None
        self._last_launch_error: Optional[str] = None
        self._provided_scraper_runner = scraper_runner

        self._init_models()
        self._init_ui()
        self._init_shortcuts()
        self._restore_saved_state()

        if recovered_sessions > 0:
            self.status_bar.showMessage(
                f"Ready (recovered {recovered_sessions} interrupted session{'s' if recovered_sessions != 1 else ''})",
                5000,
            )
        else:
            self.status_bar.showMessage("Ready", 3000)

    # -------------------------------------------------------------------------
    # Initialization
    # -------------------------------------------------------------------------

    def _init_models(self) -> None:
        self.table_model = LinkTableModel(self)
        self.proxy_model = LinkFilterProxyModel(self)
        self.proxy_model.setSourceModel(self.table_model)
        self._last_reload_error: Optional[str] = None
        self.source_watcher = ScraperFileWatcher(self)
        self.source_watcher.source_changed.connect(self._on_external_source_changed)
        self.source_watcher.source_unavailable.connect(self._on_external_source_unavailable)
        self.scraper_runner = self._provided_scraper_runner or ScraperRunner(self)
        self.scraper_runner.state_changed.connect(self._on_scraper_state_changed)
        self.scraper_runner.run_finished.connect(self._on_scraper_run_finished)

    def _init_ui(self) -> None:
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)

        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(16, 14, 16, 12)
        root_layout.setSpacing(12)

        # 1. Top Dashboard Widget
        self.dashboard = DashboardWidget(self)
        root_layout.addWidget(self.dashboard)

        # 2. Source Selection Toolbar
        source_bar = self._create_source_bar()
        root_layout.addWidget(source_bar)

        # 3. Batch Controls Bar
        batch_bar = self._create_batch_bar()
        root_layout.addWidget(batch_bar)

        # 4. Search, Filter & Actions Bar
        filter_bar = self._create_filter_bar()
        root_layout.addWidget(filter_bar)
        self._populate_filter_dropdowns()

        # 4b. Nonintrusive External File Change Banner (hidden unless source updates on disk)
        self.reload_banner = self._create_reload_banner()
        root_layout.addWidget(self.reload_banner)

        # 5. Virtualized Link Table
        self.table_view = QTableView(self)
        self.table_view.setModel(self.proxy_model)
        self.table_view.setSelectionBehavior(QTableView.SelectRows)
        self.table_view.setSelectionMode(QTableView.ExtendedSelection)
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setSortingEnabled(True)
        self.table_view.verticalHeader().setVisible(False)
        self.table_view.doubleClicked.connect(self._on_table_double_clicked)
        self.table_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table_view.customContextMenuRequested.connect(self._on_table_context_menu)

        header = self.table_view.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)  # #
        header.setSectionResizeMode(1, QHeaderView.Stretch)           # Course Name
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)  # Coupon Code
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)  # Status
        header.setSectionResizeMode(4, QHeaderView.Stretch)           # Original URL
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)  # Opened At
        header.setSectionResizeMode(6, QHeaderView.ResizeToContents)  # Notes / Error
        header.setSectionResizeMode(7, QHeaderView.ResizeToContents)  # ★ Favorite
        header.setSectionResizeMode(8, QHeaderView.ResizeToContents)  # Tags
        header.moveSection(7, 1)

        root_layout.addWidget(self.table_view, stretch=1)

        # 6. Status Bar
        self.status_bar = QStatusBar(self)
        self.setStatusBar(self.status_bar)

        self.status_permanent_label = QLabel("Ready")
        self.status_bar.addPermanentWidget(self.status_permanent_label)

        self.lbl_browser_preference = QLabel("Browser: System Default Browser")
        self.lbl_browser_preference.setToolTip("Currently configured browser for opening course links")
        self.status_bar.addPermanentWidget(self.lbl_browser_preference)

        self.btn_preferences = QPushButton("Preferences...")
        self.btn_preferences.setToolTip("Open Application Preferences & Browser Selection (Ctrl+,)")
        self.btn_preferences.clicked.connect(self.open_preferences)
        self.status_bar.addPermanentWidget(self.btn_preferences)

        self.btn_history = QPushButton("Session History")
        self.btn_history.clicked.connect(self._open_session_history)
        self.status_bar.addPermanentWidget(self.btn_history)

        self.btn_analytics = QPushButton("Analytics Dashboard")
        self.btn_analytics.setToolTip("Open Analytics Dashboard (Ctrl+Shift+A)")
        self.btn_analytics.clicked.connect(self._open_analytics_dashboard)
        self.status_bar.addPermanentWidget(self.btn_analytics)

        self.btn_theme_toggle = QPushButton("Theme")
        self.btn_theme_toggle.clicked.connect(self._toggle_theme)
        self.status_bar.addPermanentWidget(self.btn_theme_toggle)

    def _create_source_bar(self) -> QFrame:
        frame = QFrame(self)
        frame.setStyleSheet("background-color: #1a1c23; border: 1px solid #2d3139; border-radius: 8px; padding: 6px;")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(10)

        label_source = QLabel("Source:")
        label_source.setStyleSheet("font-weight: 600; color: #94a3b8;")

        self.combo_source = QComboBox(self)
        self.combo_source.addItem("Permanent Archive (udemy_links.txt)", "permanent")
        self.combo_source.addItem("Latest Run (latest_run_links.txt)", "latest_run")
        self.combo_source.addItem("Combined (Archive + Latest)", "combined")
        self.combo_source.addItem("Custom File...", "custom")
        self.combo_source.currentIndexChanged.connect(self._on_source_changed)

        self.lbl_source_path = QLabel()
        self.lbl_source_path.setStyleSheet("color: #64748b; font-size: 11px;")

        self.btn_browse = QPushButton("Browse...")
        self.btn_browse.clicked.connect(self._browse_custom_file)
        self.btn_browse.setVisible(False)

        self.btn_reload = QPushButton("Reload (Ctrl+R)")
        self.btn_reload.clicked.connect(lambda: self.reload_current_source(preserve_existing_on_error=True))

        self.btn_scraper = QPushButton("Run Scraper...")
        self.btn_scraper.setToolTip("Open the Desktop Scraper Runner to launch and monitor udemy_scraper")
        self.btn_scraper.clicked.connect(self.open_scraper_runner)

        self.btn_open_folder = QPushButton("Open Folder")
        self.btn_open_folder.clicked.connect(self._open_source_folder)

        self.btn_reset_history = QPushButton("Reset History...")
        self.btn_reset_history.setStyleSheet("color: #f87171;")
        self.btn_reset_history.clicked.connect(self._open_reset_history_dialog)

        self.lbl_last_loaded = QLabel("")
        self.lbl_last_loaded.setStyleSheet("color: #64748b; font-size: 11px;")

        layout.addWidget(label_source)
        layout.addWidget(self.combo_source)
        layout.addWidget(self.btn_browse)
        layout.addWidget(self.lbl_source_path, stretch=1)
        layout.addWidget(self.lbl_last_loaded)
        layout.addWidget(self.btn_reload)
        layout.addWidget(self.btn_scraper)
        layout.addWidget(self.btn_open_folder)
        layout.addWidget(self.btn_reset_history)

        return frame

    def _create_batch_bar(self) -> QFrame:
        frame = QFrame(self)
        frame.setStyleSheet("background-color: #1a1c23; border: 1px solid #2d3139; border-radius: 8px; padding: 6px;")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(10)

        # Batch size
        lbl_batch = QLabel("Batch Size:")
        lbl_batch.setStyleSheet("font-weight: 600; color: #94a3b8;")

        self.combo_batch_size = QComboBox(self)
        for opt in BATCH_SIZE_OPTIONS:
            self.combo_batch_size.addItem(f"{opt} links", opt)
        self.combo_batch_size.addItem("Custom...", "custom")
        self.combo_batch_size.addItem("Remaining Links", "remaining")
        self.combo_batch_size.setCurrentIndex(0)
        self.combo_batch_size.currentIndexChanged.connect(self._on_batch_size_changed)

        self.spin_custom_batch = QSpinBox(self)
        self.spin_custom_batch.setRange(1, 10000)
        self.spin_custom_batch.setValue(DEFAULT_BATCH_SIZE)
        self.spin_custom_batch.setVisible(False)
        self.spin_custom_batch.valueChanged.connect(self._update_primary_btn_text)

        # Delay
        lbl_delay = QLabel("Delay:")
        lbl_delay.setStyleSheet("font-weight: 600; color: #94a3b8;")

        self.combo_delay = QComboBox(self)
        for d in DELAY_OPTIONS:
            self.combo_delay.addItem(f"{d}s", d)
        self.combo_delay.addItem("Custom...", "custom")
        self.combo_delay.setCurrentIndex(1)  # Default 1.0s
        self.combo_delay.currentIndexChanged.connect(self._on_delay_changed)

        self.spin_custom_delay = QDoubleSpinBox(self)
        self.spin_custom_delay.setRange(0.1, 30.0)
        self.spin_custom_delay.setSingleStep(0.5)
        self.spin_custom_delay.setValue(DEFAULT_DELAY_SECONDS)
        self.spin_custom_delay.setVisible(False)

        # Action Buttons
        self.btn_open_next = QPushButton(f"Open Next Batch ({DEFAULT_BATCH_SIZE})")
        self.btn_open_next.setObjectName("primaryActionBtn")
        self.btn_open_next.clicked.connect(self.open_next_batch)

        self.btn_open_selected = QPushButton("Open Selected")
        self.btn_open_selected.clicked.connect(self.open_selected_links)

        self.btn_pause = QPushButton("Pause (Space)")
        self.btn_pause.setObjectName("pauseBtn")
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self.toggle_pause)

        self.btn_stop = QPushButton("Stop (Esc)")
        self.btn_stop.setObjectName("stopBtn")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_batch)

        # Batch Mini-Progress Bar
        self.batch_progress_bar = QProgressBar(self)
        self.batch_progress_bar.setObjectName("batchProgress")
        self.batch_progress_bar.setRange(0, 100)
        self.batch_progress_bar.setValue(0)
        self.batch_progress_bar.setTextVisible(True)
        self.batch_progress_bar.setFixedWidth(160)
        self.batch_progress_bar.setVisible(False)

        layout.addWidget(lbl_batch)
        layout.addWidget(self.combo_batch_size)
        layout.addWidget(self.spin_custom_batch)
        layout.addWidget(lbl_delay)
        layout.addWidget(self.combo_delay)
        layout.addWidget(self.spin_custom_delay)
        layout.addWidget(self.btn_open_next)
        layout.addWidget(self.btn_open_selected)
        layout.addWidget(self.btn_pause)
        layout.addWidget(self.btn_stop)
        layout.addWidget(self.batch_progress_bar)
        layout.addStretch()

        return frame

    def _create_filter_bar(self) -> QFrame:
        frame = QFrame(self)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # Search field
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("Search course name, coupon, tag, notes, or URL (Ctrl+F)...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search_changed)
        layout.addWidget(self.search_edit, stretch=2)

        # Quick Status Filters
        lbl_filter = QLabel("Filter:")
        lbl_filter.setStyleSheet("font-weight: 600; color: #94a3b8;")
        layout.addWidget(lbl_filter)

        self.btn_filter_all = QPushButton("All")
        self.btn_filter_all.setCheckable(True)
        self.btn_filter_all.setChecked(True)
        self.btn_filter_all.clicked.connect(lambda: self._set_filter(None))

        self.btn_filter_remaining = QPushButton("Remaining")
        self.btn_filter_remaining.setCheckable(True)
        self.btn_filter_remaining.clicked.connect(lambda: self._set_filter(LinkStatus.REMAINING))

        self.btn_filter_opened = QPushButton("Opened")
        self.btn_filter_opened.setCheckable(True)
        self.btn_filter_opened.clicked.connect(lambda: self._set_filter(LinkStatus.OPENED))

        self.btn_filter_favorites = QPushButton("★ Favorites")
        self.btn_filter_favorites.setCheckable(True)
        self.btn_filter_favorites.setStyleSheet("font-weight: 600; color: #fbbf24;")
        self.btn_filter_favorites.clicked.connect(self._on_favorite_filter_clicked)

        self.btn_filter_failed = QPushButton("Failed")
        self.btn_filter_failed.setCheckable(True)
        self.btn_filter_failed.clicked.connect(lambda: self._set_filter(LinkStatus.FAILED))

        self.btn_filter_skipped = QPushButton("Skipped")
        self.btn_filter_skipped.setCheckable(True)
        self.btn_filter_skipped.clicked.connect(lambda: self._set_filter(LinkStatus.SKIPPED))

        self.filter_buttons = [
            self.btn_filter_all,
            self.btn_filter_remaining,
            self.btn_filter_opened,
            self.btn_filter_favorites,
            self.btn_filter_failed,
            self.btn_filter_skipped,
        ]

        for btn in self.filter_buttons:
            layout.addWidget(btn)

        # Collection & Tag Filter Dropdowns
        self.combo_filter_collection = QComboBox(self)
        self.combo_filter_collection.setToolTip("Filter by Collection")
        self.combo_filter_collection.currentIndexChanged.connect(self._on_collection_filter_changed)
        layout.addWidget(self.combo_filter_collection)

        self.combo_filter_tag = QComboBox(self)
        self.combo_filter_tag.setToolTip("Filter by Tag")
        self.combo_filter_tag.currentIndexChanged.connect(self._on_tag_filter_changed)
        layout.addWidget(self.combo_filter_tag)

        # Actions
        self.btn_select_remaining = QPushButton("Select Remaining")
        self.btn_select_remaining.clicked.connect(self._select_all_remaining)

        self.btn_copy_selected = QPushButton("Copy URLs")
        self.btn_copy_selected.clicked.connect(self._copy_selected_urls)

        self.btn_skip_selected = QPushButton("Skip Selected")
        self.btn_skip_selected.clicked.connect(self._skip_selected_links)

        self.btn_unskip_selected = QPushButton("Unskip Selected")
        self.btn_unskip_selected.setToolTip("Remove skipped status from selected skipped links")
        self.btn_unskip_selected.clicked.connect(self._unskip_selected_links)

        self.btn_curate_coll = QPushButton("Collections...")
        self.btn_curate_coll.clicked.connect(self._open_collection_manager)

        self.btn_curate_tags = QPushButton("Tag...")
        self.btn_curate_tags.clicked.connect(self._open_tag_editor_for_selected)

        self.btn_export = QPushButton("Export...")
        self.btn_export.clicked.connect(self._open_export_dialog)

        layout.addWidget(self.btn_select_remaining)
        layout.addWidget(self.btn_copy_selected)
        layout.addWidget(self.btn_skip_selected)
        layout.addWidget(self.btn_unskip_selected)
        layout.addWidget(self.btn_curate_coll)
        layout.addWidget(self.btn_curate_tags)
        layout.addWidget(self.btn_export)

        return frame

    def _init_shortcuts(self) -> None:
        # Ctrl+O: Open custom file
        QShortcut(QKeySequence("Ctrl+O"), self, self._browse_custom_file)
        # Ctrl+F: Focus search
        QShortcut(QKeySequence("Ctrl+F"), self, lambda: self.search_edit.setFocus())
        # Ctrl+R: Reload
        QShortcut(QKeySequence("Ctrl+R"), self, lambda: self.reload_current_source(preserve_existing_on_error=True))
        # Space: Pause/Resume
        QShortcut(QKeySequence("Space"), self, self._on_space_pressed)
        # Esc: Stop
        QShortcut(QKeySequence("Esc"), self, self.stop_batch)
        # Ctrl+Shift+A: Analytics Dashboard Action & Shortcut
        self.action_analytics = QAction("Analytics Dashboard", self)
        self.action_analytics.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self.action_analytics.setStatusTip("Open Analytics Dashboard (Ctrl+Shift+A)")
        self.action_analytics.triggered.connect(self._open_analytics_dashboard)
        self.addAction(self.action_analytics)
        # Ctrl+,: Preferences Action & Shortcut
        self.action_preferences = QAction("Preferences...", self)
        self.action_preferences.setShortcut(QKeySequence("Ctrl+,"))
        self.action_preferences.setStatusTip("Open Application Preferences (Ctrl+,)")
        self.action_preferences.triggered.connect(self.open_preferences)
        self.addAction(self.action_preferences)

    # -------------------------------------------------------------------------
    # State Persistence ("Continue Where I Left Off")
    # -------------------------------------------------------------------------

    def _restore_saved_state(self) -> None:
        saved_source = self.db.get_setting("last_source_type", "permanent")
        saved_custom = self.db.get_setting("last_custom_path", "")
        saved_batch = self.db.get_setting("last_batch_size", str(DEFAULT_BATCH_SIZE))
        saved_delay = self.db.get_setting("last_delay_seconds", str(DEFAULT_DELAY_SECONDS))

        # Restore batch size
        idx = self.combo_batch_size.findData(int(saved_batch) if saved_batch.isdigit() else saved_batch)
        if idx >= 0:
            self.combo_batch_size.setCurrentIndex(idx)

        # Restore delay
        try:
            d_val = float(saved_delay)
            d_idx = self.combo_delay.findData(d_val)
            if d_idx >= 0:
                self.combo_delay.setCurrentIndex(d_idx)
        except Exception:
            pass

        # Restore source
        if saved_source == "custom" and saved_custom and Path(saved_custom).exists():
            self.current_custom_path = Path(saved_custom)
            s_idx = self.combo_source.findData("custom")
            if s_idx >= 0:
                self.combo_source.setCurrentIndex(s_idx)
        else:
            s_idx = self.combo_source.findData(saved_source)
            if s_idx >= 0:
                self.combo_source.setCurrentIndex(s_idx)

        self.preferences_manager.reload()
        self._update_browser_preference_indicator()
        self.reload_current_source(preserve_existing_on_error=False)

    def _save_current_state(self) -> None:
        self.db.set_setting("last_source_type", self.current_source_type)
        if self.current_custom_path:
            self.db.set_setting("last_custom_path", str(self.current_custom_path))
        self.db.set_setting("last_batch_size", str(self._get_effective_batch_size()))
        self.db.set_setting("last_delay_seconds", str(self._get_effective_delay()))

    def closeEvent(self, event) -> None:
        """Enforce safe shutdown policy: refuse close while scraper runs; otherwise clean up."""
        if hasattr(self, "scraper_runner") and self.scraper_runner.is_running():
            event.ignore()
            self._on_close_blocked_by_scraper()
            return

        if hasattr(self, "source_watcher"):
            for sig, slot in (
                (self.source_watcher.source_changed, self._on_external_source_changed),
                (self.source_watcher.source_unavailable, self._on_external_source_unavailable),
            ):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
            self.source_watcher.stop()
        if hasattr(self, "scraper_runner"):
            for sig, slot in (
                (self.scraper_runner.state_changed, self._on_scraper_state_changed),
                (self.scraper_runner.run_finished, self._on_scraper_run_finished),
            ):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
            self.scraper_runner.cleanup()
        self._save_current_state()
        if self._scraper_dialog is not None:
            try:
                self._scraper_dialog.close()
            except Exception:
                pass
            self._scraper_dialog = None
        if self._analytics_dialog is not None:
            try:
                self._analytics_dialog.close()
            except Exception:
                pass
            self._analytics_dialog = None

        if self.batch_manager.is_busy():
            worker = self.batch_manager.active_worker
            self.batch_manager.stop_batch()
            if worker is not None:
                if not worker.wait(2000):
                    from udemy_link_manager.ui.analytics_models import AbandonedWorkerReaper
                    AbandonedWorkerReaper.mark_abandoned(worker)
        event.accept()

    # -------------------------------------------------------------------------
    # Source Loading
    # -------------------------------------------------------------------------

    def _on_source_changed(self) -> None:
        src = self.combo_source.currentData()
        self.current_source_type = src
        self.btn_browse.setVisible(src == "custom")

        if src == "custom" and not self.current_custom_path:
            self._browse_custom_file()
            return

        self.reload_current_source(preserve_existing_on_error=False)

    def _browse_custom_file(self) -> None:
        start_dir = (
            str(PERMANENT_ARCHIVE_FILE.parent)
            if PERMANENT_ARCHIVE_FILE.parent.is_dir()
            else str(get_default_export_directory())
        )
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Udemy Links File",
            start_dir,
            "Text Files (*.txt);;All Files (*.*)",
        )
        if path_str:
            self.current_custom_path = Path(path_str)
            self.combo_source.setCurrentIndex(self.combo_source.findData("custom"))
            self.reload_current_source(preserve_existing_on_error=False)

    def _create_reload_banner(self) -> QFrame:
        """Create nonintrusive banner shown when external changes appear on disk."""
        frame = QFrame(self)
        frame.setObjectName("reloadBanner")
        frame.setProperty("errorState", False)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(10)

        self.lbl_reload_banner = QLabel("", frame)
        self.lbl_reload_banner.setWordWrap(True)
        self.lbl_reload_banner.setStyleSheet("font-weight: 500;")

        self.btn_banner_reload = QPushButton("Reload Now", frame)
        self.btn_banner_reload.setObjectName("bannerReloadBtn")
        self.btn_banner_reload.clicked.connect(self._on_banner_reload_clicked)

        self.btn_banner_dismiss = QPushButton("Dismiss", frame)
        self.btn_banner_dismiss.setObjectName("bannerDismissBtn")
        self.btn_banner_dismiss.clicked.connect(self._dismiss_reload_banner)

        layout.addWidget(self.lbl_reload_banner, stretch=1)
        layout.addWidget(self.btn_banner_reload)
        layout.addWidget(self.btn_banner_dismiss)
        frame.setVisible(False)
        return frame

    def _sync_source_watcher(self) -> None:
        """Watch only the authoritative URL input file(s) for the active source."""
        if not hasattr(self, "source_watcher"):
            return
        targets = resolve_authoritative_paths(self.current_source_type, self.current_custom_path)
        self.source_watcher.set_targets(targets, reset_baseline=True)

    def _set_banner_error_style(self, is_error: bool) -> None:
        self.reload_banner.setProperty("errorState", is_error)
        style = self.reload_banner.style()
        if style is not None:
            style.unpolish(self.reload_banner)
            style.polish(self.reload_banner)
        self.reload_banner.update()

    def _show_reload_error(self, message: str) -> None:
        """Keep existing data intact and surface a clear, non-blocking reload error."""
        self._last_reload_error = message
        self._set_banner_error_style(True)
        self.lbl_reload_banner.setText(f"Reload failed: {message} Existing links remain intact.")
        self.reload_banner.setVisible(True)
        self.status_bar.showMessage(f"Reload failed: {message}", 5000)

    def _on_external_source_changed(self, change_kind: str, changed_paths: List[str]) -> None:
        names = ", ".join(Path(p).name for p in changed_paths if p) or self.current_source_type
        if change_kind == "deleted":
            msg = (
                f"Source file removed or moved ({names}). "
                "Existing loaded links remain safe."
            )
        elif change_kind == "recreated":
            msg = f"Source file recreated ({names}) — reload to apply updated links."
        else:
            msg = f"New or changed links detected in {names} — reload to refresh list."

        self._last_reload_error = None
        self._set_banner_error_style(False)
        self.lbl_reload_banner.setText(msg)
        self.reload_banner.setVisible(True)
        self.status_bar.showMessage(msg, 4000)

    def _on_external_source_unavailable(self, path_str: str, reason: str) -> None:
        name = Path(path_str).name if path_str else self.current_source_type
        msg = f"Source file '{name}' temporarily unavailable ({reason}). Existing links preserved."
        self._last_reload_error = reason
        self._set_banner_error_style(True)
        self.lbl_reload_banner.setText(msg)
        self.reload_banner.setVisible(True)
        self.status_bar.showMessage(msg, 5000)

    def _dismiss_reload_banner(self) -> None:
        self._set_banner_error_style(False)
        self.reload_banner.setVisible(False)

    def _on_banner_reload_clicked(self) -> bool:
        return self.reload_current_source(preserve_existing_on_error=True)

    def _capture_selection_and_sort(self) -> tuple[set[str], Optional[str], int, Qt.SortOrder]:
        """Capture selected canonical URLs, current canonical URL, and sort state."""
        selected_urls: set[str] = set()
        current_url: Optional[str] = None

        sel_model = self.table_view.selectionModel() if hasattr(self, "table_view") else None
        if sel_model is not None:
            for p_idx in sel_model.selectedRows():
                src_idx = self.proxy_model.mapToSource(p_idx)
                if src_idx.isValid():
                    item = self.table_model.get_item(src_idx.row())
                    if item:
                        selected_urls.add(item.canonical_url)

            cur_p_idx = sel_model.currentIndex()
            if cur_p_idx.isValid():
                cur_src = self.proxy_model.mapToSource(cur_p_idx)
                if cur_src.isValid():
                    cur_item = self.table_model.get_item(cur_src.row())
                    if cur_item:
                        current_url = cur_item.canonical_url

        sort_col = self.proxy_model.sortColumn()
        sort_order = self.proxy_model.sortOrder()
        return selected_urls, current_url, sort_col, sort_order

    def _restore_selection_and_sort(
        self,
        selected_urls: set[str],
        current_url: Optional[str],
        sort_col: int,
        sort_order: Qt.SortOrder,
    ) -> None:
        """Restore active sort order and re-select surviving canonical URLs."""
        if sort_col >= 0 and self.table_view.isSortingEnabled():
            self.table_view.sortByColumn(sort_col, sort_order)

        if not selected_urls and not current_url:
            return

        sel_model = self.table_view.selectionModel()
        if sel_model is None:
            return

        sel_model.clearSelection()
        first_selected_proxy: Optional[QModelIndex] = None
        current_proxy: Optional[QModelIndex] = None

        for src_row, item in enumerate(self.table_model.get_items()):
            need_select = item.canonical_url in selected_urls
            need_current = current_url is not None and item.canonical_url == current_url
            if not need_select and not need_current:
                continue
            src_idx = self.table_model.index(src_row, 0)
            p_idx = self.proxy_model.mapFromSource(src_idx)
            if not p_idx.isValid():
                continue
            if need_select:
                sel_model.select(p_idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)
                if first_selected_proxy is None:
                    first_selected_proxy = p_idx
            if need_current and current_proxy is None:
                current_proxy = p_idx

        focus_idx = current_proxy or first_selected_proxy
        if focus_idx is not None:
            sel_model.setCurrentIndex(focus_idx, QItemSelectionModel.NoUpdate)

    def reload_current_source(self, preserve_existing_on_error: Optional[bool] = None) -> bool:
        """Reload the currently selected source without modifying any source files."""
        if preserve_existing_on_error is None:
            preserve_existing_on_error = len(self.table_model.get_items()) > 0

        if preserve_existing_on_error and self.batch_manager.is_busy():
            self._show_reload_error("Cannot reload while a batch opening run is active.")
            return False

        if preserve_existing_on_error and hasattr(self, "scraper_runner") and self.scraper_runner.is_running():
            self._show_reload_error("Cannot reload while the scraper is actively running.")
            return False

        src = self.current_source_type
        selected_urls, current_url, sort_col, sort_order = self._capture_selection_and_sort()

        if src == "permanent":
            path_display = str(PERMANENT_ARCHIVE_FILE)
        elif src == "latest_run":
            path_display = str(LATEST_RUN_FILE)
        elif src == "combined":
            path_display = f"{PERMANENT_ARCHIVE_FILE.name} + {LATEST_RUN_FILE.name}"
        elif src == "custom" and self.current_custom_path:
            path_display = str(self.current_custom_path)
        else:
            path_display = "No file selected"

        if preserve_existing_on_error:
            try:
                items, stats = self.loader.load_source_snapshot(src, self.current_custom_path)
            except SourceLoadError as exc:
                self._show_reload_error(str(exc))
                return False

            if self.batch_manager.stats.total_valid > 0 and stats.total_valid == 0 and stats.invalid > 0:
                self._show_reload_error(
                    f"No valid Udemy links found ({stats.invalid:,} invalid/incomplete lines)."
                )
                return False
        else:
            if src == "permanent":
                items, stats = self.loader.load_permanent_archive()
            elif src == "latest_run":
                items, stats = self.loader.load_latest_run()
            elif src == "combined":
                items, stats = self.loader.load_combined()
            elif src == "custom" and self.current_custom_path:
                items, stats = self.loader.load_from_path(
                    self.current_custom_path,
                    source_name=self.current_custom_path.name,
                )
            else:
                items, stats = [], DashboardStats()

        self.lbl_source_path.setText(f"File: {path_display}")
        self.lbl_source_path.setToolTip(path_display)

        now_str = datetime.now().strftime("%H:%M:%S")
        self.lbl_last_loaded.setText(f"Loaded: {now_str}")

        self.table_model.set_items(items)
        self.batch_manager.set_items(items, stats)
        self.dashboard.update_stats(stats)
        self._populate_filter_dropdowns()
        self._update_primary_btn_text()
        self._restore_selection_and_sort(selected_urls, current_url, sort_col, sort_order)

        self._last_reload_error = None
        self._dismiss_reload_banner()
        self._sync_source_watcher()

        self.status_permanent_label.setText(
            f"Source: {src.capitalize()} | Total: {stats.total_valid:,} | Remaining: {stats.remaining:,}"
        )
        if stats.invalid > 0:
            self.status_bar.showMessage(
                f"Loaded {len(items):,} items from {src} ({stats.invalid:,} invalid line(s) flagged).",
                4000,
            )
        else:
            self.status_bar.showMessage(f"Loaded {len(items):,} items from {src}.", 3000)
        return True

    def _open_source_folder(self) -> None:
        src = self.current_source_type
        folder: Path
        if src == "custom" and self.current_custom_path:
            folder = self.current_custom_path.parent
        else:
            folder = PERMANENT_ARCHIVE_FILE.parent

        if folder.exists():
            if sys.platform == "win32":
                os.startfile(folder)
            else:
                subprocess.run(["xdg-open", str(folder)])

    # -------------------------------------------------------------------------
    # Batch Sizing & Delay Calculations
    # -------------------------------------------------------------------------

    def _on_batch_size_changed(self) -> None:
        data = self.combo_batch_size.currentData()
        self.spin_custom_batch.setVisible(data == "custom")
        self._update_primary_btn_text()

    def _on_delay_changed(self) -> None:
        data = self.combo_delay.currentData()
        self.spin_custom_delay.setVisible(data == "custom")

    def _get_effective_batch_size(self) -> int:
        data = self.combo_batch_size.currentData()
        if data == "remaining":
            return len(self.batch_manager.get_eligible_remaining())
        elif data == "custom":
            return self.spin_custom_batch.value()
        elif isinstance(data, int):
            return data
        return DEFAULT_BATCH_SIZE

    def _get_effective_delay(self) -> float:
        data = self.combo_delay.currentData()
        if data == "custom":
            return self.spin_custom_delay.value()
        elif isinstance(data, (int, float)):
            return float(data)
        return DEFAULT_DELAY_SECONDS

    def _update_primary_btn_text(self) -> None:
        data = self.combo_batch_size.currentData()
        if data == "remaining":
            rem_count = len(self.batch_manager.get_eligible_remaining())
            self.btn_open_next.setText(f"Open All Remaining ({rem_count:,})")
        else:
            size = self._get_effective_batch_size()
            self.btn_open_next.setText(f"Open Next Batch ({size})")

    # -------------------------------------------------------------------------
    # Batch Execution
    # -------------------------------------------------------------------------

    def open_next_batch(self) -> None:
        """Launch the next batch of eligible links."""
        data = self.combo_batch_size.currentData()
        eligible = self.batch_manager.get_eligible_remaining()

        if not eligible:
            QMessageBox.information(
                self,
                "No Remaining Links",
                "All links in the selected source have already been opened or skipped!\n\n"
                "To reopen links, use 'Reset History...' or load a new source.",
            )
            return

        if data == "remaining":
            # Confirmation required when opening all remaining
            browser_label = (
                self.launcher.active_browser_label()
                if isinstance(self.launcher, ConfiguredBrowserLauncher)
                else None
            )
            dlg = ConfirmRemainingDialog(
                len(eligible),
                self._get_effective_delay(),
                self,
                browser_name=browser_label,
            )
            if dlg.exec() != ConfirmRemainingDialog.Accepted:
                return
            items_to_launch = eligible
        else:
            size = self._get_effective_batch_size()
            items_to_launch = eligible[:size]

        self._start_worker(items_to_launch)

    def open_selected_links(self) -> None:
        """Launch specifically selected links from the table."""
        selected_indexes = self.table_view.selectionModel().selectedRows()
        if not selected_indexes:
            QMessageBox.information(self, "No Selection", "Please select one or more links in the table to open.")
            return

        source_rows = [self.proxy_model.mapToSource(idx).row() for idx in selected_indexes]
        items = [self.table_model.get_item(r) for r in source_rows if self.table_model.get_item(r)]
        if not items:
            return

        self._start_worker(items)

    def _start_worker(self, items: List[LinkItem], event_type: EventType = EventType.INITIAL_BATCH) -> None:
        if self.batch_manager.is_busy():
            QMessageBox.warning(self, "Busy", "A batch operation is already in progress.")
            return

        if isinstance(self.launcher, ConfiguredBrowserLauncher):
            ready, reason = self.launcher.check_ready()
            if not ready:
                self._last_launch_error = reason
                self._update_browser_preference_indicator()
                self.status_bar.showMessage(reason, 7000)
                QMessageBox.warning(
                    self,
                    "Configured Browser Unavailable",
                    f"{reason}\n\n"
                    "No links were opened and tracking state was left unchanged.",
                )
                return

        self._last_launch_error = None
        delay = self._get_effective_delay()
        worker = self.batch_manager.start_batch(
            items=items,
            delay_seconds=delay,
            event_type=event_type,
            launcher=self.launcher,
        )
        self._active_worker_gen = getattr(worker, "worker_generation", 0)

        # Connect worker signals
        worker.link_launched.connect(self._on_worker_link_launched)
        worker.progress_updated.connect(self._on_worker_progress)
        worker.batch_completed.connect(self._on_worker_completed)
        worker.batch_paused.connect(self._on_worker_paused)
        worker.batch_resumed.connect(self._on_worker_resumed)
        worker.batch_stopped.connect(self._on_worker_stopped)
        worker.error_occurred.connect(self._on_worker_error)

        # Update UI controls
        self.btn_open_next.setEnabled(False)
        self.btn_open_selected.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_pause.setText("Pause (Space)")
        self.btn_stop.setEnabled(True)
        self.batch_progress_bar.setVisible(True)
        self.batch_progress_bar.setValue(0)
        self.batch_progress_bar.setFormat(f"0 / {len(items)} (0%)")

        self.status_bar.showMessage(f"Batch started: opening {len(items):,} links with {delay}s delay...")

    def toggle_pause(self) -> None:
        """Pause or resume the active worker."""
        worker = self.batch_manager.active_worker
        if not worker or not worker.isRunning():
            return

        if worker.is_paused():
            self.batch_manager.resume_batch()
        else:
            self.batch_manager.pause_batch()

    def stop_batch(self) -> None:
        """Stop the active worker immediately."""
        self.batch_manager.stop_batch()
        self.status_bar.showMessage("Stopping batch opening...")

    def _on_space_pressed(self) -> None:
        if self.batch_manager.is_busy():
            self.toggle_pause()

    # -------------------------------------------------------------------------
    # Worker Callbacks
    # -------------------------------------------------------------------------

    def _on_worker_link_launched(self, index: int, url: str, success: bool, message: str) -> None:
        sender = self.sender()
        if sender and getattr(sender, "worker_generation", None) != getattr(self, "_active_worker_gen", 0):
            return

        # Update model row
        # Find item by index
        for row, item in enumerate(self.table_model.get_items()):
            if item.index == index:
                new_status = LinkStatus.OPENED if success else LinkStatus.FAILED
                self.batch_manager.update_item_status(item, new_status, message if not success else None)
                self.table_model.notify_row_changed(row)
                break

        # Refresh dashboard stats
        self.dashboard.update_stats(self.batch_manager.stats)
        self._update_primary_btn_text()

        status_text = "Opened" if success else "FAILED"
        self.status_bar.showMessage(f"[{status_text}] {url[:70]}... - {message}")

    def _on_worker_progress(self, current: int, total: int, pct: float) -> None:
        sender = self.sender()
        if sender and getattr(sender, "worker_generation", None) != getattr(self, "_active_worker_gen", 0):
            return

        self.batch_progress_bar.setValue(int(pct))
        self.batch_progress_bar.setFormat(f"{current} / {total} ({pct:.0f}%)")

    def _on_worker_completed(self, launched: int, failed: int, status: str) -> None:
        sender = self.sender()
        if sender and getattr(sender, "worker_generation", None) != getattr(self, "_active_worker_gen", 0):
            return

        self._reset_worker_controls()
        msg = f"Batch finished: {launched:,} opened, {failed:,} failed (status: {status})."
        self.status_bar.showMessage(msg, 6000)

    def _on_worker_paused(self) -> None:
        sender = self.sender()
        if sender and getattr(sender, "worker_generation", None) != getattr(self, "_active_worker_gen", 0):
            return

        self.btn_pause.setText("Resume (Space)")
        self.status_bar.showMessage("Batch paused. Press Space or click Resume to continue.")

    def _on_worker_resumed(self) -> None:
        sender = self.sender()
        if sender and getattr(sender, "worker_generation", None) != getattr(self, "_active_worker_gen", 0):
            return

        self.btn_pause.setText("Pause (Space)")
        self.status_bar.showMessage("Batch resumed.")

    def _on_worker_stopped(self) -> None:
        sender = self.sender()
        if sender and getattr(sender, "worker_generation", None) != getattr(self, "_active_worker_gen", 0):
            return

        self._reset_worker_controls()
        self.status_bar.showMessage("Batch stopped by user.", 4000)

    def _on_worker_error(self, error: str) -> None:
        sender = self.sender()
        if sender and getattr(sender, "worker_generation", None) != getattr(self, "_active_worker_gen", 0):
            return

        self._reset_worker_controls()
        QMessageBox.critical(self, "Batch Error", f"Worker error occurred:\n{error}")

    def _reset_worker_controls(self) -> None:
        self.btn_open_next.setEnabled(True)
        self.btn_open_selected.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setText("Pause (Space)")
        self.btn_stop.setEnabled(False)
        self.batch_progress_bar.setVisible(False)
        self._update_primary_btn_text()

    # -------------------------------------------------------------------------
    # Filtering & Searching
    # -------------------------------------------------------------------------

    def _on_search_changed(self, text: str) -> None:
        self.proxy_model.set_search_text(text)

    def _on_favorite_filter_clicked(self) -> None:
        fav_active = self.btn_filter_favorites.isChecked()
        for btn in self.filter_buttons:
            if btn != self.btn_filter_favorites:
                btn.setChecked(False)
        if fav_active:
            self.proxy_model.set_status_filter(None)
            self.proxy_model.set_favorite_filter(True)
        else:
            self.btn_filter_all.setChecked(True)
            self.proxy_model.set_favorite_filter(False)

    def _set_filter(self, status: Optional[LinkStatus]) -> None:
        for btn in self.filter_buttons:
            btn.setChecked(False)

        self.proxy_model.set_favorite_filter(False)

        if status is None:
            self.btn_filter_all.setChecked(True)
        elif status == LinkStatus.REMAINING:
            self.btn_filter_remaining.setChecked(True)
        elif status == LinkStatus.OPENED:
            self.btn_filter_opened.setChecked(True)
        elif status == LinkStatus.FAILED:
            self.btn_filter_failed.setChecked(True)
        elif status == LinkStatus.SKIPPED:
            self.btn_filter_skipped.setChecked(True)

        self.proxy_model.set_status_filter(status)

    def _populate_filter_dropdowns(self) -> None:
        if not hasattr(self, "combo_filter_collection") or not hasattr(self, "combo_filter_tag"):
            return

        # 1. Collection Filter Dropdown
        curr_coll_data = self.combo_filter_collection.currentData()
        self.combo_filter_collection.blockSignals(True)
        self.combo_filter_collection.clear()
        self.combo_filter_collection.addItem("All Collections", None)
        try:
            collections = self.db.get_collections()
            for c in collections:
                self.combo_filter_collection.addItem(f"{c.name} ({c.item_count})", c.id)
        except Exception:
            pass
        self.combo_filter_collection.addItem("⚙ Manage Collections...", "manage")

        if curr_coll_data is not None and curr_coll_data != "manage":
            idx = self.combo_filter_collection.findData(curr_coll_data)
            if idx >= 0:
                self.combo_filter_collection.setCurrentIndex(idx)
        self.combo_filter_collection.blockSignals(False)

        # 2. Tag Filter Dropdown
        curr_tag_data = self.combo_filter_tag.currentData()
        self.combo_filter_tag.blockSignals(True)
        self.combo_filter_tag.clear()
        self.combo_filter_tag.addItem("All Tags", None)
        try:
            tags = self.db.get_all_distinct_tags()
            for tag, count in tags:
                self.combo_filter_tag.addItem(f"#{tag} ({count})", tag)
        except Exception:
            pass

        if curr_tag_data is not None:
            idx = self.combo_filter_tag.findData(curr_tag_data)
            if idx >= 0:
                self.combo_filter_tag.setCurrentIndex(idx)
        self.combo_filter_tag.blockSignals(False)

    def _on_collection_filter_changed(self) -> None:
        data = self.combo_filter_collection.currentData()
        if data == "manage":
            self.combo_filter_collection.blockSignals(True)
            self.combo_filter_collection.setCurrentIndex(0)
            self.combo_filter_collection.blockSignals(False)
            self.proxy_model.set_collection_filter(None)
            self._open_collection_manager()
            return

        if data is None:
            self.proxy_model.set_collection_filter(None)
        else:
            allowed_urls = self.db.get_collection_items(int(data))
            self.proxy_model.set_collection_filter(set(allowed_urls))

    def _on_tag_filter_changed(self) -> None:
        tag = self.combo_filter_tag.currentData()
        self.proxy_model.set_tag_filter(tag)

    def _select_all_remaining(self) -> None:
        """Select all visible remaining items in the table."""
        self._set_filter(LinkStatus.REMAINING)
        self.table_view.selectAll()

    def _copy_selected_urls(self) -> None:
        """Copy selected rows' original URLs to the system clipboard."""
        selected_indexes = self.table_view.selectionModel().selectedRows()
        if not selected_indexes:
            return

        urls = []
        for p_idx in selected_indexes:
            src_row = self.proxy_model.mapToSource(p_idx).row()
            item = self.table_model.get_item(src_row)
            if item:
                urls.append(item.original_url)

        if urls:
            clipboard = QApplication.clipboard()
            clipboard.setText("\n".join(urls))
            self.status_bar.showMessage(f"Copied {len(urls):,} URLs to clipboard.", 3000)

    def _skip_selected_links(self) -> None:
        """Mark selected rows as skipped in the tracking database."""
        selected_indexes = self.table_view.selectionModel().selectedRows()
        if not selected_indexes:
            return

        for p_idx in selected_indexes:
            src_row = self.proxy_model.mapToSource(p_idx).row()
            item = self.table_model.get_item(src_row)
            if item and item.status != LinkStatus.SKIPPED:
                self.db.record_skipped(item.canonical_url, item.original_url, item.source)
                self.batch_manager.update_item_status(item, LinkStatus.SKIPPED)
                self.table_model.notify_row_changed(src_row)

        self.dashboard.update_stats(self.batch_manager.stats)
        self._update_primary_btn_text()
        self.status_bar.showMessage(f"Marked {len(selected_indexes):,} links as skipped.", 3000)

    def _unskip_selected_links(self) -> int:
        """Remove skipped status from selected skipped links atomically."""
        selected_indexes = self.table_view.selectionModel().selectedRows()
        if not selected_indexes:
            self.status_bar.showMessage("No links selected to unskip.", 3000)
            return 0

        # Resolve source rows before notify_row_changed can re-sort or filter out rows.
        seen_rows = set()
        targets: list[tuple[int, LinkItem]] = []
        for p_idx in selected_indexes:
            src_idx = self.proxy_model.mapToSource(p_idx)
            if not src_idx.isValid():
                continue
            src_row = src_idx.row()
            if src_row in seen_rows:
                continue
            seen_rows.add(src_row)
            item = self.table_model.get_item(src_row)
            if item and item.status == LinkStatus.SKIPPED:
                targets.append((src_row, item))

        if not targets:
            self.status_bar.showMessage("No skipped links in selection to unskip.", 3000)
            return 0

        try:
            self.db.record_bulk_unskipped([item.canonical_url for _, item in targets])
        except Exception as exc:
            logger.error("Failed to bulk unskip links: %s", exc)
            self.status_bar.showMessage("Failed to unskip selected links.", 5000)
            QMessageBox.warning(
                self,
                "Bulk Unskip Failed",
                f"Could not update the tracking database:\n{exc}\n\nNo links were modified.",
            )
            return 0

        for src_row, item in targets:
            self.batch_manager.update_item_status(item, LinkStatus.REMAINING)
            self.table_model.notify_row_changed(src_row)

        self.dashboard.update_stats(self.batch_manager.stats)
        self._update_primary_btn_text()

        noun = "link" if len(targets) == 1 else "links"
        if len(seen_rows) > len(targets):
            ignored = len(seen_rows) - len(targets)
            self.status_bar.showMessage(
                f"Unskipped {len(targets):,} {noun} ({ignored:,} non-skipped unchanged).",
                4000,
            )
        else:
            self.status_bar.showMessage(
                f"Unskipped {len(targets):,} {noun} (returned to Remaining).",
                3000,
            )
        return len(targets)

    # -------------------------------------------------------------------------
    # Context Menu & Table Actions
    # -------------------------------------------------------------------------

    def _on_table_double_clicked(self, proxy_index: QModelIndex) -> None:
        src_row = self.proxy_model.mapToSource(proxy_index).row()
        item = self.table_model.get_item(src_row)
        if not item:
            return
        col = proxy_index.column()
        if col == 7:  # Favorite star
            self._toggle_favorite_for_item(item, src_row)
        elif col == 6:  # Notes / Error
            self._edit_notes_for_item(item, src_row)
        elif col == 8:  # Tags
            self._open_tag_editor_for_items([item], [src_row])
        else:
            self._start_worker([item])

    def _on_table_context_menu(self, pos) -> None:
        selected_indexes = self.table_view.selectionModel().selectedRows()
        if not selected_indexes:
            proxy_index = self.table_view.indexAt(pos)
            if not proxy_index.isValid():
                return
            selected_indexes = [proxy_index]

        source_rows = [self.proxy_model.mapToSource(p_idx).row() for p_idx in selected_indexes]
        items = [self.table_model.get_item(r) for r in source_rows if self.table_model.get_item(r)]
        if not items:
            return

        first_item = items[0]
        first_row = source_rows[0]
        is_single = len(items) == 1

        menu = QMenu(self)

        act_open = QAction(f"Open {'Course' if is_single else f'{len(items)} Courses'} in Browser", self)
        act_open.triggered.connect(lambda: self._start_worker(items))
        menu.addAction(act_open)

        menu.addSeparator()

        any_unfav = any(not it.is_favorite for it in items)
        fav_label = (
            f"★ Star {'Course' if is_single else 'Selected Courses'}"
            if any_unfav
            else f"☆ Remove Star from {'Course' if is_single else 'Selected Courses'}"
        )
        act_toggle_fav = QAction(fav_label, self)
        act_toggle_fav.triggered.connect(
            lambda: self._bulk_toggle_favorites(items, source_rows, target_state=any_unfav)
        )
        menu.addAction(act_toggle_fav)

        act_add_coll = QAction(f"Add {'Course' if is_single else f'{len(items)} Courses'} to Collection...", self)
        act_add_coll.triggered.connect(lambda: self._add_items_to_collection(items, source_rows))
        menu.addAction(act_add_coll)

        act_tags = QAction(f"Edit Tags ({len(items)} selected)...", self)
        act_tags.triggered.connect(lambda: self._open_tag_editor_for_items(items, source_rows))
        menu.addAction(act_tags)

        if is_single:
            act_notes = QAction("Edit Course Notes...", self)
            act_notes.triggered.connect(lambda: self._edit_notes_for_item(first_item, first_row))
            menu.addAction(act_notes)

            act_inspect = QAction("Inspect Course Details & History...", self)
            act_inspect.triggered.connect(lambda: self._open_course_details(first_item, first_row))
            menu.addAction(act_inspect)

        menu.addSeparator()

        act_copy_url = QAction("Copy URL" if is_single else "Copy Selected URLs", self)
        act_copy_url.triggered.connect(lambda: self._copy_specific_urls(items))
        menu.addAction(act_copy_url)

        if is_single:
            act_copy_name = QAction("Copy Course Name", self)
            act_copy_name.triggered.connect(lambda: QApplication.clipboard().setText(first_item.display_name))
            menu.addAction(act_copy_name)

        menu.addSeparator()

        if is_single:
            if first_item.status == LinkStatus.SKIPPED:
                act_unskip = QAction("Remove Skipped Status", self)
                act_unskip.triggered.connect(lambda: self._unskip_item(first_item, first_row))
                menu.addAction(act_unskip)
            else:
                act_skip = QAction("Mark as Skipped", self)
                act_skip.triggered.connect(lambda: self._skip_item(first_item, first_row))
                menu.addAction(act_skip)

            if first_item.status == LinkStatus.FAILED:
                act_retry = QAction("Retry Failed Link", self)
                act_retry.triggered.connect(lambda: self._start_worker([first_item]))
                menu.addAction(act_retry)
        else:
            act_bulk_skip = QAction(f"Mark {len(items)} Links as Skipped", self)
            act_bulk_skip.triggered.connect(self._skip_selected_links)
            menu.addAction(act_bulk_skip)

            skipped_count = sum(1 for item in items if item.status == LinkStatus.SKIPPED)
            if skipped_count > 0:
                act_bulk_unskip = QAction(f"Remove Skipped Status ({skipped_count})", self)
                act_bulk_unskip.triggered.connect(self._unskip_selected_links)
                menu.addAction(act_bulk_unskip)

        menu.exec(self.table_view.viewport().mapToGlobal(pos))

    def _toggle_favorite_for_item(self, item: LinkItem, src_row: int) -> None:
        new_fav = not item.is_favorite
        self.db.set_favorite(
            item.canonical_url,
            new_fav,
            original_url=item.original_url,
            source_file=item.source,
        )
        item.is_favorite = new_fav
        if new_fav:
            self.batch_manager.stats.favorites += 1
        else:
            self.batch_manager.stats.favorites = max(0, self.batch_manager.stats.favorites - 1)
        self.table_model.notify_row_changed(src_row)
        self.dashboard.update_stats(self.batch_manager.stats)
        msg = f"{'Starred' if new_fav else 'Unstarred'}: {item.display_name}"
        self.status_bar.showMessage(msg, 2500)

    def _bulk_toggle_favorites(
        self,
        items: List[LinkItem],
        source_rows: List[int],
        target_state: bool,
    ) -> None:
        canonical_urls = [it.canonical_url for it in items]
        url_map = {it.canonical_url: it.original_url for it in items}
        self.db.bulk_set_favorites(canonical_urls, target_state, url_map=url_map)

        diff = 0
        for it, r in zip(items, source_rows):
            if it.is_favorite != target_state:
                diff += 1 if target_state else -1
                it.is_favorite = target_state
                self.table_model.notify_row_changed(r)

        self.batch_manager.stats.favorites = max(0, self.batch_manager.stats.favorites + diff)
        self.dashboard.update_stats(self.batch_manager.stats)
        action_word = "Starred" if target_state else "Unstarred"
        self.status_bar.showMessage(f"{action_word} {len(items):,} courses.", 3000)

    def _add_items_to_collection(self, items: List[LinkItem], source_rows: List[int]) -> None:
        canonical_urls = [it.canonical_url for it in items]
        dlg = AddToCollectionDialog(self.db, canonical_urls, parent=self)
        if dlg.exec() == AddToCollectionDialog.Accepted:
            self._populate_filter_dropdowns()

    def _open_tag_editor_for_selected(self) -> None:
        selected_indexes = self.table_view.selectionModel().selectedRows()
        if not selected_indexes:
            QMessageBox.information(self, "No Selection", "Please select one or more courses in the table to tag.")
            return
        source_rows = [self.proxy_model.mapToSource(p).row() for p in selected_indexes]
        items = [self.table_model.get_item(r) for r in source_rows if self.table_model.get_item(r)]
        if items:
            self._open_tag_editor_for_items(items, source_rows)

    def _open_tag_editor_for_items(self, items: List[LinkItem], source_rows: List[int]) -> None:
        dlg = TagEditorDialog(self.db, items, parent=self)
        if dlg.exec() == TagEditorDialog.Accepted:
            for r in source_rows:
                self.table_model.notify_row_changed(r)
            self._populate_filter_dropdowns()

    def _edit_notes_for_item(self, item: LinkItem, src_row: int) -> None:
        dlg = CourseNotesDialog(self.db, item, parent=self)
        if dlg.exec() == CourseNotesDialog.Accepted:
            self.table_model.notify_row_changed(src_row)

    def _open_course_details(self, item: LinkItem, src_row: int) -> None:
        dlg = CourseDetailsDialog(self.db, item, parent=self)
        dlg.data_updated.connect(lambda: self._on_course_details_updated(item, src_row))
        dlg.exec()

    def _on_course_details_updated(self, item: LinkItem, src_row: int) -> None:
        self.table_model.notify_row_changed(src_row)
        fav_count = sum(1 for it in self.table_model.get_items() if it.is_favorite)
        self.batch_manager.stats.favorites = fav_count
        self.dashboard.update_stats(self.batch_manager.stats)
        self._populate_filter_dropdowns()

    def _open_collection_manager(self) -> None:
        dlg = CollectionManagerDialog(self.db, parent=self)
        dlg.collections_changed.connect(self._populate_filter_dropdowns)
        dlg.exec()
        self._populate_filter_dropdowns()

    def _copy_specific_urls(self, items: List[LinkItem]) -> None:
        urls = [it.original_url for it in items]
        if urls:
            QApplication.clipboard().setText("\n".join(urls))
            self.status_bar.showMessage(f"Copied {len(urls):,} URLs to clipboard.", 2500)

    def _skip_item(self, item: LinkItem, row: int) -> None:
        self.db.record_skipped(item.canonical_url, item.original_url, item.source)
        self.batch_manager.update_item_status(item, LinkStatus.SKIPPED)
        self.table_model.notify_row_changed(row)
        self.dashboard.update_stats(self.batch_manager.stats)
        self._update_primary_btn_text()

    def _unskip_item(self, item: LinkItem, row: int) -> None:
        self.db.record_unskipped(item.canonical_url)
        self.batch_manager.update_item_status(item, LinkStatus.REMAINING)
        self.table_model.notify_row_changed(row)
        self.dashboard.update_stats(self.batch_manager.stats)
        self._update_primary_btn_text()

    # -------------------------------------------------------------------------
    # Dialogs & Tools
    # -------------------------------------------------------------------------

    def _open_export_dialog(self) -> None:
        # Get visible filtered items
        filtered_items: List[LinkItem] = []
        for r in range(self.proxy_model.rowCount()):
            p_idx = self.proxy_model.index(r, 0)
            src_row = self.proxy_model.mapToSource(p_idx).row()
            it = self.table_model.get_item(src_row)
            if it:
                filtered_items.append(it)

        dlg = ExportDialog(self.table_model.get_items(), filtered_items, self)
        dlg.exec()

    def _open_reset_history_dialog(self) -> None:
        dlg = ResetHistoryDialog(self)
        if dlg.exec() == ResetHistoryDialog.Accepted:
            count = self.db.reset_history()
            self.reload_current_source()
            QMessageBox.information(
                self,
                "History Reset",
                f"Successfully reset opening history ({count:,} records cleared).\n"
                "Your permanent URL archive and scraper checkpoints remain intact.",
            )

    def _open_session_history(self) -> None:
        dlg = SessionHistoryDialog(
            db=self.db,
            batch_manager=self.batch_manager,
            launcher=self.launcher,
            parent=self,
        )
        dlg.reopen_batch_requested.connect(self._on_history_reopen_requested)
        dlg.exec()

    def _on_history_reopen_requested(self, items: List[LinkItem], event_type_str: str) -> None:
        if not items:
            return
        etype = EventType(event_type_str) if event_type_str in [e.value for e in EventType] else EventType.REOPEN_SESSION
        self._start_worker(items, event_type=etype)

    def _toggle_theme(self) -> None:
        app = QApplication.instance()
        if not app:
            return
        if self.is_dark_theme:
            app.setStyleSheet(LIGHT_THEME_QSS)
            self.is_dark_theme = False
            self.btn_theme_toggle.setText("Theme: Light")
        else:
            app.setStyleSheet(DARK_THEME_QSS)
            self.is_dark_theme = True
            self.btn_theme_toggle.setText("Theme: Dark")

    def open_preferences(self) -> int:
        """Open Application Preferences dialog and apply updates cleanly."""
        dlg = PreferencesDialog(
            preference_manager=self.preferences_manager,
            discovery_service=self.browser_discovery,
            parent=self,
        )
        dlg.preference_changed.connect(self._on_browser_preference_changed)
        return dlg.exec()

    def _on_browser_preference_changed(self, pref) -> None:
        self._last_launch_error = None
        self._update_browser_preference_indicator()
        self.status_bar.showMessage(
            f"Browser preference saved: {getattr(pref, 'display_name', 'System Default Browser')}",
            5000,
        )

    def _update_browser_preference_indicator(self) -> None:
        if not hasattr(self, "lbl_browser_preference"):
            return
        pref, info = self.preferences_manager.get_current_status()
        if pref.browser_id == "system_default":
            self.lbl_browser_preference.setText(f"Browser: {pref.display_name}")
            self.lbl_browser_preference.setStyleSheet("")
        elif info.available:
            self.lbl_browser_preference.setText(f"Browser: {pref.display_name}")
            self.lbl_browser_preference.setStyleSheet("")
        else:
            self.lbl_browser_preference.setText(f"Browser: {pref.display_name} (Unavailable)")
            self.lbl_browser_preference.setStyleSheet("color: #f59e0b; font-weight: 600;")

    def _open_analytics_dashboard(self) -> Optional[AnalyticsDashboardDialog]:
        """
        Open the Analytics & Insights Dashboard dialog.
        Re-activates existing instance if already visible, avoiding duplicates.
        """
        if self._analytics_dialog is not None:
            try:
                if self._analytics_dialog.isVisible():
                    self._analytics_dialog.raise_()
                    self._analytics_dialog.activateWindow()
                    return self._analytics_dialog
            except RuntimeError:
                self._analytics_dialog = None

        try:
            dlg = AnalyticsDashboardDialog(db_path=self.db.db_path, parent=self)
            self._analytics_dialog = dlg
            dlg.finished.connect(lambda res=0, d=dlg: self._on_analytics_dialog_finished(res, dialog=d))
            dlg.destroyed.connect(lambda *args, d=dlg: self._on_analytics_dialog_destroyed(*args, dialog=d))
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            return dlg
        except Exception as exc:
            logger.error("Failed to construct or launch AnalyticsDashboardDialog: %s", exc, exc_info=True)
            self._analytics_dialog = None
            QMessageBox.critical(
                self,
                "Analytics Dashboard Error",
                f"Failed to open Analytics Dashboard:\n{exc}",
            )
            self.status_bar.showMessage(f"Failed to open Analytics Dashboard: {exc}", 5000)
            return None

    def _on_analytics_dialog_finished(self, result: int = 0, dialog: Optional[AnalyticsDashboardDialog] = None) -> None:
        """Handle dialog close or finish, resetting the active reference if matching this dialog."""
        if dialog is None or self._analytics_dialog is dialog:
            self._analytics_dialog = None

    def _on_analytics_dialog_destroyed(self, *args, dialog: Optional[AnalyticsDashboardDialog] = None) -> None:
        """Handle dialog destruction, ensuring no stale Python reference remains if matching this dialog."""
        if dialog is None or self._analytics_dialog is dialog:
            self._analytics_dialog = None

    # -------------------------------------------------------------------------
    # Desktop Scraper Runner Integration (CAND-06)
    # -------------------------------------------------------------------------

    def open_scraper_runner(self) -> Optional[ScraperRunnerDialog]:
        """Open or focus the non-modal Desktop Scraper Runner dialog."""
        if self._scraper_dialog is not None:
            try:
                if self._scraper_dialog.isVisible():
                    self._scraper_dialog.raise_()
                    self._scraper_dialog.activateWindow()
                    self._scraper_dialog.refresh_from_runner()
                    return self._scraper_dialog
                self._scraper_dialog.close()
            except RuntimeError:
                pass
            self._scraper_dialog = None

        dlg = ScraperRunnerDialog(runner=self.scraper_runner, parent=self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._scraper_dialog = dlg
        dlg.finished.connect(lambda _res=0, d=dlg: self._on_scraper_dialog_closed(dialog=d))
        dlg.destroyed.connect(lambda *_args, d=dlg: self._on_scraper_dialog_closed(dialog=d))
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _on_scraper_dialog_closed(self, dialog: Optional[ScraperRunnerDialog] = None) -> None:
        if dialog is None or self._scraper_dialog is dialog:
            self._scraper_dialog = None

    def _on_scraper_state_changed(self, state_str: str) -> None:
        is_running = state_str in (ScraperState.STARTING.value, ScraperState.RUNNING.value, ScraperState.STOPPING.value)
        if hasattr(self, "btn_scraper"):
            self.btn_scraper.setText("Scraper: Running..." if is_running else "Run Scraper...")
        if hasattr(self, "source_watcher"):
            if is_running:
                self.source_watcher.set_notifications_deferred(True)

    def _on_scraper_run_finished(self, result: ScraperRunResult) -> None:
        if hasattr(self, "btn_scraper"):
            self.btn_scraper.setText("Run Scraper...")
        if hasattr(self, "source_watcher"):
            self.source_watcher.set_notifications_deferred(False)
        self.status_bar.showMessage(result.summary_message, 5000)

    def _on_close_blocked_by_scraper(self) -> None:
        msg = (
            "Cannot close Link Manager while the scraper is still running. "
            "Wait for completion so checkpoints and lock files close safely."
        )
        self._last_close_blocked_reason = msg
        self.status_bar.showMessage(msg, 6000)
        self.open_scraper_runner()
