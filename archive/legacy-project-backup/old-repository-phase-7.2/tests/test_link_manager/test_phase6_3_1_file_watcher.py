"""
tests/test_link_manager/test_phase6_3_1_file_watcher.py
=======================================================
Deterministic tests for CAND-05: Scraper file watcher, nonintrusive reload
banner, and safe snapshot reload semantics.
"""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import List

import pytest
from PySide6.QtCore import QEventLoop, QItemSelectionModel, QThread, QTimer, Qt

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import LinkStatus
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.services.file_watcher import (
    FileFingerprint,
    ScraperFileWatcher,
    probe_file_fingerprint,
    resolve_authoritative_paths,
)
from udemy_link_manager.services.link_loader import LinkLoader, SourceLoadError
from udemy_link_manager.services.link_normalizer import canonicalize_url
from udemy_link_manager.ui.main_window import MainWindow


def _wait_until(app, predicate, timeout_ms: int = 2500) -> bool:
    """Process Qt events deterministically until predicate() holds or timeout expires."""
    if predicate():
        return True
    loop = QEventLoop()
    poll_timer = QTimer()
    poll_timer.setInterval(15)
    timeout_timer = QTimer()
    timeout_timer.setSingleShot(True)

    def _check():
        if predicate():
            loop.quit()

    poll_timer.timeout.connect(_check)
    timeout_timer.timeout.connect(loop.quit)
    poll_timer.start()
    timeout_timer.start(timeout_ms)
    loop.exec()
    poll_timer.stop()
    timeout_timer.stop()
    return bool(predicate())


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_url(n: int) -> str:
    return f"https://www.udemy.com/course/course-{n}/?couponCode=C{n}"


def _build_custom_window(
    tmp_path: Path,
    urls: List[str],
    *,
    filename: str = "udemy_links.txt",
    debounce_ms: int = 50,
) -> tuple[MainWindow, TrackingDatabase, Path]:
    links_file = tmp_path / filename
    links_file.write_text("\n".join(urls) + ("\n" if urls else ""), encoding="utf-8")

    db = TrackingDatabase(db_path=tmp_path / "watcher_test.sqlite3")
    db.set_setting("last_source_type", "custom")
    db.set_setting("last_custom_path", str(links_file))

    win = MainWindow(db=db, launcher=MockBrowserLauncher())
    win.source_watcher._debounce_ms = debounce_ms
    win.source_watcher._debounce_timer.setInterval(debounce_ms)
    return win, db, links_file


