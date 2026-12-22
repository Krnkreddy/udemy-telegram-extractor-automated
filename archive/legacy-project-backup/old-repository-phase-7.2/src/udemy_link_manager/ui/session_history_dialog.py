"""
udemy_link_manager/ui/session_history_dialog.py — Session History & Event Inspection UI
========================================================================================

Comprehensive Master-Detail dialog for inspecting batch opening sessions, viewing granular
URL-level launch events, filtering by session/event status, and triggering explicit reopening.
"""

from __future__ import annotations

import math
from typing import Any, List, Optional

from PySide6.QtCore import QItemSelection, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from udemy_link_manager.database.tracking_db import TrackingDatabase, get_date_range_bounds
from udemy_link_manager.models import BatchSession, EventType, LinkItem, UrlOpeningEvent
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.services.browser_service import BrowserLauncherInterface, create_configured_launcher
from udemy_link_manager.ui.session_models import EventTableModel, SessionTableModel


class SessionHistoryDialog(QDialog):
    """
    Master-detail interface for reviewing session history and inspecting URL events.

    Signals:
        reopen_batch_requested(list of LinkItem, str event_type):
            Emitted when user explicitly triggers a batch reopening from within history.
    """

    reopen_batch_requested = Signal(list, str)

    def __init__(
        self,
        db: TrackingDatabase,
        batch_manager: Optional[BatchManager] = None,
        launcher: Optional[BrowserLauncherInterface] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Session History & Event Inspection")
        self.resize(1100, 720)
        self.setMinimumSize(850, 550)

        self.db = db
        self.batch_manager = batch_manager or BatchManager(db=db)
        self.launcher = launcher or create_configured_launcher(db=self.db)

        # Session pagination state
        self._session_page: int = 1
        self._session_page_size: int = 20
        self._session_total_count: int = 0
        self._selected_session: Optional[BatchSession] = None

        # Event pagination state
        self._event_page: int = 1
        self._event_page_size: int = 50
        self._event_total_count: int = 0

        self._init_ui()
        self._load_sessions()

    # -------------------------------------------------------------------------
    # UI Setup
    # -------------------------------------------------------------------------

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        # Main vertical splitter dividing Sessions and Events
        splitter = QSplitter(Qt.Orientation.Vertical)

        # 1. Top Panel: Sessions Master View
        sessions_panel = self._build_sessions_panel()
        splitter.addWidget(sessions_panel)

        # 2. Bottom Panel: Events Detail View
        events_panel = self._build_events_panel()
        splitter.addWidget(events_panel)

        # Set splitter proportions: 45% sessions, 55% events
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 6)
        main_layout.addWidget(splitter)

        # Bottom dialog action bar (Close)
        bottom_bar = QHBoxLayout()
        bottom_bar.addStretch()
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btn_close.setMinimumWidth(90)
        bottom_bar.addWidget(btn_close)
        main_layout.addLayout(bottom_bar)

    def _build_sessions_panel(self) -> QWidget:
        panel = QFrame()
        panel.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Header and filter bar
        header_bar = QHBoxLayout()
        header_label = QLabel("Batch Opening Sessions")
        header_label.setStyleSheet("font-size: 14px; font-weight: 700; color: #f8fafc;")
        header_bar.addWidget(header_label)
        header_bar.addSpacing(16)

        # Session Type Filter
        header_bar.addWidget(QLabel("Type:"))
        self.combo_session_type = QComboBox()
        self.combo_session_type.addItem("All Types", "")
        self.combo_session_type.addItem("Initial Batch", "initial_batch")
        self.combo_session_type.addItem("Reopen Session", "reopen_session")
        self.combo_session_type.addItem("Reopen Selected", "reopen_selected")
        self.combo_session_type.addItem("Retry Failed", "retry_failed")
        self.combo_session_type.addItem("Reopen Recent", "reopen_recent")
        self.combo_session_type.currentIndexChanged.connect(self._on_session_filter_changed)
        header_bar.addWidget(self.combo_session_type)

        # Session Status Filter
        header_bar.addWidget(QLabel("Status:"))
        self.combo_session_status = QComboBox()
        self.combo_session_status.addItem("All Statuses", "")
        self.combo_session_status.addItem("Completed", "completed")
        self.combo_session_status.addItem("Stopped", "stopped")
        self.combo_session_status.addItem("Failed", "failed")
        self.combo_session_status.addItem("In Progress", "in_progress")
        self.combo_session_status.currentIndexChanged.connect(self._on_session_filter_changed)
        header_bar.addWidget(self.combo_session_status)

        # Date Range Filter
        header_bar.addWidget(QLabel("Date:"))
        self.combo_session_date = QComboBox()
        self.combo_session_date.addItem("All Time", "all")
        self.combo_session_date.addItem("Today", "today")
        self.combo_session_date.addItem("Yesterday", "yesterday")
        self.combo_session_date.addItem("Last 7 Days", "last_7_days")
        self.combo_session_date.currentIndexChanged.connect(self._on_session_filter_changed)
        header_bar.addWidget(self.combo_session_date)

        header_bar.addStretch()

        # Refresh button
        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(self._load_sessions)
        header_bar.addWidget(btn_refresh)
        layout.addLayout(header_bar)

        # Sessions Table
        self.session_model = SessionTableModel(self)
        self.session_table = QTableView()
        self.session_table.setModel(self.session_model)
        self.session_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.session_table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.session_table.setAlternatingRowColors(True)
        self.session_table.verticalHeader().setVisible(False)
        self.session_table.horizontalHeader().setStretchLastSection(True)
        self.session_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.session_table.selectionModel().selectionChanged.connect(self._on_session_selection_changed)
        layout.addWidget(self.session_table)

        # Sessions Pagination & Actions Bar
        actions_bar = QHBoxLayout()

        # Pagination controls
        self.btn_sess_prev = QPushButton("< Prev")
        self.btn_sess_prev.clicked.connect(self._on_session_prev)
        self.lbl_sess_page = QLabel("Page 1 of 1 (0 sessions)")
        self.btn_sess_next = QPushButton("Next >")
        self.btn_sess_next.clicked.connect(self._on_session_next)

        actions_bar.addWidget(self.btn_sess_prev)
        actions_bar.addWidget(self.lbl_sess_page)
        actions_bar.addWidget(self.btn_sess_next)
        actions_bar.addSpacing(20)

        # Action buttons
        self.btn_reopen_session = QPushButton("Reopen Selected Session")
        self.btn_reopen_session.setEnabled(False)
        self.btn_reopen_session.clicked.connect(self._on_reopen_selected_session)
        actions_bar.addWidget(self.btn_reopen_session)

        self.btn_retry_session_failed = QPushButton("Retry Failed in Session")
        self.btn_retry_session_failed.setEnabled(False)
        self.btn_retry_session_failed.clicked.connect(self._on_retry_session_failed)
        actions_bar.addWidget(self.btn_retry_session_failed)

        self.btn_reopen_last = QPushButton("Reopen Last Session")
        self.btn_reopen_last.clicked.connect(self._on_reopen_last_session)
        actions_bar.addWidget(self.btn_reopen_last)

        actions_bar.addStretch()
        layout.addLayout(actions_bar)

        return panel

    def _build_events_panel(self) -> QWidget:
        panel = QFrame()
        panel.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Header and filter bar
        header_bar = QHBoxLayout()
        self.lbl_events_title = QLabel("Session Events (Select a session above)")
        self.lbl_events_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #f8fafc;")
        header_bar.addWidget(self.lbl_events_title)
        header_bar.addSpacing(16)

        # URL Search
        header_bar.addWidget(QLabel("Search:"))
        self.txt_event_search = QLineEdit()
        self.txt_event_search.setPlaceholderText("Search URL or course...")
        self.txt_event_search.setClearButtonEnabled(True)
        self.txt_event_search.setFixedWidth(200)
        self.txt_event_search.textChanged.connect(self._on_event_filter_changed)
        header_bar.addWidget(self.txt_event_search)

        # Event Type Filter
        header_bar.addWidget(QLabel("Type:"))
        self.combo_event_type = QComboBox()
        self.combo_event_type.addItem("All Types", "")
        self.combo_event_type.addItem("Initial Batch", "initial_batch")
        self.combo_event_type.addItem("Reopen Session", "reopen_session")
        self.combo_event_type.addItem("Reopen Selected", "reopen_selected")
        self.combo_event_type.addItem("Retry Failed", "retry_failed")
        self.combo_event_type.addItem("Reopen Recent", "reopen_recent")
        self.combo_event_type.addItem("Legacy Summary", "legacy_summary")
        self.combo_event_type.currentIndexChanged.connect(self._on_event_filter_changed)
        header_bar.addWidget(self.combo_event_type)

        # Event Status Filter
        header_bar.addWidget(QLabel("Status:"))
        self.combo_event_status = QComboBox()
        self.combo_event_status.addItem("All Statuses", "")
        self.combo_event_status.addItem("Launch Requested", "launch_requested")
        self.combo_event_status.addItem("Launch Failed", "launch_failed")
        self.combo_event_status.addItem("Legacy Summary", "legacy_summary")
        self.combo_event_status.currentIndexChanged.connect(self._on_event_filter_changed)
        header_bar.addWidget(self.combo_event_status)

        header_bar.addStretch()

        btn_clear_event_filters = QPushButton("Reset Filters")
        btn_clear_event_filters.clicked.connect(self._reset_event_filters)
        header_bar.addWidget(btn_clear_event_filters)
        layout.addLayout(header_bar)

        # Events Table
        self.event_model = EventTableModel(self)
        self.event_table = QTableView()
        self.event_table.setModel(self.event_model)
        self.event_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.event_table.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self.event_table.setAlternatingRowColors(True)
        self.event_table.verticalHeader().setVisible(False)
        self.event_table.horizontalHeader().setStretchLastSection(True)
        self.event_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.event_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.event_table.customContextMenuRequested.connect(self._show_event_context_menu)
        self.event_table.selectionModel().selectionChanged.connect(self._on_event_selection_changed)
        layout.addWidget(self.event_table)

        # Events Pagination & Action Bar
        actions_bar = QHBoxLayout()

        # Pagination controls
        self.btn_evt_prev = QPushButton("< Prev")
        self.btn_evt_prev.clicked.connect(self._on_event_prev)
        self.lbl_evt_page = QLabel("Page 1 of 1 (0 events)")
        self.btn_evt_next = QPushButton("Next >")
        self.btn_evt_next.clicked.connect(self._on_event_next)

        actions_bar.addWidget(self.btn_evt_prev)
        actions_bar.addWidget(self.lbl_evt_page)
        actions_bar.addWidget(self.btn_evt_next)
        actions_bar.addSpacing(20)

        # Action buttons
        self.btn_copy_url = QPushButton("Copy Selected URL")
        self.btn_copy_url.setEnabled(False)
        self.btn_copy_url.clicked.connect(self._on_copy_selected_url)
        actions_bar.addWidget(self.btn_copy_url)

        self.btn_open_browser = QPushButton("Open in Browser")
        self.btn_open_browser.setEnabled(False)
        self.btn_open_browser.clicked.connect(self._on_open_selected_in_browser)
        actions_bar.addWidget(self.btn_open_browser)

        self.btn_reopen_selected_events = QPushButton("Reopen Selected in Batch")
        self.btn_reopen_selected_events.setEnabled(False)
        self.btn_reopen_selected_events.clicked.connect(self._on_reopen_selected_events)
        actions_bar.addWidget(self.btn_reopen_selected_events)

        actions_bar.addStretch()
        layout.addLayout(actions_bar)

        return panel

    # -------------------------------------------------------------------------
    # Sessions Loading & Pagination
    # -------------------------------------------------------------------------

    def _get_session_filter_values(self) -> tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
        stype = self.combo_session_type.currentData() or None
        sstatus = self.combo_session_status.currentData() or None
        drange = self.combo_session_date.currentData()

        start_date, end_date = None, None
        if drange and drange != "all":
            start_date, end_date = get_date_range_bounds(drange)

        return stype, sstatus, start_date, end_date

    def _load_sessions(self) -> None:
        stype, sstatus, start_date, end_date = self._get_session_filter_values()

        self._session_total_count = self.db.get_sessions_count(
            session_type=stype,
            status=sstatus,
            start_date=start_date,
            end_date=end_date,
        )

        total_pages = max(1, math.ceil(self._session_total_count / self._session_page_size))
        if self._session_page > total_pages:
            self._session_page = total_pages

        offset = (self._session_page - 1) * self._session_page_size
        sessions = self.db.get_all_sessions(
            limit=self._session_page_size,
            offset=offset,
            session_type=stype,
            status=sstatus,
            start_date=start_date,
            end_date=end_date,
        )

        self.session_model.set_sessions(sessions)

        # Update pagination UI
        self.lbl_sess_page.setText(
            f"Page {self._session_page} of {total_pages} ({self._session_total_count:,} sessions)"
        )
        self.btn_sess_prev.setEnabled(self._session_page > 1)
        self.btn_sess_next.setEnabled(self._session_page < total_pages)

        # Adjust column widths
        self.session_table.resizeColumnsToContents()

        # Re-apply selection or clear detail if selection was lost
        self._selected_session = None
        self.btn_reopen_session.setEnabled(False)
        self.btn_retry_session_failed.setEnabled(False)
        self._load_events()

    def _on_session_filter_changed(self) -> None:
        self._session_page = 1
        self._load_sessions()

    def _on_session_prev(self) -> None:
        if self._session_page > 1:
            self._session_page -= 1
            self._load_sessions()

    def _on_session_next(self) -> None:
        total_pages = max(1, math.ceil(self._session_total_count / self._session_page_size))
        if self._session_page < total_pages:
            self._session_page += 1
            self._load_sessions()

    def _on_session_selection_changed(self, selected: QItemSelection, deselected: QItemSelection) -> None:
        indexes = self.session_table.selectionModel().selectedRows()
        if indexes:
            row = indexes[0].row()
            self._selected_session = self.session_model.get_session(row)
        else:
            self._selected_session = None

        has_session = self._selected_session is not None
        self.btn_reopen_session.setEnabled(has_session)
        self.btn_retry_session_failed.setEnabled(has_session and bool(self._selected_session.total_failed > 0))

        # Reset event page and load events for the selected session
        self._event_page = 1
        self._load_events()

    # -------------------------------------------------------------------------
    # Events Loading & Pagination
    # -------------------------------------------------------------------------

    def _get_event_filter_values(self) -> tuple[Optional[int], Optional[str], Optional[str], Optional[str]]:
        session_id = self._selected_session.session_id if self._selected_session else None
        etype = self.combo_event_type.currentData() or None
        estatus = self.combo_event_status.currentData() or None
        query = self.txt_event_search.text().strip() or None
        return session_id, etype, estatus, query

    def _load_events(self) -> None:
        session_id, etype, estatus, query = self._get_event_filter_values()

        if session_id is None:
            self.lbl_events_title.setText("Session Events (Select a session above)")
            self.event_model.set_events([])
            self.lbl_evt_page.setText("Page 1 of 1 (0 events)")
            self.btn_evt_prev.setEnabled(False)
            self.btn_evt_next.setEnabled(False)
            self.btn_copy_url.setEnabled(False)
            self.btn_open_browser.setEnabled(False)
            self.btn_reopen_selected_events.setEnabled(False)
            return

        self._event_total_count = self.db.get_events_count(
            session_id=session_id,
            event_type=etype,
            status=estatus,
            search_query=query,
        )

        total_pages = max(1, math.ceil(self._event_total_count / self._event_page_size))
        if self._event_page > total_pages:
            self._event_page = total_pages

        offset = (self._event_page - 1) * self._event_page_size
        events = self.db.get_opening_events(
            session_id=session_id,
            event_type=etype,
            status=estatus,
            search_query=query,
            limit=self._event_page_size,
            offset=offset,
        )

        self.event_model.set_events(events)

        sess_desc = f"Session #{session_id} ({self._selected_session.session_type})" if self._selected_session else f"Session #{session_id}"
        self.lbl_events_title.setText(f"{sess_desc} Events ({self._event_total_count:,} total)")

        self.lbl_evt_page.setText(
            f"Page {self._event_page} of {total_pages} ({self._event_total_count:,} events)"
        )
        self.btn_evt_prev.setEnabled(self._event_page > 1)
        self.btn_evt_next.setEnabled(self._event_page < total_pages)

        self.event_table.resizeColumnsToContents()
        self._on_event_selection_changed()

    def _on_event_filter_changed(self) -> None:
        self._event_page = 1
        self._load_events()

    def _reset_event_filters(self) -> None:
        self.txt_event_search.clear()
        self.combo_event_type.setCurrentIndex(0)
        self.combo_event_status.setCurrentIndex(0)
        self._event_page = 1
        self._load_events()

    def _on_event_prev(self) -> None:
        if self._event_page > 1:
            self._event_page -= 1
            self._load_events()

    def _on_event_next(self) -> None:
        total_pages = max(1, math.ceil(self._event_total_count / self._event_page_size))
        if self._event_page < total_pages:
            self._event_page += 1
            self._load_events()

    def _on_event_selection_changed(self) -> None:
        selected_rows = [idx.row() for idx in self.event_table.selectionModel().selectedRows()]
        has_sel = len(selected_rows) > 0
        self.btn_copy_url.setEnabled(has_sel)
        self.btn_open_browser.setEnabled(has_sel)
        self.btn_reopen_selected_events.setEnabled(has_sel)

    # -------------------------------------------------------------------------
    # Context Menu & Event Actions
    # -------------------------------------------------------------------------

    def _show_event_context_menu(self, pos) -> None:
        selected_rows = [idx.row() for idx in self.event_table.selectionModel().selectedRows()]
        if not selected_rows:
            return

        menu = QMenu(self)
        act_copy_orig = menu.addAction("Copy Original URL")
        act_copy_canon = menu.addAction("Copy Canonical URL")
        menu.addSeparator()
        act_open_browser = menu.addAction("Open Selected in Browser")
        act_reopen_batch = menu.addAction("Reopen Selected in Batch")

        chosen = menu.exec(self.event_table.viewport().mapToGlobal(pos))
        if chosen == act_copy_orig:
            self._on_copy_selected_url()
        elif chosen == act_copy_canon:
            self._on_copy_canonical_url()
        elif chosen == act_open_browser:
            self._on_open_selected_in_browser()
        elif chosen == act_reopen_batch:
            self._on_reopen_selected_events()

    def _on_copy_selected_url(self) -> None:
        selected_rows = [idx.row() for idx in self.event_table.selectionModel().selectedRows()]
        if not selected_rows:
            return
        events = self.event_model.get_selected_events(selected_rows)
        urls = [e.original_url for e in events]
        text = "\n".join(urls)
        QApplication.clipboard().setText(text)

    def _on_copy_canonical_url(self) -> None:
        selected_rows = [idx.row() for idx in self.event_table.selectionModel().selectedRows()]
        if not selected_rows:
            return
        events = self.event_model.get_selected_events(selected_rows)
        urls = [e.canonical_url for e in events]
        text = "\n".join(urls)
        QApplication.clipboard().setText(text)

    def _on_open_selected_in_browser(self) -> None:
        """Explicit single or multi-URL launch directly via launcher."""
        selected_rows = [idx.row() for idx in self.event_table.selectionModel().selectedRows()]
        if not selected_rows:
            return

        events = self.event_model.get_selected_events(selected_rows)
        count = len(events)

        if count > 5:
            reply = QMessageBox.question(
                self,
                "Confirm Multiple Links",
                f"You have selected {count} links to open directly in your browser.\n"
                "Are you sure you want to launch them?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        for ev in events:
            success, msg = self.launcher.launch(ev.original_url)
            if not success:
                QMessageBox.warning(self, "Launch Failed", f"Could not open:\n{ev.original_url}\n\nError: {msg}")

    # -------------------------------------------------------------------------
    # Reopening Actions (Reusing BatchManager)
    # -------------------------------------------------------------------------

    def _on_reopen_selected_session(self) -> None:
        if not self._selected_session:
            return

        sess = self._selected_session
        items = self.batch_manager.get_session_items(sess.session_id)
        if not items:
            QMessageBox.information(self, "No Links Found", f"No launch records found for Session #{sess.session_id}.")
            return

        reply = QMessageBox.question(
            self,
            "Confirm Reopen Session",
            f"Launch batch reopening for all {len(items):,} links from Session #{sess.session_id}?\n\n"
            f"Original Session: {sess.started_at[:19]} ({sess.session_type})",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.reopen_batch_requested.emit(items, EventType.REOPEN_SESSION.value)
            self.accept()

    def _on_retry_session_failed(self) -> None:
        if not self._selected_session:
            return

        sess = self._selected_session
        failed_items = self.batch_manager.get_session_failed_items(sess.session_id)
        if not failed_items:
            QMessageBox.information(
                self,
                "No Failed Links",
                f"There are no recorded failures for Session #{sess.session_id}.",
            )
            return

        reply = QMessageBox.question(
            self,
            "Confirm Retry Failed Links",
            f"Retry launching the {len(failed_items):,} failed link(s) from Session #{sess.session_id}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.reopen_batch_requested.emit(failed_items, EventType.RETRY_FAILED.value)
            self.accept()

    def _on_reopen_last_session(self) -> None:
        items = self.batch_manager.get_last_session_items()
        if not items:
            QMessageBox.information(self, "No Completed Sessions", "No completed or stopped session found to reopen.")
            return

        last_sess = self.db.get_last_completed_or_stopped_session()
        sid_str = f" #{last_sess.session_id}" if last_sess else ""
        reply = QMessageBox.question(
            self,
            "Confirm Reopen Last Session",
            f"Launch batch reopening for all {len(items):,} links from the last session{sid_str}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.reopen_batch_requested.emit(items, EventType.REOPEN_SESSION.value)
            self.accept()

    def _on_reopen_selected_events(self) -> None:
        selected_rows = [idx.row() for idx in self.event_table.selectionModel().selectedRows()]
        if not selected_rows:
            return

        events = self.event_model.get_selected_events(selected_rows)
        items = self.batch_manager.get_items_for_events(events)
        if not items:
            return

        reply = QMessageBox.question(
            self,
            "Confirm Reopening Selected Links",
            f"Launch batch reopening for the {len(items):,} selected course link(s)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.reopen_batch_requested.emit(items, EventType.REOPEN_SELECTED.value)
            self.accept()
