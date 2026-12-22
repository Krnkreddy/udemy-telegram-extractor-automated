"""
tests/test_link_manager/test_phase6_2_bulk_unskip_ui.py
=====================================================
Phase 6.2 (CAND-03 + CAND-04) MainWindow UI and integration tests covering:
- Bulk unskip toolbar button and multi-select context menu action
- Mixed, empty, non-skipped-only, sorted, and filtered selections
- DB error rollback consistency and reload persistence
- Preservation of existing bulk-skip behavior
"""

from __future__ import annotations

from pathlib import Path
from typing import List

from PySide6.QtCore import QItemSelectionModel, QPoint, Qt
from PySide6.QtWidgets import QMenu, QMessageBox

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import LinkStatus
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.services.link_normalizer import canonicalize_url
from udemy_link_manager.ui.main_window import MainWindow


def _build_window(tmp_path: Path, count: int = 6) -> tuple[MainWindow, TrackingDatabase, List[str]]:
    links_file = tmp_path / "custom_links.txt"
    urls = [f"https://www.udemy.com/course/item-{i}/?couponCode=C{i}" for i in range(1, count + 1)]
    links_file.write_text("\n".join(urls) + "\n", encoding="utf-8")

    db = TrackingDatabase(db_path=tmp_path / "bulk_unskip_ui.sqlite3")
    db.set_setting("last_source_type", "custom")
    db.set_setting("last_custom_path", str(links_file))

    canonical_urls = [canonicalize_url(u) for u in urls]
    return MainWindow(db=db, launcher=MockBrowserLauncher()), db, canonical_urls


def _select_source_rows(win: MainWindow, src_rows: List[int]) -> None:
    sel_model = win.table_view.selectionModel()
    sel_model.clearSelection()
    for src_row in src_rows:
        src_idx = win.table_model.index(src_row, 0)
        proxy_idx = win.proxy_model.mapFromSource(src_idx)
        assert proxy_idx.isValid(), f"Source row {src_row} not visible in proxy"
        sel_model.select(proxy_idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)


def _select_proxy_rows(win: MainWindow, proxy_rows: List[int]) -> None:
    sel_model = win.table_view.selectionModel()
    sel_model.clearSelection()
    for p_row in proxy_rows:
        proxy_idx = win.proxy_model.index(p_row, 0)
        assert proxy_idx.isValid(), f"Proxy row {p_row} out of range"
        sel_model.select(proxy_idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)


