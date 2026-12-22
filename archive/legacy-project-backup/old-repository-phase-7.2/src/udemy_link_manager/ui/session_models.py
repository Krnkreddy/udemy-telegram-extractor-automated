"""
udemy_link_manager/ui/session_models.py — Virtualized Qt models for Sessions & Events
====================================================================================

Implements memory-efficient QAbstractTableModel classes for displaying batch opening
sessions and granular URL opening events without allocating individual QWidgets per cell.
"""

from __future__ import annotations

from typing import Any, List, Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

from udemy_link_manager.models import BatchSession, EventType, UrlOpeningEvent

# -----------------------------------------------------------------------------
# Session Table Model
# -----------------------------------------------------------------------------

SESSION_COLUMNS: list[str] = [
    "ID",
    "Session Type",
    "Status",
    "Started At (UTC)",
    "Completed At (UTC)",
    "Requested",
    "Launched",
    "Failed",
    "Skipped",
    "Batch Size",
    "Delay",
]

SESSION_STATUS_COLORS: dict[str, QColor] = {
    "completed": QColor("#10b981"),    # Emerald green
    "stopped": QColor("#f59e0b"),      # Amber
    "failed": QColor("#ef4444"),       # Red
    "in_progress": QColor("#3b82f6"),  # Blue
}


class SessionTableModel(QAbstractTableModel):
    """Memory-efficient table model for batch sessions."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sessions: List[BatchSession] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._sessions)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(SESSION_COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(SESSION_COLUMNS):
                return SESSION_COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._sessions)):
            return None

        session = self._sessions[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return str(session.session_id)
            elif col == 1:
                return (session.session_type or "initial_batch").replace("_", " ").title()
            elif col == 2:
                return (session.status or "in_progress").capitalize()
            elif col == 3:
                return session.started_at.replace("T", " ")[:19] if session.started_at else "—"
            elif col == 4:
                return session.completed_at.replace("T", " ")[:19] if session.completed_at else "In Progress"
            elif col == 5:
                return f"{session.total_requested:,}"
            elif col == 6:
                return f"{session.total_launched:,}"
            elif col == 7:
                return f"{session.total_failed:,}"
            elif col == 8:
                return f"{session.total_skipped:,}"
            elif col == 9:
                return str(session.batch_size)
            elif col == 10:
                return f"{session.delay_seconds}s"

        elif role == Qt.ItemDataRole.ForegroundRole:
            if col == 2:  # Status color
                return SESSION_STATUS_COLORS.get(session.status.lower(), QColor("#e2e8f0"))

        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (0, 5, 6, 7, 8, 9, 10):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            elif col in (1, 2):
                return int(Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        elif role == Qt.ItemDataRole.ToolTipRole:
            return (
                f"Session ID: {session.session_id}\n"
                f"Type: {session.session_type}\n"
                f"Status: {session.status}\n"
                f"Started: {session.started_at}\n"
                f"Completed: {session.completed_at or 'In Progress'}\n"
                f"Launched: {session.total_launched} / Requested: {session.total_requested}\n"
                f"Failed: {session.total_failed} / Skipped: {session.total_skipped}"
            )

        return None

    def set_sessions(self, sessions: List[BatchSession]) -> None:
        """Replace the displayed sessions list."""
        self.beginResetModel()
        self._sessions = list(sessions)
        self.endResetModel()

    def get_session(self, row: int) -> Optional[BatchSession]:
        """Return the BatchSession at the given row index."""
        if 0 <= row < len(self._sessions):
            return self._sessions[row]
        return None


# -----------------------------------------------------------------------------
# Event Table Model
# -----------------------------------------------------------------------------

EVENT_COLUMNS: list[str] = [
    "#",
    "Event Type",
    "Status",
    "Timestamp (UTC)",
    "Original URL",
    "Canonical URL",
    "Error Message",
]

EVENT_STATUS_COLORS: dict[str, QColor] = {
    "launch_requested": QColor("#10b981"),  # Emerald green
    "launch_failed": QColor("#f87171"),     # Red
    "legacy_summary": QColor("#94a3b8"),    # Slate
}


class EventTableModel(QAbstractTableModel):
    """Memory-efficient table model for granular URL opening events."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._events: List[UrlOpeningEvent] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._events)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(EVENT_COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(EVENT_COLUMNS):
                return EVENT_COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._events)):
            return None

        event = self._events[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return str(index.row() + 1)
            elif col == 1:
                etype = event.event_type.value if isinstance(event.event_type, EventType) else str(event.event_type)
                return etype.replace("_", " ").title()
            elif col == 2:
                # Clean, truthful status labels
                if event.status == "launch_requested":
                    return "Launch Requested"
                elif event.status == "launch_failed":
                    return "Launch Failed"
                elif event.status == "legacy_summary":
                    return "Legacy Summary"
                return (event.status or "—").capitalize()
            elif col == 3:
                return event.opened_at.replace("T", " ")[:19] if event.opened_at else "—"
            elif col == 4:
                return event.original_url
            elif col == 5:
                return event.canonical_url
            elif col == 6:
                return event.error_message or "—"

        elif role == Qt.ItemDataRole.ForegroundRole:
            if col == 2:
                return EVENT_STATUS_COLORS.get(event.status.lower(), QColor("#e2e8f0"))

        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if col == 0:
                return int(Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)
            elif col in (1, 2):
                return int(Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        elif role == Qt.ItemDataRole.ToolTipRole:
            err = f"\nError: {event.error_message}" if event.error_message else ""
            return (
                f"Event ID: {event.id}\n"
                f"Session ID: {event.session_id}\n"
                f"Original URL: {event.original_url}\n"
                f"Canonical URL: {event.canonical_url}\n"
                f"Status: {event.status}\n"
                f"Timestamp: {event.opened_at}{err}"
            )

        return None

    def set_events(self, events: List[UrlOpeningEvent]) -> None:
        """Replace the displayed events list."""
        self.beginResetModel()
        self._events = list(events)
        self.endResetModel()

    def get_event(self, row: int) -> Optional[UrlOpeningEvent]:
        """Return the UrlOpeningEvent at the given row index."""
        if 0 <= row < len(self._events):
            return self._events[row]
        return None

    def get_selected_events(self, rows: List[int]) -> List[UrlOpeningEvent]:
        """Return events corresponding to row indices."""
        result = []
        for r in rows:
            if 0 <= r < len(self._events):
                result.append(self._events[r])
        return result
