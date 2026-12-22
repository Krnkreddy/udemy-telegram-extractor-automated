"""
udemy_link_manager/ui/filter_proxy_model.py — Fast Search & Status Filter
========================================================================

Subclasses QSortFilterProxyModel to provide instantaneous, responsive filtering
by search term, status category, favorites, collections, and tags without re-allocating link lists.
"""

from __future__ import annotations

from typing import List, Optional, Set

from datetime import datetime, timezone
import math
from typing import Any

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt

from udemy_link_manager.models import LinkItem, LinkStatus
from udemy_link_manager.services.tag_service import parse_tags


def _extract_sort_value(index: QModelIndex) -> Any:
    """Return raw UserRole sort key when provided, falling back to DisplayRole."""
    raw = index.data(Qt.UserRole)
    if raw is None:
        raw = index.data(Qt.DisplayRole)
    return raw


def _parse_numeric_sort_key(value: Any) -> Optional[int | float]:
    """Parse an integer/float sort key; return None for missing/invalid/non-finite values."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        text = value.strip()
        if not text or text == "-" or "_" in text:
            return None
        try:
            return int(text)
        except ValueError:
            pass
        try:
            num = float(text)
            return num if math.isfinite(num) else None
        except ValueError:
            return None
    return None


def _parse_timestamp_sort_key(value: Any) -> Optional[datetime]:
    """Parse an ISO timestamp into a UTC-aware datetime; return None if missing/invalid."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text in {"-", "N/A", "null", "None"}:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class LinkFilterProxyModel(QSortFilterProxyModel):
    """Filters links by status, search keyword, favorites, collections, and tags."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._status_filter: Optional[LinkStatus] = None
        self._search_text: str = ""
        self._favorite_only: bool = False
        self._collection_allowed_urls: Optional[Set[str]] = None
        self._tag_filter: Optional[str] = None

    def _compare_optional_keys(self, left_key: Any, right_key: Any) -> bool:
        """Compare parsed sort keys with missing values placed last in both sort orders."""
        if left_key is None and right_key is None:
            return False
        if left_key is None:
            return self.sortOrder() == Qt.DescendingOrder
        if right_key is None:
            return self.sortOrder() == Qt.AscendingOrder
        return left_key < right_key

    def lessThan(self, source_left: QModelIndex, source_right: QModelIndex) -> bool:
        """Sort column 0 (#) numerically and column 5 (Opened At) chronologically."""
        col = source_left.column()
        if col == 0:
            left_key = _parse_numeric_sort_key(_extract_sort_value(source_left))
            right_key = _parse_numeric_sort_key(_extract_sort_value(source_right))
            return self._compare_optional_keys(left_key, right_key)
        if col == 5:
            left_key = _parse_timestamp_sort_key(_extract_sort_value(source_left))
            right_key = _parse_timestamp_sort_key(_extract_sort_value(source_right))
            return self._compare_optional_keys(left_key, right_key)
        return super().lessThan(source_left, source_right)

    def _invalidate(self) -> None:
        """Invalidate filter cleanly across Qt versions."""
        if hasattr(self, "invalidate"):
            self.invalidate()
        else:
            self.invalidateFilter()

    def set_status_filter(self, status: Optional[LinkStatus]) -> None:
        """Filter by status (None = show all)."""
        if self._status_filter != status:
            self._status_filter = status
            self._invalidate()

    def set_search_text(self, text: str) -> None:
        """Filter by search query (case-insensitive substring match)."""
        clean = text.strip().lower()
        if self._search_text != clean:
            self._search_text = clean
            self._invalidate()

    def set_favorite_filter(self, enabled: bool) -> None:
        """Filter to show only starred/favorite courses."""
        if self._favorite_only != enabled:
            self._favorite_only = enabled
            self._invalidate()

    def set_collection_filter(self, allowed_urls: Optional[Set[str] | List[str]]) -> None:
        """Filter to show only links belonging to a specific collection (None = no filter)."""
        urls_set = set(allowed_urls) if allowed_urls is not None else None
        if self._collection_allowed_urls != urls_set:
            self._collection_allowed_urls = urls_set
            self._invalidate()

    def set_tag_filter(self, tag: Optional[str]) -> None:
        """Filter to show links having a specific tag (None = no filter)."""
        clean = tag.strip().lower() if tag else None
        if self._tag_filter != clean:
            self._tag_filter = clean
            self._invalidate()

    def clear_all_filters(self) -> None:
        """Reset all filtering dimensions."""
        self._status_filter = None
        self._search_text = ""
        self._favorite_only = False
        self._collection_allowed_urls = None
        self._tag_filter = None
        self._invalidate()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if not hasattr(model, "get_item"):
            return super().filterAcceptsRow(source_row, source_parent)

        item: Optional[LinkItem] = model.get_item(source_row)
        if not item:
            return False

        # Status check
        if self._status_filter is not None:
            if item.status != self._status_filter:
                return False

        # Favorite filter check
        if self._favorite_only:
            if not item.is_favorite:
                return False

        # Collection filter check
        if self._collection_allowed_urls is not None:
            if item.canonical_url not in self._collection_allowed_urls:
                return False

        # Tag filter check
        if self._tag_filter:
            item_tags = [t.lower() for t in parse_tags(item.tags)]
            if self._tag_filter not in item_tags:
                return False

        # Search keyword check
        if self._search_text:
            query = self._search_text
            # Match course display name
            if query in item.display_name.lower():
                return True
            # Match original URL
            if query in item.original_url.lower():
                return True
            # Match coupon code
            if item.coupon_code and query in item.coupon_code.lower():
                return True
            # Match tags
            if item.tags and query in item.tags.lower():
                return True
            # Match notes
            if item.notes and query in item.notes.lower():
                return True
            # Match error message
            if item.error_message and query in item.error_message.lower():
                return True
            return False

        return True
