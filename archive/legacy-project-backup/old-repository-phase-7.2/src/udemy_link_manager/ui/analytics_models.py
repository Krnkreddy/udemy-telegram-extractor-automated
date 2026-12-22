"""
Authoritative Phase 5 Milestone 2 Qt Models, Worker & Analytics Coordinator.

Implements:
- 6 virtualized QAbstractTableModel implementations for Link Manager analytics tabs.
- AnalyticsCoordinatorWorker (QThread) with cooperative cancellation and SQLite progress handler.
- AbandonedWorkerReaper with thread synchronization and safe shutdown without QThread.terminate().
- AnalyticsCoordinator with generation tracking, Single-Active Worker serialization, and queue coalescing.
"""

from __future__ import annotations

import dataclasses
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Union
from zoneinfo import ZoneInfo

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor

from udemy_link_manager.services.analytics_service import (
    AnalyticsContext,
    AnalyticsDashboardSnapshot,
    AnalyticsDatabaseError,
    AnalyticsService,
    CollectionDistributionItem,
    CourseActivityItem,
    CourseCatalogItem,
    DailyVelocityItem,
    DayOfWeekMetric,
    FailureHotspotItem,
    GlobalTimestampAuditResult,
    KpiSummary,
    OperationCancelledError,
    SessionDetailItem,
    SessionSummaryMetrics,
    TimestampAnomalyRecord,
    normalize_to_utc,
)

INT64_MIN = -0x8000_0000_0000_0000
INT64_MAX = 0x7FFF_FFFF_FFFF_FFFF

# Status Colors
COLOR_COMPLETED = QColor("#10b981")  # Emerald green
COLOR_FAILED = QColor("#f87171")     # Rose red
COLOR_AMBER = QColor("#fbbf24")      # Amber
COLOR_STAR = QColor("#fbbf24")       # Star gold


def format_duration(seconds: Optional[float]) -> str:
    """Format duration in seconds into 'Xm Ys' or '-' if None."""
    if seconds is None:
        return "-"
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}m {s}s"


def format_timestamp(raw_ts: Optional[str], tz: Optional[ZoneInfo] = None) -> str:
    """Format raw ISO timestamp string to local time or '-' if None."""
    if not raw_ts:
        return "-"
    dt, cat, _ = normalize_to_utc(raw_ts)
    if dt is None:
        return str(raw_ts)
    if tz is not None:
        dt = dt.astimezone(tz)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


# =====================================================================
# 1. Virtualized Qt Table Models (§4.1 - §4.6)
# =====================================================================

