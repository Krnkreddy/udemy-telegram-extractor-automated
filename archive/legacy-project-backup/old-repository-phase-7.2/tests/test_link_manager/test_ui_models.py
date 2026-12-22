"""
tests/test_link_manager/test_ui_models.py
=========================================

Tests for virtualized Qt TableModel, FilterProxyModel, and large list performance.
"""

from __future__ import annotations

import time
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from udemy_link_manager.models import LinkItem, LinkStatus
from udemy_link_manager.ui.filter_proxy_model import LinkFilterProxyModel
from udemy_link_manager.ui.link_table_model import COLUMNS, LinkTableModel


# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py


@pytest.fixture
def sample_items():
    return [
        LinkItem(
            index=1,
            original_url="https://www.udemy.com/course/python-masterclass/?couponCode=FREE100",
            canonical_url="https://www.udemy.com/course/python-masterclass/?couponCode=FREE100",
            course_slug="python-masterclass",
            coupon_code="FREE100",
            status=LinkStatus.REMAINING,
            source="permanent",
        ),
        LinkItem(
            index=2,
            original_url="https://www.udemy.com/course/javascript-basics/",
            canonical_url="https://www.udemy.com/course/javascript-basics/",
            course_slug="javascript-basics",
            coupon_code=None,
            status=LinkStatus.OPENED,
            source="permanent",
            last_opened_at="2026-11-23T10:30:00",
        ),
        LinkItem(
            index=3,
            original_url="https://www.udemy.com/course/broken-link/",
            canonical_url="https://www.udemy.com/course/broken-link/",
            course_slug="broken-link",
            coupon_code=None,
            status=LinkStatus.FAILED,
            source="permanent",
            error_message="Network timeout",
        ),
        LinkItem(
            index=4,
            original_url="https://www.udemy.com/course/skipped-link/",
            canonical_url="https://www.udemy.com/course/skipped-link/",
            course_slug="skipped-link",
            coupon_code=None,
            status=LinkStatus.SKIPPED,
            source="permanent",
        ),
    ]


class TestLinkTableModel:
    """Unit tests for virtualized table model."""

    def test_model_dimensions_and_headers(self, qapp, sample_items):
        model = LinkTableModel()
        model.set_items(sample_items)

        assert model.rowCount() == 4
        assert model.columnCount() == len(COLUMNS)
        assert model.headerData(0, Qt.Horizontal) == "#"
        assert model.headerData(1, Qt.Horizontal) == "Course Name"
        assert model.headerData(2, Qt.Horizontal) == "Coupon Code"
        assert model.headerData(3, Qt.Horizontal) == "Status"

    def test_model_data_display(self, qapp, sample_items):
        model = LinkTableModel()
        model.set_items(sample_items)

        # Row 0 (Remaining)
        idx_name = model.index(0, 1)
        assert model.data(idx_name, Qt.DisplayRole) == "Python Masterclass"

        idx_coupon = model.index(0, 2)
        assert model.data(idx_coupon, Qt.DisplayRole) == "FREE100"

        idx_status = model.index(0, 3)
        assert model.data(idx_status, Qt.DisplayRole) == "Remaining"

        # Row 1 (Opened)
        idx_opened_at = model.index(1, 5)
        assert "2026-11-23 10:30:00" in model.data(idx_opened_at, Qt.DisplayRole)

        # Row 2 (Failed error)
        idx_error = model.index(2, 6)
        assert model.data(idx_error, Qt.DisplayRole) == "Network timeout"

    def test_large_list_performance(self, qapp):
        """Proves that loading and accessing 6,000+ items in model executes instantaneously."""
        items = []
        for i in range(1, 7001):
            items.append(
                LinkItem(
                    index=i,
                    original_url=f"https://www.udemy.com/course/course-{i}/",
                    canonical_url=f"https://www.udemy.com/course/course-{i}/",
                    course_slug=f"course-{i}",
                    coupon_code=None,
                    status=LinkStatus.REMAINING,
                    source="permanent",
                )
            )

        model = LinkTableModel()
        t0 = time.perf_counter()
        model.set_items(items)
        elapsed_set = time.perf_counter() - t0

        # Setting 7,000 items should take less than 0.1s
        assert elapsed_set < 0.1
        assert model.rowCount() == 7000

        # Accessing random cells
        t1 = time.perf_counter()
        for r in (0, 1000, 3500, 6999):
            val = model.data(model.index(r, 1), Qt.DisplayRole)
            assert f"Course {r + 1}" == val
        elapsed_access = time.perf_counter() - t1
        assert elapsed_access < 0.01