class TestAuthoritativeWatcherService:
    """Unit tests for ScraperFileWatcher and authoritative path scoping."""

    def test_authoritative_resolution_monitors_only_udemy_links_by_default(self, tmp_path):
        perm = tmp_path / "udemy_links.txt"
        latest = tmp_path / "latest_run_links.txt"
        custom = tmp_path / "custom.txt"

        assert resolve_authoritative_paths("permanent", None, perm, latest) == [perm]
        assert resolve_authoritative_paths("latest_run", None, perm, latest) == [latest]
        assert resolve_authoritative_paths("combined", None, perm, latest) == [perm, latest]
        assert resolve_authoritative_paths("custom", custom, perm, latest) == [custom]

    def test_sibling_files_in_same_directory_never_trigger_false_notifications(self, qapp, tmp_path):
        perm = tmp_path / "udemy_links.txt"
        latest = tmp_path / "latest_run_links.txt"
        checkpoint = tmp_path / "seen_messages.json"
        perm.write_text(_make_url(1) + "\n", encoding="utf-8")
        latest.write_text("", encoding="utf-8")
        checkpoint.write_text("{}", encoding="utf-8")

        watcher = ScraperFileWatcher(debounce_ms=40)
        events = []
        watcher.source_changed.connect(lambda kind, paths: events.append((kind, list(paths))))
        watcher.set_targets(resolve_authoritative_paths("permanent", None, perm, latest))
        try:
            # Sibling writes in identical folder must be ignored completely
            latest.write_text(_make_url(99) + "\n", encoding="utf-8")
            checkpoint.write_text('{"seen": [1, 2, 3]}', encoding="utf-8")
            (tmp_path / "scratch.tmp").write_text("temp data", encoding="utf-8")

            assert not _wait_until(qapp, lambda: len(events) > 0, timeout_ms=250)
            assert events == []

            # Actual modification to authoritative file triggers once
            perm.write_text(_make_url(1) + "\n" + _make_url(2) + "\n", encoding="utf-8")
            assert _wait_until(qapp, lambda: len(events) == 1, timeout_ms=2000)
            assert events[0][0] == "modified"
        finally:
            watcher.stop()

    def test_debounce_coalesces_burst_writes_and_deduplicates_identical_events(self, qapp, tmp_path):
        target = tmp_path / "udemy_links.txt"
        target.write_text(_make_url(1) + "\n", encoding="utf-8")

        watcher = ScraperFileWatcher(debounce_ms=100)
        events = []
        watcher.source_changed.connect(lambda kind, paths: events.append((kind, list(paths))))
        watcher.set_targets([target])
        try:
            # Rapid consecutive writes must coalesce to one notification
            for n in range(2, 7):
                with target.open("a", encoding="utf-8") as f:
                    f.write(_make_url(n) + "\n")
                qapp.processEvents()

            assert _wait_until(qapp, lambda: len(events) == 1, timeout_ms=2000)

            # Replaying duplicate OS signals for unchanged content produces zero extra events
            watcher._on_file_changed(str(target))
            watcher._on_directory_changed(str(target.parent))
            assert not _wait_until(qapp, lambda: len(events) > 1, timeout_ms=250)
            assert len(events) == 1
        finally:
            watcher.stop()

    def test_atomic_replace_reregisters_watch_and_detects_subsequent_write(self, qapp, tmp_path):
        target = tmp_path / "udemy_links.txt"
        target.write_text(_make_url(1) + "\n", encoding="utf-8")

        watcher = ScraperFileWatcher(debounce_ms=40)
        events = []
        watcher.source_changed.connect(lambda kind, paths: events.append((kind, list(paths))))
        watcher.set_targets([target])
        try:
            tmp_swap = tmp_path / "udemy_links.txt.tmp"
            tmp_swap.write_text(_make_url(1) + "\n" + _make_url(2) + "\n", encoding="utf-8")
            for attempt in range(5):
                try:
                    os.replace(tmp_swap, target)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    qapp.processEvents()
                    time.sleep(0.02)

            assert _wait_until(qapp, lambda: len(events) == 1, timeout_ms=2000)
            assert any(
                os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(str(target)))
                for p in watcher.watched_files()
            )

            watcher.mark_reloaded()
            target.write_text(_make_url(1) + "\n" + _make_url(2) + "\n" + _make_url(3) + "\n", encoding="utf-8")
            assert _wait_until(qapp, lambda: len(events) == 2, timeout_ms=2000)
        finally:
            watcher.stop()

    def test_delete_and_recreate_reregisters_file_watch_safely(self, qapp, tmp_path):
        target = tmp_path / "udemy_links.txt"
        target.write_text(_make_url(1) + "\n", encoding="utf-8")

        watcher = ScraperFileWatcher(debounce_ms=40)
        events = []
        watcher.source_changed.connect(lambda kind, paths: events.append((kind, list(paths))))
        watcher.set_targets([target])
        try:
            target.unlink()
            assert _wait_until(qapp, lambda: len(events) >= 1, timeout_ms=2000)
            assert events[0][0] == "deleted"

            # Recreate file cleanly; directory watch re-establishes file monitoring
            target.write_text(_make_url(1) + "\n" + _make_url(2) + "\n", encoding="utf-8")
            assert _wait_until(qapp, lambda: any(e[0] == "recreated" for e in events), timeout_ms=2000)
            assert any(
                os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(str(target)))
                for p in watcher.watched_files()
            )

            # Subsequent write still triggers cleanly
            watcher.mark_reloaded()
            target.write_text(_make_url(1) + "\n" + _make_url(2) + "\n" + _make_url(3) + "\n", encoding="utf-8")
            assert _wait_until(qapp, lambda: events[-1][0] == "modified", timeout_ms=2000)
        finally:
            watcher.stop()

    def test_transient_lock_and_active_writer_retry_safely(self, qapp, tmp_path, monkeypatch):
        target = tmp_path / "udemy_links.txt"
        target.write_text(_make_url(1) + "\n", encoding="utf-8")

        watcher = ScraperFileWatcher(debounce_ms=20, retry_delay_ms=25, max_retries=4)
        events = []
        unavailable = []
        watcher.source_changed.connect(lambda kind, paths: events.append((kind, list(paths))))
        watcher.source_unavailable.connect(lambda p, r: unavailable.append((p, r)))
        watcher.set_targets([target])
        try:
            real_probe = probe_file_fingerprint
            attempts = {"count": 0}

            def flaky_probe(path: Path) -> FileFingerprint:
                attempts["count"] += 1
                if attempts["count"] <= 2:
                    return FileFingerprint(
                        exists=True,
                        size=10,
                        mtime_ns=1,
                        readable=False,
                        transient_busy=True,
                        error="sharing violation",
                    )
                return real_probe(path)

            monkeypatch.setattr("udemy_link_manager.services.file_watcher.probe_file_fingerprint", flaky_probe)
            target.write_text(_make_url(1) + "\n" + _make_url(2) + "\n", encoding="utf-8")
            watcher._schedule_debounced_check()

            # Watcher retries past transient lock without error and notifies once readable
            assert _wait_until(qapp, lambda: len(events) == 1, timeout_ms=2000)
            assert attempts["count"] >= 3
            assert unavailable == []

            # Exhausting retries emits source_unavailable cleanly instead of crashing
            monkeypatch.setattr(
                "udemy_link_manager.services.file_watcher.probe_file_fingerprint",
                lambda p: FileFingerprint(
                    exists=True,
                    readable=False,
                    transient_busy=True,
                    error="locked permanently",
                ),
            )
            watcher.mark_reloaded()
            watcher._schedule_debounced_check()
            assert _wait_until(qapp, lambda: len(unavailable) == 1, timeout_ms=2000)
            assert "locked permanently" in unavailable[0][1]
        finally:
            watcher.stop()