class SessionSummaryTableModel(QAbstractTableModel):
    """
    Tab 2: Session Performance & History virtualized table model (12 columns).
    """

    COLUMNS = [
        "ID", "Type", "Status", "Started", "Completed", "Duration",
        "Requested", "Launched", "Failed", "Skipped", "Batch Size", "Delay"
    ]

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._items: List[SessionDetailItem] = []
        self._reporting_tz: Optional[ZoneInfo] = None

    def set_reporting_tz(self, tz: Optional[ZoneInfo]) -> None:
        self._reporting_tz = tz

    def set_items(self, items: Sequence[SessionDetailItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def get_item(self, row: int) -> Optional[SessionDetailItem]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._items) if not parent.isValid() else 0

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self.COLUMNS) if not parent.isValid() else 0

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.COLUMNS):
                return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None

        item = self._items[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return str(item.session_id)
            elif col == 1:
                return item.session_type
            elif col == 2:
                return item.status
            elif col == 3:
                return format_timestamp(item.started_at_str, self._reporting_tz)
            elif col == 4:
                return format_timestamp(item.completed_at_str, self._reporting_tz)
            elif col == 5:
                return format_duration(item.duration_seconds)
            elif col == 6:
                return str(item.total_requested)
            elif col == 7:
                return str(item.total_launched)
            elif col == 8:
                return str(item.total_failed)
            elif col == 9:
                return str(item.total_skipped)
            elif col == 10:
                return str(item.batch_size)
            elif col == 11:
                return f"{item.delay_seconds:.1f}s"
            return None

        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (0, 5, 6, 7, 8, 9, 10, 11):
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            elif col == 2:
                return Qt.AlignmentFlag.AlignCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        elif role == Qt.ItemDataRole.ForegroundRole:
            if col == 2:
                st = item.status.lower()
                if st in ("completed", "finished", "success"):
                    return COLOR_COMPLETED
                elif st in ("failed", "error"):
                    return COLOR_FAILED
                elif st in ("interrupted", "skipped", "running"):
                    return COLOR_AMBER
            return None

        elif role == Qt.ItemDataRole.ToolTipRole:
            if col == 3:
                return item.started_at_str
            elif col == 4:
                return item.completed_at_str or ""
            return None

        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.beginResetModel()

        def extract_val(item: SessionDetailItem) -> Any:
            if column == 0: return item.session_id
            elif column == 1: return item.session_type
            elif column == 2: return item.status
            elif column == 3: return item.started_at_str
            elif column == 4: return item.completed_at_str or INT64_MIN
            elif column == 5: return item.duration_seconds if item.duration_seconds is not None else INT64_MIN
            elif column == 6: return item.total_requested
            elif column == 7: return item.total_launched
            elif column == 8: return item.total_failed
            elif column == 9: return item.total_skipped
            elif column == 10: return item.batch_size
            elif column == 11: return item.delay_seconds
            return item.session_id

        # Bottom-sentinel partitioning (§4.6.4):
        # Items with None or INT64_MIN always sort to bottom regardless of ASC or DESC.
        normal_items: List[SessionDetailItem] = []
        bottom_items: List[SessionDetailItem] = []

        for it in self._items:
            v = extract_val(it)
            if v is None or v == INT64_MIN or v == "-":
                bottom_items.append(it)
            else:
                normal_items.append(it)

        # Primary key tie-breaker: session_id DESC
        reverse = (order == Qt.SortOrder.DescendingOrder)
        normal_items.sort(
            key=lambda x: (extract_val(x), -x.session_id if not reverse else x.session_id),
            reverse=reverse,
        )

        self._items = normal_items + bottom_items
        self.endResetModel()


class CourseCatalogTableModel(QAbstractTableModel):
    """
    Tab 3: Course Master Catalog virtualized table model (9 columns).
    """

    COLUMNS = [
        "Slug", "Canonical URL", "Status", "Launches",
        "First Opened", "Last Opened", "★", "Tags", "Notes"
    ]

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._items: List[CourseCatalogItem] = []
        self._reporting_tz: Optional[ZoneInfo] = None

    def set_reporting_tz(self, tz: Optional[ZoneInfo]) -> None:
        self._reporting_tz = tz

    def set_items(self, items: Sequence[CourseCatalogItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def get_item(self, row: int) -> Optional[CourseCatalogItem]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._items) if not parent.isValid() else 0

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self.COLUMNS) if not parent.isValid() else 0

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.COLUMNS):
                return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None

        item = self._items[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return item.course_slug
            elif col == 1:
                return item.canonical_url
            elif col == 2:
                return item.opening_status
            elif col == 3:
                return str(item.open_count)
            elif col == 4:
                return format_timestamp(item.first_opened_at, self._reporting_tz)
            elif col == 5:
                return format_timestamp(item.last_opened_at, self._reporting_tz)
            elif col == 6:
                return "★" if item.is_favorite else ""
            elif col == 7:
                return item.tags
            elif col == 8:
                return item.notes
            return None

        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if col == 3:
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            elif col in (2, 6):
                return Qt.AlignmentFlag.AlignCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        elif role == Qt.ItemDataRole.ForegroundRole:
            if col == 2:
                return COLOR_COMPLETED if item.opening_status == "opened" else None
            elif col == 6 and item.is_favorite:
                return COLOR_STAR
            return None

        elif role == Qt.ItemDataRole.ToolTipRole:
            if col in (0, 1):
                return item.canonical_url
            elif col == 4:
                return item.first_opened_at
            elif col == 5:
                return item.last_opened_at
            return None

        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.beginResetModel()

        def extract_val(item: CourseCatalogItem) -> Any:
            if column == 0: return item.course_slug
            elif column == 1: return item.canonical_url
            elif column == 2: return item.opening_status
            elif column == 3: return item.open_count
            elif column == 4: return item.first_opened_at or INT64_MIN
            elif column == 5: return item.last_opened_at or INT64_MIN
            elif column == 6: return 1 if item.is_favorite else 0
            elif column == 7: return item.tags
            elif column == 8: return item.notes
            return item.canonical_url

        normal_items: List[CourseCatalogItem] = []
        bottom_items: List[CourseCatalogItem] = []

        for it in self._items:
            v = extract_val(it)
            if v is None or v == INT64_MIN or v == "-":
                bottom_items.append(it)
            else:
                normal_items.append(it)

        reverse = (order == Qt.SortOrder.DescendingOrder)
        # Tie-breaker: canonical_url ASC
        normal_items.sort(
            key=lambda x: (extract_val(x), x.canonical_url if not reverse else -len(x.canonical_url)),
            reverse=reverse,
        )

        self._items = normal_items + bottom_items
        self.endResetModel()


class CourseActivityTableModel(QAbstractTableModel):
    """
    Tab 3: Course Launch Activity in Reporting Window table model (4 columns).
    """

    COLUMNS = [
        "Canonical URL", "Period Launches", "Period Failures", "Last Launched"
    ]

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._items: List[CourseActivityItem] = []
        self._reporting_tz: Optional[ZoneInfo] = None

    def set_reporting_tz(self, tz: Optional[ZoneInfo]) -> None:
        self._reporting_tz = tz

    def set_items(self, items: Sequence[CourseActivityItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def get_item(self, row: int) -> Optional[CourseActivityItem]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._items) if not parent.isValid() else 0

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self.COLUMNS) if not parent.isValid() else 0

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.COLUMNS):
                return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None

        item = self._items[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return item.canonical_url
            elif col == 1:
                return str(item.period_launches)
            elif col == 2:
                return str(item.period_failures)
            elif col == 3:
                return format_timestamp(item.last_launched_at, self._reporting_tz)
            return None

        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (1, 2):
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        elif role == Qt.ItemDataRole.ForegroundRole:
            if col == 2 and item.period_failures > 0:
                return COLOR_FAILED
            return None

        elif role == Qt.ItemDataRole.ToolTipRole:
            if col == 0:
                return item.canonical_url
            elif col == 3:
                return item.last_launched_at
            return None

        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.beginResetModel()

        def extract_val(item: CourseActivityItem) -> Any:
            if column == 0: return item.canonical_url
            elif column == 1: return item.period_launches
            elif column == 2: return item.period_failures
            elif column == 3: return item.last_launched_at or INT64_MIN
            return item.canonical_url

        normal_items: List[CourseActivityItem] = []
        bottom_items: List[CourseActivityItem] = []

        for it in self._items:
            v = extract_val(it)
            if v is None or v == INT64_MIN or v == "-":
                bottom_items.append(it)
            else:
                normal_items.append(it)

        reverse = (order == Qt.SortOrder.DescendingOrder)
        # Tie-breaker: canonical_url ASC
        normal_items.sort(
            key=lambda x: (extract_val(x), x.canonical_url),
            reverse=reverse,
        )

        self._items = normal_items + bottom_items
        self.endResetModel()


class FailureHotspotsTableModel(QAbstractTableModel):
    """
    Tab 3: Failure Hotspots virtualized table model (4 columns).
    """

    COLUMNS = [
        "Canonical URL", "Failure Count", "Latest Failure At", "Latest Error Message"
    ]

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._items: List[FailureHotspotItem] = []
        self._reporting_tz: Optional[ZoneInfo] = None

    def set_reporting_tz(self, tz: Optional[ZoneInfo]) -> None:
        self._reporting_tz = tz

    def set_items(self, items: Sequence[FailureHotspotItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def get_item(self, row: int) -> Optional[FailureHotspotItem]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._items) if not parent.isValid() else 0

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self.COLUMNS) if not parent.isValid() else 0

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.COLUMNS):
                return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None

        item = self._items[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return item.canonical_url
            elif col == 1:
                return str(item.failure_count)
            elif col == 2:
                return format_timestamp(item.latest_failure_at, self._reporting_tz)
            elif col == 3:
                return item.latest_error_message or "-"
            return None

        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if col == 1:
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        elif role == Qt.ItemDataRole.ForegroundRole:
            if col == 1:
                return COLOR_FAILED
            return None

        elif role == Qt.ItemDataRole.ToolTipRole:
            if col == 0:
                return item.canonical_url
            elif col == 2:
                return item.latest_failure_at
            elif col == 3:
                return item.latest_error_message or ""
            return None

        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.beginResetModel()

        def extract_val(item: FailureHotspotItem) -> Any:
            if column == 0: return item.canonical_url
            elif column == 1: return item.failure_count
            elif column == 2: return item.latest_epoch_us
            elif column == 3: return item.latest_error_message or ""
            return item.failure_count

        normal_items: List[FailureHotspotItem] = []
        bottom_items: List[FailureHotspotItem] = []

        for it in self._items:
            v = extract_val(it)
            if v is None or v == INT64_MIN or v == "-":
                bottom_items.append(it)
            else:
                normal_items.append(it)

        reverse = (order == Qt.SortOrder.DescendingOrder)
        # Tie-breaker: latest_failure_at DESC, canonical_url ASC
        normal_items.sort(
            key=lambda x: (extract_val(x), -x.latest_epoch_us, x.canonical_url),
            reverse=reverse,
        )

        self._items = normal_items + bottom_items
        self.endResetModel()


class AnomalyRegistryTableModel(QAbstractTableModel):
    """
    Timestamp Anomaly Registry table model (6 columns).
    """

    COLUMNS = [
        "Table", "Column", "Row ID", "Raw Value", "Anomaly Code", "Diagnostic Message"
    ]

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._items: List[TimestampAnomalyRecord] = []

    def set_items(self, items: Sequence[TimestampAnomalyRecord]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def get_item(self, row: int) -> Optional[TimestampAnomalyRecord]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._items) if not parent.isValid() else 0

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self.COLUMNS) if not parent.isValid() else 0

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.COLUMNS):
                return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None

        item = self._items[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return item.table_name
            elif col == 1:
                return item.column_name
            elif col == 2:
                return str(item.row_id)
            elif col == 3:
                return str(item.raw_value) if item.raw_value is not None else "-"
            elif col == 4:
                return item.anomaly_code
            elif col == 5:
                return item.diagnostic_message
            return None

        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if col == 2:
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            elif col == 4:
                return Qt.AlignmentFlag.AlignCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        elif role == Qt.ItemDataRole.ForegroundRole:
            if col == 4:
                return COLOR_FAILED
            return None

        elif role == Qt.ItemDataRole.ToolTipRole:
            if col == 3:
                return str(item.raw_value) if item.raw_value is not None else ""
            elif col == 5:
                return item.diagnostic_message
            return None

        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.beginResetModel()

        def extract_val(item: TimestampAnomalyRecord) -> Any:
            if column == 0: return item.table_name
            elif column == 1: return item.column_name
            elif column == 2: return item.row_id
            elif column == 3: return str(item.raw_value) if item.raw_value is not None else ""
            elif column == 4: return item.anomaly_code
            elif column == 5: return item.diagnostic_message
            return item.row_id

        normal_items: List[TimestampAnomalyRecord] = []
        bottom_items: List[TimestampAnomalyRecord] = []

        for it in self._items:
            v = extract_val(it)
            if v is None or v == INT64_MIN or v == "-":
                bottom_items.append(it)
            else:
                normal_items.append(it)

        reverse = (order == Qt.SortOrder.DescendingOrder)
        # Tie-breaker: table_name ASC, column_name ASC
        normal_items.sort(
            key=lambda x: (extract_val(x), x.table_name, x.column_name),
            reverse=reverse,
        )

        self._items = normal_items + bottom_items
        self.endResetModel()


class CollectionDistributionTableModel(QAbstractTableModel):
    """
    Tab 4: Tags & Collections distribution table model (3 columns).
    """

    COLUMNS = [
        "Collection ID", "Collection Name", "Course Count"
    ]

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._items: List[CollectionDistributionItem] = []

    def set_items(self, items: Sequence[CollectionDistributionItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def get_item(self, row: int) -> Optional[CollectionDistributionItem]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._items) if not parent.isValid() else 0

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self.COLUMNS) if not parent.isValid() else 0

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.COLUMNS):
                return self.COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None

        item = self._items[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return str(item.collection_id)
            elif col == 1:
                return item.collection_name
            elif col == 2:
                return str(item.course_count)
            return None

        elif role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (0, 2):
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.beginResetModel()

        def extract_val(item: CollectionDistributionItem) -> Any:
            if column == 0: return item.collection_id
            elif column == 1: return item.collection_name
            elif column == 2: return item.course_count
            return item.course_count

        normal_items: List[CollectionDistributionItem] = []
        bottom_items: List[CollectionDistributionItem] = []

        for it in self._items:
            v = extract_val(it)
            if v is None or v == INT64_MIN or v == "-":
                bottom_items.append(it)
            else:
                normal_items.append(it)

        reverse = (order == Qt.SortOrder.DescendingOrder)
        # Tie-breaker: collection_name ASC
        normal_items.sort(
            key=lambda x: (extract_val(x), x.collection_name),
            reverse=reverse,
        )

        self._items = normal_items + bottom_items
        self.endResetModel()


# =====================================================================
# 2. Abandoned Worker Reaper (§3.1 - §3.4)
# =====================================================================

class AbandonedWorkerReaper:
    """
    Safely holds and reaps uncompleted worker threads without QThread.terminate().
    Synchronized with threading.RLock() and hooked into QCoreApplication.aboutToQuit.
    """

    _LOCK = threading.RLock()
    _ACTIVE_WORKERS: Set[Any] = set()
    _ABANDONED_WORKERS: Set[Any] = set()
    _hooked: bool = False
    _shutting_down: bool = False

    @classmethod
    def is_shutting_down(cls) -> bool:
        """Return True if application shutdown has been initiated."""
        with cls._LOCK:
            return cls._shutting_down

    @classmethod
    def begin_shutdown(cls) -> None:
        """Mark application shutdown as active, preventing any new workers from starting."""
        with cls._LOCK:
            cls._shutting_down = True

    @classmethod
    def ensure_hooked(cls) -> None:
        """Hook on_application_quit to QApplication.aboutToQuit exactly once."""
        with cls._LOCK:
            if cls._hooked:
                return
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            if app is not None:
                try:
                    app.aboutToQuit.connect(cls.on_application_quit, Qt.ConnectionType.UniqueConnection)
                except Exception:
                    try:
                        app.aboutToQuit.connect(cls.on_application_quit)
                    except Exception:
                        pass
                cls._hooked = True

    @classmethod
    def _register_before_start(cls, worker: Any) -> None:
        """
        Internal pre-start registration invariant: caller MUST hold cls._LOCK.
        Connects worker.finished BEFORE worker.start() using weakref to prevent cycles.
        """
        if worker in cls._ACTIVE_WORKERS:
            return
        cls._ACTIVE_WORKERS.add(worker)
        try:
            import weakref
            ref = weakref.ref(worker)
            def _on_finished():
                w = ref()
                if w is not None:
                    cls._on_worker_finished(w)
            worker.finished.connect(_on_finished)
        except Exception:
            pass

    @classmethod
    def unregister_worker(cls, worker: Any) -> None:
        """Explicitly unregister a worker from reaper tracking (e.g. if initialization/start fails)."""
        with cls._LOCK:
            cls._ACTIVE_WORKERS.discard(worker)
            cls._ABANDONED_WORKERS.discard(worker)

    @classmethod
    def register_and_start(cls, worker: Any) -> None:
        """
        Atomically registers the worker with the reaper and starts it under _LOCK.
        Eliminates split register-then-start sequences:
        1. No window between registration and start where shutdown or drain could interleave.
        2. Rejects already-running or duplicate registrations and any startup during shutdown.
        3. If worker.start() raises an exception, the worker is automatically unregistered
           under _LOCK so failed starts never leak into reaper tracking.
        """
        with cls._LOCK:
            if cls._shutting_down:
                raise RuntimeError("Cannot start or register worker: application shutdown in progress")
            if worker in cls._ACTIVE_WORKERS or (hasattr(worker, "isRunning") and worker.isRunning()):
                raise RuntimeError("Worker is already registered or running")
            cls._register_before_start(worker)
            try:
                worker.start()
            except Exception:
                cls._ACTIVE_WORKERS.discard(worker)
                cls._ABANDONED_WORKERS.discard(worker)
                raise

    @classmethod
    def mark_abandoned(cls, worker: Any) -> None:
        """
        Transfers worker to reaper when coordinator shuts down or times out.
        Double-checks isFinished() to eliminate race where thread exited during timeout.
        """
        with cls._LOCK:
            if worker.isFinished():
                cls._clean_worker(worker)
                return
            cls._ABANDONED_WORKERS.add(worker)

    @classmethod
    def _on_worker_finished(cls, worker: Any) -> None:
        """Triggered when thread exits run() method."""
        with cls._LOCK:
            cls._ACTIVE_WORKERS.discard(worker)
            cls._ABANDONED_WORKERS.discard(worker)
            cls._clean_worker(worker)

    @classmethod
    def _clean_worker(cls, worker: Any) -> None:
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

    @classmethod
    def drain_workers(cls, timeout_ms: int = 2500) -> bool:
        """
        Application shutdown contract (§Task B, hardened Phase 6.1.4):
        1. Mark shutdown active and snapshot active workers under _LOCK.
        2. Release _LOCK while cooperatively requesting cancellation and waiting boundedly
           so concurrent state checks or completion callbacks cannot block or deadlock.
        3. Sweep finished workers under _LOCK and return whether all workers finished.
        """
        with cls._LOCK:
            cls._shutting_down = True
            all_known = list(cls._ACTIVE_WORKERS | cls._ABANDONED_WORKERS)
            active = [w for w in all_known if not w.isFinished()]

        # 1. Request cancellation outside _LOCK
        for w in active:
            if hasattr(w, "cancel"):
                try:
                    w.cancel()
                except Exception:
                    pass
            elif hasattr(w, "stop"):
                try:
                    w.stop()
                except Exception:
                    pass

        # 2. Bounded wait outside _LOCK
        deadline = time.time() + (timeout_ms / 1000.0)
        for w in active:
            if not w.isFinished():
                rem_ms = max(10, int((deadline - time.time()) * 1000))
                try:
                    w.wait(rem_ms)
                except Exception:
                    pass

        # 3. Clean up finished workers under _LOCK
        with cls._LOCK:
            for w in list(cls._ACTIVE_WORKERS | cls._ABANDONED_WORKERS):
                if w.isFinished():
                    cls._ACTIVE_WORKERS.discard(w)
                    cls._ABANDONED_WORKERS.discard(w)
                    cls._clean_worker(w)

            # 4. Check if any worker remains active
            still_running = [w for w in (cls._ACTIVE_WORKERS | cls._ABANDONED_WORKERS) if not w.isFinished()]
            return len(still_running) == 0

    @classmethod
    def on_application_quit(cls, timeout_ms: int = 1000) -> None:
        """QCoreApplication.aboutToQuit handler."""
        cls.drain_workers(timeout_ms)

    @classmethod
    def has_active_workers(cls) -> bool:
        """Return True if any registered or abandoned worker is actively running."""
        with cls._LOCK:
            return any(not w.isFinished() for w in (cls._ACTIVE_WORKERS | cls._ABANDONED_WORKERS))

    @classmethod
    def get_active_count(cls) -> int:
        """Return count of actively running workers."""
        with cls._LOCK:
            return len([w for w in (cls._ACTIVE_WORKERS | cls._ABANDONED_WORKERS) if not w.isFinished()])

    @classmethod
    def wait_for_all_workers(
        cls,
        poll_interval_ms: int = 50,
        timeout_ms: Optional[int] = None,
    ) -> bool:
        """
        Process preservation wait (§Phase 6.1.2, hardened Phase 6.1.4):
        Keeps the application process alive and blocking while background workers
        complete their execution and flush their database transactions.
        Guarantees that the application process holding the kernel instance lock
        does not terminate while workers are still accessing protected resources.

        When a finite `timeout_ms` is specified and expires while workers are still
        active, this method emits a diagnostic warning to stderr and CONTINUES waiting
        until all active workers complete (`isFinished() == True`). It never returns early
        while protected workers remain active, and never invokes QThread.terminate() or
        os._exit(). Consequently, an unresponsive worker may keep the process alive
        indefinitely.

        Args:
            poll_interval_ms: Milliseconds between poll checks and reaper sweeps.
            timeout_ms: Optional diagnostic warning threshold in milliseconds.

        Returns:
            True once all active/abandoned workers have completely finished.
        """
        import sys
        start_time = time.time()
        next_warning_at = (
            start_time + (timeout_ms / 1000.0)
            if (timeout_ms is not None and timeout_ms > 0)
            else None
        )
        while True:
            with cls._LOCK:
                # Clean finished workers
                for w in list(cls._ACTIVE_WORKERS | cls._ABANDONED_WORKERS):
                    if w.isFinished():
                        cls._ACTIVE_WORKERS.discard(w)
                        cls._ABANDONED_WORKERS.discard(w)
                        cls._clean_worker(w)

                active = [w for w in (cls._ACTIVE_WORKERS | cls._ABANDONED_WORKERS) if not w.isFinished()]
                if not active:
                    return True

            now = time.time()
            if next_warning_at is not None and now >= next_warning_at:
                print(
                    f"[WARNING] Preservation wait threshold ({timeout_ms}ms) exceeded with "
                    f"{len(active)} worker(s) still active. Continuing process preservation "
                    "indefinitely to retain kernel lock and protect database integrity.",
                    file=sys.stderr,
                    flush=True,
                )
                next_warning_at = now + (timeout_ms / 1000.0)

            time.sleep(poll_interval_ms / 1000.0)

    @classmethod
    def get_abandoned_count(cls) -> int:
        """Return the count of active uncompleted workers retained in reaper."""
        with cls._LOCK:
            return len(cls._ABANDONED_WORKERS)

    @classmethod
    def get_abandoned_workers(cls) -> List[Any]:
        """Return a copy of the active uncompleted workers retained in reaper."""
        with cls._LOCK:
            return list(cls._ABANDONED_WORKERS)

    @classmethod
    def clear_for_testing(cls) -> None:
        """Clear registered workers and reset hooked state for testing."""
        with cls._LOCK:
            cls._ACTIVE_WORKERS.clear()
            cls._ABANDONED_WORKERS.clear()
            cls._hooked = False
            cls._shutting_down = False


# =====================================================================
# 3. Background Analytics Worker (§5.1)
# =====================================================================

class AnalyticsCoordinatorWorker(QThread):
    """
    Background worker thread executing fetch_dashboard_snapshot() on a dedicated read-only connection.
    MUST always be instantiated with parent=None to prevent PySide6 crash on coordinator destruction.
    """

    snapshot_started = Signal(int)                          # generation
    progress_updated = Signal(int, int, int, str)           # generation, step, total_steps, description
    snapshot_ready = Signal(int, object)                    # generation, AnalyticsDashboardSnapshot
    snapshot_failed = Signal(int, str, str, int)            # generation, error_msg, error_tier, raw_code
    snapshot_cancelled = Signal(int)                        # generation

    def __init__(
        self,
        service: AnalyticsService,
        context: AnalyticsContext,
        generation: int,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._context = context
        self._generation = generation
        self._cancel_event = threading.Event()

    @property
    def generation(self) -> int:
        return self._generation

    def cancel(self) -> None:
        self._cancel_event.set()

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        self.snapshot_started.emit(self._generation)
        if self.is_cancelled():
            self.snapshot_cancelled.emit(self._generation)
            return

        def _progress(step: int, total: int, desc: str) -> None:
            self.progress_updated.emit(self._generation, step, total, desc)

        try:
            snapshot = self._service.fetch_dashboard_snapshot(
                context=self._context,
                cancel_check=self.is_cancelled,
                progress_callback=_progress,
            )
            # Tag snapshot with active generation
            snapshot = dataclasses.replace(snapshot, generation=self._generation)

            if self.is_cancelled():
                self.snapshot_cancelled.emit(self._generation)
            else:
                self.snapshot_ready.emit(self._generation, snapshot)
        except OperationCancelledError:
            self.snapshot_cancelled.emit(self._generation)
        except AnalyticsDatabaseError as e:
            tier_str = e.tier.value if hasattr(e, "tier") and e.tier else "unclassified"
            raw_c = e.raw_code if hasattr(e, "raw_code") and e.raw_code is not None else -1
            self.snapshot_failed.emit(self._generation, str(e), tier_str, raw_c)
        except Exception as e:
            self.snapshot_failed.emit(self._generation, str(e), "unexpected_error", -1)


# =====================================================================
# 4. Asynchronous Analytics Coordinator (§5.2)
# =====================================================================

class AnalyticsCoordinator(QObject):
    """
    Main-thread asynchronous coordinator managing worker lifecycle, generation monotonic IDs,
    Single-Active Worker queue coalescing, and stale-result suppression.
    """

    data_loaded = Signal(object)             # AnalyticsDashboardSnapshot
    load_failed = Signal(str, str, int)      # error_msg, error_tier, raw_code
    error_occurred = Signal(str, str, int)   # Alias for load_failed
    progress_changed = Signal(int, int, str) # step, total_steps, description
    load_cancelled = Signal()
    cancelled = Signal()                     # Alias for load_cancelled

    def __init__(self, service: AnalyticsService, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._service = service
        self._current_generation: int = 0
        self._active_worker: Optional[AnalyticsCoordinatorWorker] = None
        self._pending_context: Optional[AnalyticsContext] = None
        self._is_shutting_down: bool = False

    @property
    def current_generation(self) -> int:
        return self._current_generation

    @property
    def active_worker(self) -> Optional[AnalyticsCoordinatorWorker]:
        return self._active_worker

    def refresh(self, context: AnalyticsContext) -> int:
        """
        Request dashboard snapshot calculation for given context.
        Implements Single-Active Worker with queue-of-1 coalescing:
        If a worker is active, cancels it and queues latest context.
        """
        if self._is_shutting_down or AbandonedWorkerReaper.is_shutting_down():
            return -1

        if self._active_worker is not None and not self._active_worker.isFinished():
            # Coalesce into pending queue of 1 (§2.1)
            self._pending_context = context
            self._active_worker.cancel()
            return self._current_generation + 1

        self._current_generation += 1
        gen = self._current_generation
        if not self._dispatch_worker(context, gen):
            return -1
        return gen

    def _dispatch_worker(self, context: AnalyticsContext, gen: int) -> bool:
        if self._is_shutting_down or AbandonedWorkerReaper.is_shutting_down():
            return False

        # Parent MUST be None to prevent PySide6 crash upon coordinator destruction (§5.1)
        worker = AnalyticsCoordinatorWorker(
            service=self._service,
            context=context,
            generation=gen,
            parent=None,
        )
        worker.snapshot_ready.connect(self._on_snapshot_ready)
        worker.snapshot_failed.connect(self._on_snapshot_failed)
        worker.snapshot_cancelled.connect(self._on_snapshot_cancelled)
        worker.progress_updated.connect(self._on_progress_updated)
        worker.finished.connect(lambda: self._on_worker_finished(worker))

        self._active_worker = worker
        try:
            AbandonedWorkerReaper.register_and_start(worker)
        except RuntimeError:
            if self._active_worker is worker:
                self._active_worker = None
            if self._is_shutting_down or AbandonedWorkerReaper.is_shutting_down():
                return False
            raise
        except Exception:
            if self._active_worker is worker:
                self._active_worker = None
            raise
        return True

    def _on_progress_updated(self, gen: int, step: int, total: int, desc: str) -> None:
        if gen == self._current_generation and not self._is_shutting_down:
            self.progress_changed.emit(step, total, desc)

    def _on_snapshot_ready(self, gen: int, snapshot: AnalyticsDashboardSnapshot) -> None:
        if gen == self._current_generation and not self._is_shutting_down:
            self.data_loaded.emit(snapshot)

    def _on_snapshot_failed(self, gen: int, error_msg: str, error_tier: str, raw_code: int) -> None:
        if gen == self._current_generation and not self._is_shutting_down:
            self.load_failed.emit(error_msg, error_tier, raw_code)
            self.error_occurred.emit(error_msg, error_tier, raw_code)

    def _on_snapshot_cancelled(self, gen: int) -> None:
        if gen == self._current_generation and not self._is_shutting_down:
            self.load_cancelled.emit()
            self.cancelled.emit()

    def _on_worker_finished(self, worker: AnalyticsCoordinatorWorker) -> None:
        if self._active_worker is worker:
            self._active_worker = None
            if (
                self._pending_context is not None
                and not self._is_shutting_down
                and not AbandonedWorkerReaper.is_shutting_down()
            ):
                ctx = self._pending_context
                self._pending_context = None
                self._current_generation += 1
                self._dispatch_worker(ctx, self._current_generation)

    def cancel_active(self) -> None:
        """Cancel active worker and clear pending request."""
        if self._active_worker is not None:
            self._active_worker.cancel()
        self._pending_context = None

    def shutdown(self, timeout_ms: int = 500) -> None:
        """
        Safely shut down the coordinator without QThread.terminate().
        If active worker does not complete within timeout_ms, marks as abandoned in reaper.
        """
        self._is_shutting_down = True
        self._pending_context = None
        if self._active_worker is not None:
            worker = self._active_worker
            worker.cancel()
            if not worker.wait(timeout_ms):
                AbandonedWorkerReaper.mark_abandoned(worker)
            self._active_worker = None