class TestLinkFilterProxyModel:
    """Unit tests for status filtering and search query proxy."""

    def test_status_filtering(self, qapp, sample_items):
        model = LinkTableModel()
        model.set_items(sample_items)

        proxy = LinkFilterProxyModel()
        proxy.setSourceModel(model)

        assert proxy.rowCount() == 4

        # Filter: Remaining
        proxy.set_status_filter(LinkStatus.REMAINING)
        assert proxy.rowCount() == 1
        src_row = proxy.mapToSource(proxy.index(0, 0)).row()
        assert model.get_item(src_row).status == LinkStatus.REMAINING

        # Filter: Opened
        proxy.set_status_filter(LinkStatus.OPENED)
        assert proxy.rowCount() == 1

        # Filter: Failed
        proxy.set_status_filter(LinkStatus.FAILED)
        assert proxy.rowCount() == 1

        # Clear filter
        proxy.set_status_filter(None)
        assert proxy.rowCount() == 4

    def test_search_filtering(self, qapp, sample_items):
        model = LinkTableModel()
        model.set_items(sample_items)

        proxy = LinkFilterProxyModel()
        proxy.setSourceModel(model)

        # Search by course name
        proxy.set_search_text("python")
        assert proxy.rowCount() == 1
        src_row = proxy.mapToSource(proxy.index(0, 0)).row()
        assert model.get_item(src_row).course_slug == "python-masterclass"

        # Search by coupon code
        proxy.set_search_text("FREE100")
        assert proxy.rowCount() == 1

        # Search by non-existent term
        proxy.set_search_text("nonexistentterm")
        assert proxy.rowCount() == 0

        # Clear search
        proxy.set_search_text("")
        assert proxy.rowCount() == 4


class TestMainWindowOffline:
    """Smoke tests for MainWindow instantiation and initialization."""

    def test_main_window_offline_initialization(self, qapp, tmp_path):
        from udemy_link_manager.database.tracking_db import TrackingDatabase
        from udemy_link_manager.services.browser_service import MockBrowserLauncher
        from udemy_link_manager.ui.main_window import MainWindow

        test_db = TrackingDatabase(db_path=tmp_path / "gui_smoke.sqlite3")
        launcher = MockBrowserLauncher()
        win = MainWindow(db=test_db, launcher=launcher)
        win.show()
        qapp.processEvents()

        assert "Udemy Link Manager" in win.windowTitle()
        assert win.dashboard is not None
        assert win.table_view is not None

        # Verify buttons and controls
        assert win.btn_open_next is not None
        assert win.btn_open_selected is not None
        assert win.btn_pause is not None
        assert win.btn_stop is not None

        win.close()