class TestPhase631MainWindowBannerAndReload:
    """End-to-end UI tests for reload banner, user reload, data preservation, and cleanup."""

    def test_banner_detection_no_mutation_dismiss_and_subsequent_change(self, qapp, tmp_path):
        urls = [_make_url(1), _make_url(2)]
        win, db, links_file = _build_custom_window(tmp_path, urls)
        try:
            win.show()
            qapp.processEvents()
            assert win.reload_banner.isVisible() is False

            # Track thread ownership of watcher notifications
            callback_threads = []
            win.source_watcher.source_changed.connect(
                lambda *_: callback_threads.append(QThread.currentThread())
            )

            # External append
            links_file.write_text("\n".join(urls + [_make_url(3)]) + "\n", encoding="utf-8")
            file_hash_after_write = _file_sha256(links_file)
            db_before = db.get_all_opened_map()

            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)
            assert callback_threads and callback_threads[0] == qapp.thread()
            assert win.table_model.rowCount() == 2  # Not auto-reloaded behind user's back
            assert _file_sha256(links_file) == file_hash_after_write
            assert db.get_all_opened_map() == db_before

            # Multiple redundant events while banner visible/dismissed keep single state cleanly
            win.source_watcher._on_file_changed(str(links_file))
            win.source_watcher._on_directory_changed(str(links_file.parent))
            qapp.processEvents()

            # Banner is non-blocking: table selection/sorting still works while banner visible
            win.table_view.sortByColumn(0, Qt.DescendingOrder)
            assert win.proxy_model.data(win.proxy_model.index(0, 0), Qt.DisplayRole) == "2"

            # Dismiss hides banner; redundant events for same state do NOT re-open it
            win.btn_banner_dismiss.click()
            qapp.processEvents()
            assert win.reload_banner.isVisible() is False
            win.source_watcher._on_file_changed(str(links_file))
            assert not _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=200)
            assert win.reload_banner.isVisible() is False

            # Subsequent distinct modification re-displays banner
            links_file.write_text("\n".join(urls + [_make_url(3), _make_url(4)]) + "\n", encoding="utf-8")
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)
        finally:
            win.close()

    def test_reload_preserves_tracking_curation_duplicates_removed_links_sort_and_selection(
        self, qapp, tmp_path
    ):
        u1, u2, u3, u4 = (_make_url(1), _make_url(2), _make_url(3), _make_url(4))
        c1 = canonicalize_url(u1)
        c2 = canonicalize_url(u2)
        c3 = canonicalize_url(u3)

        win, db, links_file = _build_custom_window(tmp_path, [u1, u2, u3])
        try:
            # Pre-populate opened, skipped + favorite/tags/notes + collection + failed states
            db.record_launch_success(c1, u1, links_file.name)
            db.set_favorite(c1, True, original_url=u1, source_file=links_file.name)
            db.update_tags(c1, "python, backend", original_url=u1, source_file=links_file.name)
            db.update_notes(c1, "Great course", original_url=u1, source_file=links_file.name)
            coll_id = db.create_collection("Core")
            db.add_to_collection(coll_id, c1)

            db.record_skipped(c2, u2, links_file.name)
            db.set_favorite(c2, True, original_url=u2, source_file=links_file.name)
            db.record_launch_failure(c3, u3, links_file.name, "timeout")

            win.reload_current_source()
            win.show()
            qapp.processEvents()

            # Sort descending by # ([3, 2, 1]) and select #2 (u2) + #1 (u1)
            win.table_view.sortByColumn(0, Qt.DescendingOrder)
            sel_model = win.table_view.selectionModel()
            for row in range(win.table_model.rowCount()):
                item = win.table_model.get_item(row)
                if item.canonical_url in {c1, c2}:
                    sel_model.select(
                        win.proxy_model.mapFromSource(win.table_model.index(row, 0)),
                        QItemSelectionModel.Select | QItemSelectionModel.Rows,
                    )

            # External update:
            # - Remove u3 (its DB failed record MUST NOT be deleted!)
            # - Keep u1 and u2
            # - Add a duplicate of u1 and add new u4
            updated_lines = [u1, u2, "https://udemy.com/course/course-1/?couponCode=C1", u4]
            links_file.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")
            hash_before_reload = _file_sha256(links_file)

            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)

            # User clicks Reload Now
            win.btn_banner_reload.click()
            qapp.processEvents()

            assert win.reload_banner.isVisible() is False
            assert _file_sha256(links_file) == hash_before_reload

            items = win.table_model.get_items()
            assert [it.original_url for it in items] == updated_lines

            # Verify status, favorites, tags, notes, duplicate handling
            assert items[0].status == LinkStatus.OPENED
            assert items[0].is_favorite is True
            assert items[0].tags == "python, backend"
            assert items[0].notes == "Great course"

            assert items[1].status == LinkStatus.SKIPPED
            assert items[1].is_favorite is True

            assert items[2].status == LinkStatus.DUPLICATE
            assert items[3].status == LinkStatus.REMAINING

            assert win.batch_manager.stats.total_valid == 3
            assert win.batch_manager.stats.duplicates == 1
            assert win.batch_manager.stats.opened == 1
            assert win.batch_manager.stats.skipped == 1
            assert win.batch_manager.stats.remaining == 1

            # Removed link u3 is absent from table, yet its tracking DB record stays intact!
            removed_record = db.get_opened_status(c3)
            assert removed_record is not None and removed_record["opening_status"] == "launch_failed"
            assert c1 in db.get_collection_items(coll_id)

            # Descending sort (#4, #3, #2, #1) and selection on surviving u1, u2 preserved
            sorted_nums = [
                win.proxy_model.data(win.proxy_model.index(r, 0), Qt.DisplayRole)
                for r in range(win.proxy_model.rowCount())
            ]
            assert sorted_nums == ["4", "3", "2", "1"]

            selected_canonicals = {
                win.table_model.get_item(win.proxy_model.mapToSource(idx).row()).canonical_url
                for idx in win.table_view.selectionModel().selectedRows()
            }
            assert selected_canonicals == {c1, c2}
        finally:
            win.close()

    def test_invalid_incomplete_and_unreadable_files_preserve_existing_model(self, qapp, tmp_path, monkeypatch):
        urls = [_make_url(1), _make_url(2)]
        win, db, links_file = _build_custom_window(tmp_path, urls)
        try:
            win.show()
            qapp.processEvents()
            assert win.table_model.rowCount() == 2

            # 1) Mixed valid + invalid lines: loads valid + flags invalid cleanly
            links_file.write_text(f"{urls[0]}\nnot_a_valid_udemy_url\n", encoding="utf-8")
            assert win.reload_current_source(preserve_existing_on_error=True) is True
            assert win.table_model.rowCount() == 2
            assert win.batch_manager.stats.total_valid == 1
            assert win.batch_manager.stats.invalid == 1
            assert win.table_model.get_item(1).status == LinkStatus.INVALID

            # 2) File becomes unreadable (PermissionError / OSError) -> keeps model intact
            def fail_snapshot(*args, **kwargs):
                raise SourceLoadError("Permission denied reading file")

            monkeypatch.setattr(win.loader, "load_source_snapshot", fail_snapshot)
            assert win.reload_current_source(preserve_existing_on_error=True) is False
            assert win.table_model.rowCount() == 2
            assert win.batch_manager.stats.total_valid == 1
            assert win.reload_banner.isVisible() is True
            assert "Permission denied" in win.lbl_reload_banner.text()

            # 3) File replaced with binary / invalid UTF-8 bytes -> fails cleanly, model preserved
            monkeypatch.undo()
            links_file.write_bytes(b"\xff\xfe\x00\x00binary_corrupt")
            assert win.reload_current_source(preserve_existing_on_error=True) is False
            assert win.table_model.rowCount() == 2
            assert win.batch_manager.stats.total_valid == 1
            assert "Reload failed" in win.lbl_reload_banner.text()

            # 4) File overwritten with ONLY invalid/incomplete text -> preserves existing valid links
            links_file.write_text("incomplete_fragment\nftp://bad/course\n", encoding="utf-8")
            assert win.reload_current_source(preserve_existing_on_error=True) is False
            assert win.table_model.rowCount() == 2
            assert win.batch_manager.stats.total_valid == 1
            assert "No valid Udemy links found" in win.lbl_reload_banner.text()
        finally:
            win.close()

    def test_load_source_snapshot_rejects_missing_or_corrupt_files(self, tmp_path):
        db = TrackingDatabase(db_path=tmp_path / "loader_strict.sqlite3")
        loader = LinkLoader(db)

        missing = tmp_path / "missing.txt"
        with pytest.raises(SourceLoadError, match="not found"):
            loader.load_source_snapshot("custom", missing)

        nul_file = tmp_path / "nul.txt"
        nul_file.write_bytes(b"https://www.udemy.com/course/a/\n\x00\x01")
        with pytest.raises(SourceLoadError, match="binary"):
            loader.load_source_snapshot("custom", nul_file)

        bad_utf8 = tmp_path / "bad_utf8.txt"
        bad_utf8.write_bytes(b"\x80\x81\x82")
        with pytest.raises(SourceLoadError, match="UTF-8"):
            loader.load_source_snapshot("custom", bad_utf8)

    def test_mainwindow_close_cleans_up_watcher_handles_and_timers(self, qapp, tmp_path):
        win, db, links_file = _build_custom_window(tmp_path, [_make_url(1)])
        win.show()
        qapp.processEvents()

        assert len(win.source_watcher.watched_files()) == 1
        assert len(win.source_watcher.watched_directories()) == 1

        win.close()
        qapp.processEvents()

        assert win.source_watcher.watched_files() == []
        assert win.source_watcher.watched_directories() == []
        assert win.source_watcher._debounce_timer.isActive() is False
        assert win.source_watcher._retry_timer.isActive() is False

    def test_filtering_theme_toggle_and_busy_batch_guard_during_reload(
        self, qapp, tmp_path, monkeypatch
    ):
        u1, u2, u3 = _make_url(1), _make_url(2), _make_url(3)
        c1 = canonicalize_url(u1)

        win, db, links_file = _build_custom_window(tmp_path, [u1, u2])
        try:
            db.record_launch_success(c1, u1, links_file.name)
            win.reload_current_source()
            win.show()
            qapp.processEvents()

            # Filter to Remaining only -> only u2 visible
            win._set_filter(LinkStatus.REMAINING)
            qapp.processEvents()
            assert win.proxy_model.rowCount() == 1

            # Append u3 -> reload -> Remaining filter stays active & shows [u2, u3]
            links_file.write_text(f"{u1}\n{u2}\n{u3}\n", encoding="utf-8")
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)

            win._toggle_theme()
            qapp.processEvents()
            win.btn_banner_reload.click()
            qapp.processEvents()

            assert win.btn_filter_remaining.isChecked() is True
            visible_urls = {
                win.table_model.get_item(win.proxy_model.mapToSource(win.proxy_model.index(r, 0)).row()).original_url
                for r in range(win.proxy_model.rowCount())
            }
            assert visible_urls == {u2, u3}

            win._set_filter(None)
            qapp.processEvents()
            assert win.proxy_model.rowCount() == 3

            # Guard: reload refused safely while a batch is busy
            monkeypatch.setattr(win.batch_manager, "is_busy", lambda: True)
            assert win.reload_current_source(preserve_existing_on_error=True) is False
            assert win.reload_banner.isVisible() is True
            assert "batch" in win.lbl_reload_banner.text().lower()
        finally:
            win.close()
