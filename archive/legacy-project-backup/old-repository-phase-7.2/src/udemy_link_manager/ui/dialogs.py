"""
udemy_link_manager/ui/dialogs.py — Application dialogs
======================================================

Confirmation, export, and session history dialogs.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import LinkItem, LinkStatus
from udemy_link_manager.services.export_service import ExportService
from udemy_link_manager.ui.export_helpers import default_export_file_path


class ConfirmRemainingDialog(QDialog):
    """Confirmation before launching all remaining links."""

    def __init__(
        self,
        remaining_count: int,
        delay_seconds: float,
        parent: QWidget | None = None,
        browser_name: Optional[str] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Confirm Opening Remaining Links")
        self.setMinimumWidth(450)
        self._browser_name = browser_name
        self._init_ui(remaining_count, delay_seconds)

    def _init_ui(self, count: int, delay: float) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(20, 20, 20, 20)

        header = QLabel(f"Launch All {count:,} Remaining Links?")
        header.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc;")

        browser_desc = (
            f"<b>{html.escape(self._browser_name)}</b>"
            if self._browser_name
            else "your default browser"
        )
        explanation = QLabel(
            f"You are about to launch <b>{count:,}</b> links into {browser_desc}.<br><br>"
            f"• Links will open progressively with a <b>{delay}s delay</b> between tabs.<br>"
            f"• Browser tabs will <b>remain open</b> after launching.<br>"
            f"• You can <b>Pause</b> or <b>Stop</b> the queue at any time.<br>"
            f"• Each browser tab consumes system RAM."
        )
        explanation.setWordWrap(True)
        explanation.setStyleSheet("line-height: 1.4; color: #cbd5e1;")

        btn_layout = QHBoxLayout()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)

        btn_confirm = QPushButton(f"Start Launching ({count:,} links)")
        btn_confirm.setObjectName("primaryActionBtn")
        btn_confirm.clicked.connect(self.accept)

        btn_layout.addStretch()
        btn_layout.addLayout(QHBoxLayout())
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_confirm)

        layout.addWidget(header)
        layout.addWidget(explanation)
        layout.addLayout(btn_layout)


class ResetHistoryDialog(QDialog):
    """Confirmation before resetting opened-link tracking database."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Reset Opening History")
        self.setMinimumWidth(480)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(20, 20, 20, 20)

        header = QLabel("Reset Opened Link History?")
        header.setStyleSheet("font-size: 16px; font-weight: 700; color: #f87171;")

        explanation = QLabel(
            "<b>What this does:</b><br>"
            "Clears the internal tracking database (<code>opened_links.sqlite3</code>). "
            "All course links will be considered <b>Remaining</b> and can be opened in batches again.<br><br>"
            "<b>What this DOES NOT do:</b><br>"
            "• It <b>never</b> modifies or deletes your permanent URL archive (<code>udemy_links.txt</code>).<br>"
            "• It <b>never</b> modifies scraper checkpoints or Telegram credentials.<br><br>"
            "Are you sure you want to proceed?"
        )
        explanation.setWordWrap(True)
        explanation.setStyleSheet("line-height: 1.4; color: #cbd5e1;")

        btn_layout = QHBoxLayout()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)

        btn_reset = QPushButton("Reset Opening History")
        btn_reset.setObjectName("stopBtn")
        btn_reset.clicked.connect(self.accept)

        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_reset)

        layout.addWidget(header)
        layout.addWidget(explanation)
        layout.addLayout(btn_layout)


class ExportDialog(QDialog):
    """Export links to a user-selected text or CSV file."""

    def __init__(self, all_items: List[LinkItem], filtered_items: List[LinkItem], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Export Course Links")
        self.setMinimumWidth(480)
        self.all_items = all_items
        self.filtered_items = filtered_items
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(20, 20, 20, 20)

        form = QFormLayout()
        form.setSpacing(12)

        # Subset selector
        self.subset_combo = QComboBox()
        self.subset_combo.addItem(f"Remaining Links ({sum(1 for i in self.all_items if i.status == LinkStatus.REMAINING):,})", "remaining")
        self.subset_combo.addItem(f"Opened Links ({sum(1 for i in self.all_items if i.status == LinkStatus.OPENED):,})", "opened")
        self.subset_combo.addItem(f"Failed Links ({sum(1 for i in self.all_items if i.status == LinkStatus.FAILED):,})", "failed")
        self.subset_combo.addItem(f"Skipped Links ({sum(1 for i in self.all_items if i.status == LinkStatus.SKIPPED):,})", "skipped")
        self.subset_combo.addItem(f"Current Filtered List ({len(self.filtered_items):,})", "filtered")
        self.subset_combo.addItem(f"All Valid Links ({len(self.all_items):,})", "all")

        form.addRow("Links to Export:", self.subset_combo)

        # Format selector
        format_layout = QHBoxLayout()
        self.radio_txt = QRadioButton("Plain Text (.txt - URLs only)")
        self.radio_csv = QRadioButton("Spreadsheet CSV (.csv - Full metadata)")
        self.radio_txt.setChecked(True)
        format_layout.addWidget(self.radio_txt)
        format_layout.addWidget(self.radio_csv)

        form.addRow("File Format:", format_layout)

        layout.addLayout(form)

        btn_layout = QHBoxLayout()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)

        btn_export = QPushButton("Choose File & Export...")
        btn_export.setObjectName("primaryActionBtn")
        btn_export.clicked.connect(self._do_export)

        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_export)

        layout.addLayout(btn_layout)

    def _do_export(self) -> None:
        subset_key = self.subset_combo.currentData()
        if subset_key == "remaining":
            items = [i for i in self.all_items if i.status == LinkStatus.REMAINING]
        elif subset_key == "opened":
            items = [i for i in self.all_items if i.status == LinkStatus.OPENED]
        elif subset_key == "failed":
            items = [i for i in self.all_items if i.status == LinkStatus.FAILED]
        elif subset_key == "skipped":
            items = [i for i in self.all_items if i.status == LinkStatus.SKIPPED]
        elif subset_key == "filtered":
            items = self.filtered_items
        else:
            items = self.all_items

        if not items:
            QMessageBox.information(self, "No Links", "There are no links in the selected category to export.")
            return

        is_csv = self.radio_csv.isChecked()
        ext = "csv" if is_csv else "txt"
        filt = "CSV Files (*.csv)" if is_csv else "Text Files (*.txt)"

        default_target = str(default_export_file_path(f"udemy_links_export.{ext}"))
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Exported Links",
            default_target,
            filt,
        )

        if not file_path:
            return

        target = Path(file_path)
        try:
            if is_csv:
                count = ExportService.export_to_csv(items, target)
            else:
                count = ExportService.export_to_txt(items, target)
            QMessageBox.information(
                self,
                "Export Complete",
                f"Successfully exported {count:,} links to:\n{target}",
            )
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Failed to export links: {exc}")


from udemy_link_manager.ui.session_history_dialog import SessionHistoryDialog