class TestPhase62BulkUnskipUI:
    """End-to-end UI tests for CAND-04 bulk unskip and CAND-03 sort interaction."""

    def test_toolbar_button_unskips_single_and_multiple_skipped_links(self, qapp, tmp_path):
        win, db, canonical = _build_window(tmp_path, count=5)
        try:
            for url in canonical[:4]:
                db.record_skipped(url, url, "custom_links.txt")
            win.reload_current_source()
            win.show()
            qapp.processEvents()

            assert hasattr(win, "btn_unskip_selected")
            assert win.batch_manager.stats.skipped == 4
            assert win.batch_manager.stats.remaining == 1

            # 1) Single skipped row via toolbar button
            _select_source_rows(win, [0])
            win.btn_unskip_selected.click()
            qapp.processEvents()

            assert db.get_opened_status(canonical[0]) is None
            assert win.table_model.get_item(0).status == LinkStatus.REMAINING
            assert win.batch_manager.stats.skipped == 3
            assert win.batch_manager.stats.remaining == 2
            assert "Remaining" in win.status_bar.currentMessage()

            # 2) Multiple skipped rows via toolbar button (leave row 3 skipped)
            _select_source_rows(win, [1, 2])
            win.btn_unskip_selected.click()
            qapp.processEvents()

            assert db.get_opened_status(canonical[1]) is None
            assert db.get_opened_status(canonical[2]) is None
            assert db.get_opened_status(canonical[3])["opening_status"] == "skipped"
            assert win.table_model.get_item(1).status == LinkStatus.REMAINING
            assert win.table_model.get_item(2).status == LinkStatus.REMAINING
            assert win.table_model.get_item(3).status == LinkStatus.SKIPPED
            assert win.batch_manager.stats.skipped == 1
            assert win.batch_manager.stats.remaining == 4

            # Reloading from DB persists the unskipped statuses
            win.reload_current_source()
            qapp.processEvents()
            assert win.batch_manager.stats.skipped == 1
            assert win.batch_manager.stats.remaining == 4
        finally:
            win.close()

    def test_mixed_selection_unskips_only_skipped_rows_and_preserves_selection(self, qapp, tmp_path):
        win, db, canonical = _build_window(tmp_path, count=5)
        try:
            # 0: SKIPPED, 1: OPENED, 2: FAILED, 3: SKIPPED, 4: REMAINING
            db.record_skipped(canonical[0], canonical[0], "custom_links.txt")
            db.record_launch_success(canonical[1], canonical[1], "custom_links.txt")
            db.record_launch_failure(canonical[2], canonical[2], "custom_links.txt", "timeout")
            db.record_skipped(canonical[3], canonical[3], "custom_links.txt")
            win.reload_current_source()
            win.show()
            qapp.processEvents()

            _select_source_rows(win, [0, 1, 2, 3, 4])
            win.btn_unskip_selected.click()
            qapp.processEvents()

            assert win.table_model.get_item(0).status == LinkStatus.REMAINING
            assert win.table_model.get_item(1).status == LinkStatus.OPENED
            assert win.table_model.get_item(2).status == LinkStatus.FAILED
            assert win.table_model.get_item(3).status == LinkStatus.REMAINING
            assert win.table_model.get_item(4).status == LinkStatus.REMAINING

            assert db.get_opened_status(canonical[0]) is None
            assert db.get_opened_status(canonical[1])["opening_status"] == "launch_requested"
            assert db.get_opened_status(canonical[2])["opening_status"] == "launch_failed"
            assert db.get_opened_status(canonical[3]) is None

            assert win.batch_manager.stats.skipped == 0
            assert win.batch_manager.stats.opened == 1
            assert win.batch_manager.stats.failed == 1
            assert win.batch_manager.stats.remaining == 3
            assert "2 links" in win.status_bar.currentMessage()
            assert "non-skipped unchanged" in win.status_bar.currentMessage()

            # Selection remains intact on the unfiltered table
            selected_src_rows = sorted(
                win.proxy_model.mapToSource(idx).row()
                for idx in win.table_view.selectionModel().selectedRows()
            )
            assert selected_src_rows == [0, 1, 2, 3, 4]
        finally:
            win.close()

    def test_empty_and_non_skipped_selections_do_not_call_db(self, qapp, tmp_path, monkeypatch):
        win, db, canonical = _build_window(tmp_path, count=3)
        try:
            db.record_launch_success(canonical[0], canonical[0], "custom_links.txt")
            win.reload_current_source()
            win.show()
            qapp.processEvents()

            db_calls = []
            monkeypatch.setattr(db, "record_bulk_unskipped", lambda urls: db_calls.append(list(urls)) or 0)

            # Empty selection
            win.table_view.selectionModel().clearSelection()
            win.btn_unskip_selected.click()
            qapp.processEvents()
            assert db_calls == []
            assert "No links selected" in win.status_bar.currentMessage()

            # Selection containing only OPENED + REMAINING
            _select_source_rows(win, [0, 1])
            win.btn_unskip_selected.click()
            qapp.processEvents()
            assert db_calls == []
            assert "No skipped links in selection" in win.status_bar.currentMessage()
        finally:
            win.close()

    def test_context_menu_offers_bulk_unskip_when_skipped_present(self, qapp, tmp_path, monkeypatch):
        win, db, canonical = _build_window(tmp_path, count=4)
        try:
            db.record_skipped(canonical[0], canonical[0], "custom_links.txt")
            db.record_skipped(canonical[1], canonical[1], "custom_links.txt")
            db.record_launch_success(canonical[2], canonical[2], "custom_links.txt")
            win.reload_current_source()
            win.show()
            qapp.processEvents()

            captured_actions: list[str] = []

            class FakeMenu(QMenu):
                def exec(self, *args, **kwargs):
                    captured_actions.clear()
                    for act in self.actions():
                        if act.text():
                            captured_actions.append(act.text())
                    for act in self.actions():
                        if "Remove Skipped Status" in act.text():
                            act.trigger()
                            return act
                    return None

            monkeypatch.setattr("udemy_link_manager.ui.main_window.QMenu", FakeMenu)

            # 1) Mixed selection (2 skipped + 1 opened): action shown & triggers bulk unskip
            _select_source_rows(win, [0, 1, 2])
            win._on_table_context_menu(QPoint(5, 5))
            qapp.processEvents()

            assert "Mark 3 Links as Skipped" in captured_actions
            assert "Remove Skipped Status (2)" in captured_actions
            assert db.get_opened_status(canonical[0]) is None
            assert db.get_opened_status(canonical[1]) is None
            assert db.get_opened_status(canonical[2])["opening_status"] == "launch_requested"
            assert win.batch_manager.stats.skipped == 0
            assert win.batch_manager.stats.remaining == 3

            # 2) Selection with zero skipped rows: no bulk unskip entry
            _select_source_rows(win, [2, 3])
            win._on_table_context_menu(QPoint(5, 5))
            qapp.processEvents()
            assert "Mark 2 Links as Skipped" in captured_actions
            assert not any("Remove Skipped Status" in text for text in captured_actions)
        finally:
            win.close()

    def test_bulk_unskip_on_sorted_and_filtered_table_updates_exact_rows(self, qapp, tmp_path):
        win, db, canonical = _build_window(tmp_path, count=12)
        try:
            # Indices (1-based #): mark #2, #5, #10, #11 as SKIPPED
            for num in (2, 5, 10, 11):
                url = canonical[num - 1]
                db.record_skipped(url, url, "custom_links.txt")

            win.reload_current_source()
            win.show()
            qapp.processEvents()

            # Filter to Skipped only and sort column 0 (#) descending: [11, 10, 5, 2]
            win._set_filter(LinkStatus.SKIPPED)
            win.table_view.sortByColumn(0, Qt.DescendingOrder)
            qapp.processEvents()

            visible_nums = [
                win.proxy_model.data(win.proxy_model.index(r, 0), Qt.DisplayRole)
                for r in range(win.proxy_model.rowCount())
            ]
            assert visible_nums == ["11", "10", "5", "2"]

            # Select proxy rows 1 (#10) and 3 (#2) — even though proxy row 1 disappears first!
            _select_proxy_rows(win, [1, 3])
            win.btn_unskip_selected.click()
            qapp.processEvents()

            assert db.get_opened_status(canonical[9]) is None  # #10 unskipped
            assert db.get_opened_status(canonical[1]) is None  # #2 unskipped
            assert db.get_opened_status(canonical[10])["opening_status"] == "skipped"  # #11 untouched
            assert db.get_opened_status(canonical[4])["opening_status"] == "skipped"   # #5 untouched

            remaining_visible = [
                win.proxy_model.data(win.proxy_model.index(r, 0), Qt.DisplayRole)
                for r in range(win.proxy_model.rowCount())
            ]
            assert remaining_visible == ["11", "5"]
        finally:
            win.close()

    def test_bulk_unskip_db_failure_keeps_model_and_stats_consistent(self, qapp, tmp_path, monkeypatch):
        win, db, canonical = _build_window(tmp_path, count=3)
        try:
            for url in canonical[:2]:
                db.record_skipped(url, url, "custom_links.txt")
            win.reload_current_source()
            win.show()
            qapp.processEvents()

            warnings = []
            monkeypatch.setattr(
                QMessageBox,
                "warning",
                lambda *args, **kwargs: warnings.append(args) or QMessageBox.Ok,
            )
            monkeypatch.setattr(
                win.db,
                "record_bulk_unskipped",
                lambda urls: (_ for _ in ()).throw(RuntimeError("simulated disk error")),
            )

            _select_source_rows(win, [0, 1])
            win.btn_unskip_selected.click()
            qapp.processEvents()

            assert len(warnings) == 1
            assert win.table_model.get_item(0).status == LinkStatus.SKIPPED
            assert win.table_model.get_item(1).status == LinkStatus.SKIPPED
            assert win.batch_manager.stats.skipped == 2
            assert win.batch_manager.stats.remaining == 1
            assert db.get_opened_status(canonical[0])["opening_status"] == "skipped"
            assert db.get_opened_status(canonical[1])["opening_status"] == "skipped"
        finally:
            win.close()

    def test_existing_bulk_skip_semantics_preserved(self, qapp, tmp_path):
        win, db, canonical = _build_window(tmp_path, count=4)
        try:
            win.show()
            qapp.processEvents()

            _select_source_rows(win, [0, 2])
            win.btn_skip_selected.click()
            qapp.processEvents()

            assert db.get_opened_status(canonical[0])["opening_status"] == "skipped"
            assert db.get_opened_status(canonical[1]) is None
            assert db.get_opened_status(canonical[2])["opening_status"] == "skipped"
            assert win.batch_manager.stats.skipped == 2
            assert win.batch_manager.stats.remaining == 2
        finally:
            win.close()