class TestPhase62NumericAndChronologicalSorting:
    """Tests for CAND-03 numeric (#) and chronological (Opened At) proxy sorting."""

    @staticmethod
    def _make_item(
        index,
        slug: str,
        last_opened_at=None,
        status: LinkStatus = LinkStatus.REMAINING,
        coupon: str = "",
    ) -> LinkItem:
        return LinkItem(
            index=index,
            course_slug=slug,
            original_url=f"https://www.udemy.com/course/{slug}/",
            canonical_url=f"https://www.udemy.com/course/{slug}/",
            coupon_code=coupon or None,
            source="test.txt",
            status=status,
            last_opened_at=last_opened_at,
        )

    def _proxy_slugs(self, proxy: LinkFilterProxyModel, model: LinkTableModel) -> list[str]:
        return [
            model.get_item(proxy.mapToSource(proxy.index(r, 0)).row()).course_slug
            for r in range(proxy.rowCount())
        ]

    def test_index_column_sorts_numerically_across_digit_boundaries(self, qapp):
        model = LinkTableModel()
        proxy = LinkFilterProxyModel()
        proxy.setSourceModel(model)

        items = [
            self._make_item(100, "c100"),
            self._make_item(2, "c2"),
            self._make_item(10, "c10"),
            self._make_item(1, "c1"),
            self._make_item(20, "c20"),
            self._make_item(9, "c9"),
            self._make_item(11, "c11"),
        ]
        model.set_items(items)

        # Display formatting must remain exact string representation
        assert model.data(model.index(2, 0), Qt.DisplayRole) == "10"
        assert model.data(model.index(2, 0), Qt.UserRole) == 10

        proxy.sort(0, Qt.AscendingOrder)
        assert self._proxy_slugs(proxy, model) == ["c1", "c2", "c9", "c10", "c11", "c20", "c100"]

        proxy.sort(0, Qt.DescendingOrder)
        assert self._proxy_slugs(proxy, model) == ["c100", "c20", "c11", "c10", "c9", "c2", "c1"]

    def test_index_column_handles_negative_zero_string_missing_and_invalid_deterministically(self, qapp):
        model = LinkTableModel()
        proxy = LinkFilterProxyModel()
        proxy.setSourceModel(model)

        items = [
            self._make_item(None, "missing_none"),
            self._make_item(10, "num_10"),
            self._make_item("", "missing_empty"),
            self._make_item(-3, "neg_3"),
            self._make_item("-", "missing_dash"),
            self._make_item(True, "invalid_bool"),
            self._make_item(" 2 ", "str_2"),
            self._make_item(0, "num_0"),
            self._make_item("N/A", "invalid_text"),
            self._make_item(float("nan"), "invalid_nan"),
        ]
        model.set_items(items)

        proxy.sort(0, Qt.AscendingOrder)
        asc_slugs = self._proxy_slugs(proxy, model)
        # Valid numbers sorted ascending; all missing/invalid placed after valid in source order
        assert asc_slugs == [
            "neg_3",
            "num_0",
            "str_2",
            "num_10",
            "missing_none",
            "missing_empty",
            "missing_dash",
            "invalid_bool",
            "invalid_text",
            "invalid_nan",
        ]

        # Re-set items to reset initial order, then sort descending from clean state
        model.set_items(items)
        proxy.sort(0, Qt.DescendingOrder)
        desc_slugs = self._proxy_slugs(proxy, model)
        assert desc_slugs[:4] == ["num_10", "str_2", "num_0", "neg_3"]
        assert desc_slugs[4:] == [
            "missing_none",
            "missing_empty",
            "missing_dash",
            "invalid_bool",
            "invalid_text",
            "invalid_nan",
        ]

    def test_index_column_equal_keys_preserve_source_order(self, qapp):
        model = LinkTableModel()
        proxy = LinkFilterProxyModel()
        proxy.setSourceModel(model)

        items = [
            self._make_item(5, "first_5"),
            self._make_item(10, "num_10"),
            self._make_item(5, "second_5"),
            self._make_item(2, "num_2"),
            self._make_item(5, "third_5"),
        ]
        model.set_items(items)

        proxy.sort(0, Qt.AscendingOrder)
        assert self._proxy_slugs(proxy, model) == [
            "num_2",
            "first_5",
            "second_5",
            "third_5",
            "num_10",
        ]

        model.set_items(items)
        proxy.sort(0, Qt.DescendingOrder)
        assert self._proxy_slugs(proxy, model) == [
            "num_10",
            "first_5",
            "second_5",
            "third_5",
            "num_2",
        ]

    def test_opened_at_column_sorts_chronologically_and_preserves_display_format(self, qapp):
        model = LinkTableModel()
        proxy = LinkFilterProxyModel()
        proxy.setSourceModel(model)

        items = [
            # +02:00 => 2026-03-01T08:00:00Z (earlier than 08:30Z even though local hour says 10!)
            self._make_item(1, "tz_plus2", last_opened_at="2026-03-01T10:00:00+02:00"),
            self._make_item(2, "missing_none", last_opened_at=None),
            self._make_item(3, "utc_0830_a", last_opened_at="2026-03-01T08:30:00Z"),
            self._make_item(4, "invalid_ts", last_opened_at="not-a-timestamp"),
            self._make_item(5, "utc_0830_b", last_opened_at="2026-03-01T08:30:00+00:00"),
            self._make_item(6, "feb", last_opened_at="2026-02-15T23:59:59"),
            self._make_item(7, "subsec_early", last_opened_at="2026-03-01T12:00:00.100000"),
            self._make_item(8, "subsec_late", last_opened_at="2026-03-01T12:00:00.900000"),
            self._make_item(9, "missing_dash", last_opened_at="-"),
        ]
        model.set_items(items)

        # Display formatting preserved cleanly
        assert model.data(model.index(0, 5), Qt.DisplayRole) == "2026-03-01 10:00:00"
        assert model.data(model.index(1, 5), Qt.DisplayRole) == "-"

        proxy.sort(5, Qt.AscendingOrder)
        assert self._proxy_slugs(proxy, model) == [
            "feb",
            "tz_plus2",
            "utc_0830_a",
            "utc_0830_b",
            "subsec_early",
            "subsec_late",
            "missing_none",
            "invalid_ts",
            "missing_dash",
        ]

        model.set_items(items)
        proxy.sort(5, Qt.DescendingOrder)
        assert self._proxy_slugs(proxy, model) == [
            "subsec_late",
            "subsec_early",
            "utc_0830_a",
            "utc_0830_b",
            "tz_plus2",
            "feb",
            "missing_none",
            "invalid_ts",
            "missing_dash",
        ]

    def test_other_columns_keep_text_sorting_and_work_with_filters(self, qapp):
        model = LinkTableModel()
        proxy = LinkFilterProxyModel()
        proxy.setSourceModel(model)

        items = [
            self._make_item(10, "beta-course", status=LinkStatus.REMAINING, coupon="ZZZ"),
            self._make_item(2, "alpha-course", status=LinkStatus.REMAINING, coupon="AAA"),
            self._make_item(1, "opened-course", status=LinkStatus.OPENED, coupon="MMM"),
            self._make_item(100, "gamma-course", status=LinkStatus.REMAINING, coupon="BBB"),
        ]
        model.set_items(items)

        # Text column 1 keeps alphabetical sorting
        proxy.sort(1, Qt.AscendingOrder)
        assert self._proxy_slugs(proxy, model) == [
            "alpha-course",
            "beta-course",
            "gamma-course",
            "opened-course",
        ]

        # Numeric sort combined with status filter
        proxy.set_status_filter(LinkStatus.REMAINING)
        proxy.sort(0, Qt.AscendingOrder)
        assert self._proxy_slugs(proxy, model) == ["alpha-course", "beta-course", "gamma-course"]

        proxy.sort(0, Qt.DescendingOrder)
        assert self._proxy_slugs(proxy, model) == ["gamma-course", "beta-course", "alpha-course"]

    def test_main_window_sorting_preserves_row_selection_and_action_targeting(self, qapp, tmp_path):
        from PySide6.QtCore import QItemSelectionModel
        from udemy_link_manager.database.tracking_db import TrackingDatabase
        from udemy_link_manager.services.browser_service import MockBrowserLauncher
        from udemy_link_manager.ui.main_window import MainWindow

        links_file = tmp_path / "links.txt"
        urls = [f"https://www.udemy.com/course/course-{n}/?couponCode=CODE{n}" for n in range(1, 13)]
        links_file.write_text("\n".join(urls) + "\n", encoding="utf-8")

        db = TrackingDatabase(db_path=tmp_path / "sort_ui.sqlite3")
        db.set_setting("last_source_type", "custom")
        db.set_setting("last_custom_path", str(links_file))

        win = MainWindow(db=db, launcher=MockBrowserLauncher())
        win.show()
        qapp.processEvents()

        # Sort column 0 ascending -> row index 9 should be #10 ("course-10"), not #2 ("course-2")
        win.table_view.sortByColumn(0, Qt.AscendingOrder)
        qapp.processEvents()

        displayed_nums = [
            win.proxy_model.data(win.proxy_model.index(r, 0), Qt.DisplayRole)
            for r in range(win.proxy_model.rowCount())
        ]
        assert displayed_nums == [str(n) for n in range(1, 13)]

        # Sort descending and select the proxy row showing #10 (at proxy row 2: 12, 11, 10)
        win.table_view.sortByColumn(0, Qt.DescendingOrder)
        qapp.processEvents()
        target_proxy_row = 2
        assert win.proxy_model.data(win.proxy_model.index(target_proxy_row, 0), Qt.DisplayRole) == "10"

        sel_model = win.table_view.selectionModel()
        sel_model.select(
            win.proxy_model.index(target_proxy_row, 0),
            QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows,
        )
        win._skip_selected_links()
        qapp.processEvents()

        status_10 = db.get_opened_status("https://www.udemy.com/course/course-10/?couponCode=CODE10")
        status_2 = db.get_opened_status("https://www.udemy.com/course/course-2/?couponCode=CODE2")
        assert status_10 is not None and status_10["opening_status"] == "skipped"
        assert status_2 is None

        win.close()

