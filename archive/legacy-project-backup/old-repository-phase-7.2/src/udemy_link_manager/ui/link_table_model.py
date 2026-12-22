"""
udemy_link_manager/ui/link_table_model.py — Virtualized Qt Table Model
======================================================================

Implements QAbstractTableModel for memory-efficient display of thousands
of Udemy course links without allocating separate QWidgets per cell.
"""

from __future__ import annotations

from typing import Any, List, Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor

from udemy_link_manager.models import LinkItem, LinkStatus

COLUMNS: list[str] = [
    "#",
    "Course Name",
    "Coupon Code",
    "Status",
    "Original URL",
    "Opened At",
    "Notes / Error",
    "★",
    "Tags",
]

# Status color mappings for Dark/Neutral theme
STATUS_COLORS: dict[LinkStatus, QColor] = {
    LinkStatus.OPENED: QColor("#10b981"),     # Emerald green
    LinkStatus.REMAINING: QColor("#e2e8f0"),  # Light slate
    LinkStatus.FAILED: QColor("#f87171"),     # Rose red
    LinkStatus.SKIPPED: QColor("#fbbf24"),    # Amber
    LinkStatus.INVALID: QColor("#64748b"),    # Muted gray
    LinkStatus.DUPLICATE: QColor("#64748b"),  # Muted gray
}


class LinkTableModel(QAbstractTableModel):
    """Memory-efficient table model backed by a flat list of LinkItem instances."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: List[LinkItem] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(COLUMNS)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None

        row = index.row()
        col = index.column()
        if row < 0 or row >= len(self._items):
            return None

        item = self._items[row]

        # Display text
        if role == Qt.DisplayRole:
            if col == 0:
                return str(item.index)
            elif col == 1:
                return item.display_name
            elif col == 2:
                return item.coupon_code or "-"
            elif col == 3:
                return item.status.value.capitalize()
            elif col == 4:
                return item.original_url
            elif col == 5:
                if item.last_opened_at:
                    # Clean up ISO timestamp for display
                    return item.last_opened_at.replace("T", " ")[:19]
                return "-"
            elif col == 6:
                if item.notes and item.error_message:
                    return f"{item.notes} | Error: {item.error_message}"
                return item.notes or item.error_message or ""
            elif col == 7:
                return "⭐" if item.is_favorite else ""
            elif col == 8:
                return item.tags or ""

        # Status text color
        elif role == Qt.ForegroundRole:
            if col == 3:  # Status column
                color = STATUS_COLORS.get(item.status)
                if color:
                    return QBrush(color)
            elif col == 7 and item.is_favorite:
                return QBrush(QColor("#f59e0b"))
            elif item.status == LinkStatus.FAILED and col in (1, 6):
                return QBrush(STATUS_COLORS[LinkStatus.FAILED])
            elif item.status in (LinkStatus.INVALID, LinkStatus.DUPLICATE):
                return QBrush(QColor("#64748b"))

        # Tooltips
        elif role == Qt.ToolTipRole:
            tip_lines = [
                f"Course: {item.display_name}",
                f"Status: {item.status.value}",
                f"Original URL: {item.original_url}",
                f"Canonical URL: {item.canonical_url}",
            ]
            if item.coupon_code:
                tip_lines.append(f"Coupon: {item.coupon_code}")
            if item.is_favorite:
                tip_lines.append("Favorite: Yes (Starred)")
            if item.tags:
                tip_lines.append(f"Tags: {item.tags}")
            if item.notes:
                tip_lines.append(f"Notes: {item.notes}")
            if item.first_opened_at:
                tip_lines.append(f"First Opened: {item.first_opened_at}")
            if item.last_opened_at:
                tip_lines.append(f"Last Opened: {item.last_opened_at}")
            if item.error_message:
                tip_lines.append(f"Error: {item.error_message}")
            return "\n".join(tip_lines)

        # Alignment
        elif role == Qt.TextAlignmentRole:
            if col in (0, 2, 3, 5, 7):
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)

        elif role == Qt.UserRole:
            # Raw sort keys preserve exact formatting in Qt.DisplayRole
            if col == 0:
                return item.index
            elif col == 5:
                return item.last_opened_at

        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.DisplayRole,
    ) -> Any:
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            if 0 <= section < len(COLUMNS):
                return COLUMNS[section]
        return None

    def set_items(self, items: List[LinkItem]) -> None:
        """Replace all model items and notify views."""
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def get_item(self, row: int) -> Optional[LinkItem]:
        """Fetch item at index."""
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def get_items(self) -> List[LinkItem]:
        """Return shallow copy of all items."""
        return list(self._items)

    def notify_row_changed(self, row: int) -> None:
        """Emit dataChanged for a single row."""
        if 0 <= row < len(self._items):
            left = self.index(row, 0)
            right = self.index(row, len(COLUMNS) - 1)
            self.dataChanged.emit(left, right)

    def notify_all_changed(self) -> None:
        """Emit dataChanged across all cells."""
        if self._items:
            left = self.index(0, 0)
            right = self.index(len(self._items) - 1, len(COLUMNS) - 1)
            self.dataChanged.emit(left, right)
