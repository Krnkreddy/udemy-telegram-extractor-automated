"""
udemy_link_manager/ui/preferences_dialog.py — Application Preferences Dialog
=============================================================================

Provides a clean dialog for configuring Link Manager's URL opening browser
(System Default Browser or safely discovered installed browsers). Displays
current availability cleanly, surfaces warnings when a selected browser is
unavailable, and provides an explicit return to System Default Browser without
silent fallback.
"""

from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from udemy_link_manager.services.browser_service import (
    BrowserDiscoveryService,
    BrowserInfo,
    SYSTEM_DEFAULT_BROWSER_ID,
    SYSTEM_DEFAULT_DISPLAY_NAME,
    get_browser_display_name,
)
from udemy_link_manager.services.preferences_service import BrowserPreferenceManager


class PreferencesDialog(QDialog):
    """Modal Preferences dialog focused on browser selection."""

    preference_changed = Signal(object)

    def __init__(
        self,
        preference_manager: BrowserPreferenceManager,
        discovery_service: Optional[BrowserDiscoveryService] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.preference_manager = preference_manager
        self.discovery_service = discovery_service or preference_manager.discovery_service
        self._discovered_map: Dict[str, BrowserInfo] = {}

        self.setWindowTitle("Application Preferences")
        self.setMinimumWidth(540)

        self._init_ui()
        self._populate_initial_state()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 20, 20, 20)

        header = QLabel("Application Preferences")
        header.setStyleSheet("font-size: 16px; font-weight: 700;")
        layout.addWidget(header)

        subtitle = QLabel(
            "Choose which web browser Link Manager uses when opening Udemy course URLs."
        )
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        # Warning banner (shown when saved browser is missing or load recovered)
        self.warning_banner = QFrame(self)
        self.warning_banner.setObjectName("metricCard")
        self.warning_banner.setStyleSheet(
            "QFrame { border: 1px solid #d97706; border-radius: 6px; padding: 8px; }"
        )
        warn_layout = QHBoxLayout(self.warning_banner)
        warn_layout.setContentsMargins(10, 8, 10, 8)
        self.lbl_warning = QLabel("", self.warning_banner)
        self.lbl_warning.setWordWrap(True)
        self.lbl_warning.setStyleSheet("color: #f59e0b; font-weight: 600;")
        warn_layout.addWidget(self.lbl_warning, stretch=1)
        self.warning_banner.setVisible(False)
        layout.addWidget(self.warning_banner)

        # Browser selection card
        card = QFrame(self)
        card.setObjectName("metricCard")
        card_layout = QVBoxLayout(card)
        card_layout.setSpacing(10)

        selector_row = QHBoxLayout()
        lbl_browser = QLabel("Browser:", card)
        lbl_browser.setStyleSheet("font-weight: 600;")

        self.combo_browser = QComboBox(card)
        self.combo_browser.setMinimumWidth(260)
        self.combo_browser.currentIndexChanged.connect(self._on_selection_changed)

        self.btn_refresh = QPushButton("Refresh", card)
        self.btn_refresh.setToolTip("Re-scan available browsers cleanly (read-only)")
        self.btn_refresh.clicked.connect(lambda: self.refresh_browsers(preserve_selection=True))

        selector_row.addWidget(lbl_browser)
        selector_row.addWidget(self.combo_browser, stretch=1)
        selector_row.addWidget(self.btn_refresh)
        card_layout.addLayout(selector_row)

        details_form = QFormLayout()
        details_form.setSpacing(6)

        self.lbl_saved_preference = QLabel("", card)
        self.lbl_browser_status = QLabel("", card)
        self.lbl_browser_path = QLabel("", card)
        self.lbl_browser_path.setWordWrap(True)

        details_form.addRow("Saved Selection:", self.lbl_saved_preference)
        details_form.addRow("Availability:", self.lbl_browser_status)
        details_form.addRow("Executable / Mode:", self.lbl_browser_path)
        card_layout.addLayout(details_form)

        layout.addWidget(card)

        self.lbl_privacy_note = QLabel(
            "Link Manager stores only your browser choice locally and never accesses or saves "
            "browser profiles, cookies, credentials, passwords, or browsing history."
        )
        self.lbl_privacy_note.setWordWrap(True)
        self.lbl_privacy_note.setStyleSheet("color: #94a3b8; font-size: 11px;")
        layout.addWidget(self.lbl_privacy_note)

        # Action bar
        btn_row = QHBoxLayout()
        self.btn_reset_default = QPushButton("Use System Default Browser", self)
        self.btn_reset_default.setToolTip("Select System Default Browser and clear missing-browser errors")
        self.btn_reset_default.clicked.connect(self._on_use_system_default)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_apply = QPushButton("Apply", self)
        self.btn_apply.clicked.connect(self._on_apply)

        self.btn_save = QPushButton("Save", self)
        self.btn_save.setObjectName("primaryActionBtn")
        self.btn_save.clicked.connect(self._on_save)

        btn_row.addWidget(self.btn_reset_default)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_apply)
        btn_row.addWidget(self.btn_save)
        layout.addLayout(btn_row)

    def _populate_initial_state(self) -> None:
        saved_pref = self.preference_manager.get_current_preference()
        self.refresh_browsers(preserve_selection=False, target_browser_id=saved_pref.browser_id)
        self._update_status_views()

    def refresh_browsers(
        self,
        preserve_selection: bool = True,
        target_browser_id: Optional[str] = None,
    ) -> None:
        """Populate browser list via read-only discovery without launching browsers."""
        desired_id = target_browser_id
        if desired_id is None:
            if preserve_selection and self.combo_browser.count() > 0:
                desired_id = self.combo_browser.currentData()
            else:
                desired_id = self.preference_manager.get_current_preference().browser_id

        discovered = self.discovery_service.discover_browsers(include_unavailable=False)
        self._discovered_map = {entry.browser_id: entry for entry in discovered}

        self.combo_browser.blockSignals(True)
        try:
            self.combo_browser.clear()
            for entry in discovered:
                self.combo_browser.addItem(entry.display_name, entry.browser_id)

            saved_pref = self.preference_manager.get_current_preference()
            for extra_id in (saved_pref.browser_id, desired_id):
                if extra_id and extra_id != SYSTEM_DEFAULT_BROWSER_ID and extra_id not in self._discovered_map:
                    unavail_info = BrowserInfo(
                        browser_id=extra_id,
                        display_name=get_browser_display_name(extra_id),
                        executable_path=None,
                        available=False,
                        discovery_source="unavailable",
                    )
                    self._discovered_map[extra_id] = unavail_info
                    self.combo_browser.addItem(
                        f"{unavail_info.display_name} (Unavailable)",
                        extra_id,
                    )

            idx = self.combo_browser.findData(desired_id)
            if idx < 0:
                idx = self.combo_browser.findData(SYSTEM_DEFAULT_BROWSER_ID)
            if idx >= 0:
                self.combo_browser.setCurrentIndex(idx)
        finally:
            self.combo_browser.blockSignals(False)

        self._update_status_views()

    def _on_selection_changed(self, _index: int) -> None:
        self._update_status_views()

    def _update_status_views(self) -> None:
        saved_pref = self.preference_manager.get_current_preference()
        self.lbl_saved_preference.setText(saved_pref.display_name)

        selected_id = self.combo_browser.currentData() or SYSTEM_DEFAULT_BROWSER_ID
        info = self._discovered_map.get(selected_id)
        if info is None:
            info = self.discovery_service.resolve_browser(selected_id)

        if info.browser_id == SYSTEM_DEFAULT_BROWSER_ID:
            self.lbl_browser_status.setText("Available (Operating System Default)")
            self.lbl_browser_status.setStyleSheet("color: #22c55e; font-weight: 600;")
            self.lbl_browser_path.setText(f"Uses {SYSTEM_DEFAULT_DISPLAY_NAME} handler")
        elif info.available and info.executable_path is not None:
            self.lbl_browser_status.setText("Available")
            self.lbl_browser_status.setStyleSheet("color: #22c55e; font-weight: 600;")
            self.lbl_browser_path.setText(str(info.executable_path))
        else:
            self.lbl_browser_status.setText("Unavailable")
            self.lbl_browser_status.setStyleSheet("color: #f59e0b; font-weight: 700;")
            self.lbl_browser_path.setText("Browser executable was not detected on this system.")

        # Surface warning banner clearly if saved preference is missing OR selected item is unavailable OR settings recovered
        saved_info = self._discovered_map.get(saved_pref.browser_id) or self.discovery_service.resolve_browser(
            saved_pref.browser_id
        )
        warnings = []
        if not info.available and info.browser_id != SYSTEM_DEFAULT_BROWSER_ID:
            warnings.append(
                f"Selected browser '{info.display_name}' is unavailable. "
                "Link Manager will NOT silently fall back to another browser. "
                "Choose an available browser or click 'Use System Default Browser'."
            )
        elif not saved_info.available and saved_pref.browser_id != SYSTEM_DEFAULT_BROWSER_ID:
            warnings.append(
                f"Saved browser '{saved_pref.display_name}' is currently unavailable."
            )
        if self.preference_manager.last_load_warning:
            warnings.append(self.preference_manager.last_load_warning)

        if warnings:
            self.lbl_warning.setText(" ".join(warnings))
            self.warning_banner.setVisible(True)
        else:
            self.lbl_warning.setText("")
            self.warning_banner.setVisible(False)

    def _on_use_system_default(self) -> None:
        idx = self.combo_browser.findData(SYSTEM_DEFAULT_BROWSER_ID)
        if idx >= 0:
            self.combo_browser.setCurrentIndex(idx)
            self._update_status_views()

    def _persist_selected_browser(self) -> bool:
        selected_id = self.combo_browser.currentData() or SYSTEM_DEFAULT_BROWSER_ID
        ok, message = self.preference_manager.save_preference(selected_id)
        if not ok:
            QMessageBox.warning(
                self,
                "Preferences Save Failed",
                f"Could not save browser preference.\n\n{message}",
            )
            return False

        self._update_status_views()
        self.preference_changed.emit(self.preference_manager.get_current_preference())
        return True

    def _on_apply(self) -> None:
        self._persist_selected_browser()

    def _on_save(self) -> None:
        if self._persist_selected_browser():
            self.accept()
