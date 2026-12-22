"""
tests/test_link_manager/test_phase6_4_end_to_end_workflow.py
============================================================
Phase 6.4 (CAND-07) End-to-End Desktop Workflow Integration Tests.

Validates the combined desktop workflow across MainWindow, ScraperRunner,
ScraperRunnerDialog, ScraperFileWatcher, LinkLoader, LinkTableModel, sort/filter
proxies, TrackingDatabase, curation/collections, shutdown lifecycle, and
Phase 6.1.4 lock/worker protections using strictly disposable temporary fixtures.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List

from PySide6.QtCore import QEventLoop, QItemSelectionModel, QMetaMethod, QTimer, Qt

from udemy_link_manager.config import PROJECT_ROOT
from udemy_link_manager.database.tracking_db import InstanceLock, TrackingDatabase
from udemy_link_manager.models import LinkStatus
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.services.link_normalizer import canonicalize_url
from udemy_link_manager.services.scraper_runner import (
    MAX_RUNNER_LOG_LINES,
    ScraperRunner,
    ScraperState,
)
from udemy_link_manager.ui.analytics_models import AbandonedWorkerReaper
from udemy_link_manager.ui.main_window import MainWindow


PROTECTED_BASELINES = {
    PROJECT_ROOT / "data" / "urls" / "udemy_links.txt": (
        661_634,
        "F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B",
    ),
    PROJECT_ROOT / "data" / "urls" / "latest_run_links.txt": (
        0,
        "E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855",
    ),
    PROJECT_ROOT / "data" / "checkpoints" / "seen_messages.json": (
        129_853,
        "8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE",
    ),
    PROJECT_ROOT / "data" / "state" / "opened_links.sqlite3": (
        106_496,
        "24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C",
    ),
    PROJECT_ROOT / "dist" / "udemy_coupon_scraper_hardened.zip": (
        299_041,
        "AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4",
    ),
}


def _wait_until(app, predicate, timeout_ms: int = 5000) -> bool:
    """Drive Qt events cleanly until predicate() becomes True or timeout expires."""
    if predicate():
        return True
    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(15)
    deadline = QTimer()
    deadline.setSingleShot(True)

    def _check():
        if predicate():
            loop.quit()

    poll.timeout.connect(_check)
    deadline.timeout.connect(loop.quit)
    poll.start()
    deadline.start(timeout_ms)
    loop.exec()
    poll.stop()
    deadline.stop()
    return bool(predicate())


def _write_script(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def _url(n: int) -> str:
    return f"https://www.udemy.com/course/e2e-course-{n}/?couponCode=E2E{n}"


def _build_e2e_window(
    tmp_path: Path,
    initial_urls: List[str],
    script: Path,
    *,
    max_log_lines: int = MAX_RUNNER_LOG_LINES,
) -> tuple[MainWindow, TrackingDatabase, Path]:
    urls_dir = tmp_path / "data" / "urls"
    urls_dir.mkdir(parents=True, exist_ok=True)
    links_file = urls_dir / "udemy_links.txt"
    latest_file = urls_dir / "latest_run_links.txt"
    links_file.write_text(
        "\n".join(initial_urls) + ("\n" if initial_urls else ""),
        encoding="utf-8",
    )
    latest_file.write_text("", encoding="utf-8")

    db = TrackingDatabase(db_path=tmp_path / "e2e_tracking.sqlite3")
    db.set_setting("last_source_type", "custom")
    db.set_setting("last_custom_path", str(links_file))

    runner = ScraperRunner(
        project_root=tmp_path,
        entry_script=script,
        lock_file=tmp_path / ".extractor.lock",
        max_log_lines=max_log_lines,
    )
    win = MainWindow(db=db, launcher=MockBrowserLauncher(), scraper_runner=runner)
    win.source_watcher._debounce_ms = 35
    win.source_watcher._debounce_timer.setInterval(35)
    return win, db, links_file


def _select_source_row_in_proxy(win: MainWindow, canonical_target: str) -> None:
    sel_model = win.table_view.selectionModel()
    sel_model.clearSelection()
    for row in range(win.table_model.rowCount()):
        item = win.table_model.get_item(row)
        if item and item.canonical_url == canonical_target:
            p_idx = win.proxy_model.mapFromSource(win.table_model.index(row, 0))
            assert p_idx.isValid()
            sel_model.select(p_idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)
            return
    raise AssertionError(f"Canonical URL {canonical_target} not found in table_model")


class TestPhase64EndToEndDesktopWorkflow:
    """Comprehensive Scenario A-E integration tests across Link Manager components."""

    def test_scenario_a_successful_scraper_run_watcher_reload_and_ui_responsiveness(
        self, qapp, tmp_path
    ):
        stage1_done = tmp_path / "stage1_done.flag"
        go_stage2 = tmp_path / "go_stage2.flag"
        u1, u2, u3, u4 = _url(1), _url(2), _url(3), _url(4)
        links_target = tmp_path / "data" / "urls" / "udemy_links.txt"
        latest_target = tmp_path / "data" / "urls" / "latest_run_links.txt"

        script = _write_script(
            tmp_path,
            "scenario_a_scraper.py",
            (
                "import pathlib, time\n"
                f"archive = pathlib.Path({str(links_target)!r})\n"
                f"latest = pathlib.Path({str(latest_target)!r})\n"
                "print('STARTING_SCAN incremental mode', flush=True)\n"
                "with archive.open('a', encoding='utf-8') as f:\n"
                f"    f.write({u3!r} + '\\n')\n"
                "    f.flush()\n"
                f"latest.write_text({u3!r} + '\\n', encoding='utf-8')\n"
                "print('WROTE_URL_3', flush=True)\n"
                f"pathlib.Path({str(stage1_done)!r}).write_text('1', encoding='utf-8')\n"
                f"while not pathlib.Path({str(go_stage2)!r}).exists():\n"
                "    time.sleep(0.02)\n"
                "with archive.open('a', encoding='utf-8') as f:\n"
                f"    f.write({u4!r} + '\\n')\n"
                "    f.flush()\n"
                "print('SCAN_FINISHED total_saved=2', flush=True)\n"
            ),
        )

        win, db, links_file = _build_e2e_window(tmp_path, [u1, u2], script)
        observed_states: List[str] = []
        watcher_notifications: List[tuple] = []
        win.scraper_runner.state_changed.connect(observed_states.append)
        win.source_watcher.source_changed.connect(
            lambda kind, paths: watcher_notifications.append((kind, list(paths)))
        )

        try:
            win.show()
            qapp.processEvents()
            assert win.table_model.rowCount() == 2
            assert win.reload_banner.isVisible() is False

            # Open desktop Scraper Runner & launch controlled fake scraper
            win.btn_scraper.click()
            qapp.processEvents()
            dlg = win._scraper_dialog
            assert dlg is not None and dlg.isVisible() is True

            dlg.btn_start.click()
            assert _wait_until(qapp, lambda: stage1_done.exists(), timeout_ms=5000)
            assert _wait_until(
                qapp, lambda: "WROTE_URL_3" in dlg.output_log.toPlainText(), timeout_ms=3000
            )

            # Verify active state indicators & duplicate start rejection
            assert ScraperState.STARTING.value in observed_states
            assert ScraperState.RUNNING.value in observed_states
            assert win.scraper_runner.is_running() is True
            assert "Running" in win.btn_scraper.text()
            assert dlg.btn_start.isEnabled() is False
            assert win.scraper_runner.start() is False

            # Watcher remains armed, defers mid-run notifications, and preserves existing table
            assert len(win.source_watcher.watched_files()) == 1
            assert win.source_watcher.notifications_deferred is True
            assert not _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=250)
            assert win.reload_banner.isVisible() is False
            assert watcher_notifications == []
            assert win.table_model.rowCount() == 2

            # Manual reload refused safely while scraper writes
            assert win.reload_current_source(preserve_existing_on_error=True) is False
            assert win.table_model.rowCount() == 2
            win._dismiss_reload_banner()

            # UI responsiveness while scraping: sort, filter, select, skip exact target, hide/reopen dialog
            win.table_view.sortByColumn(0, Qt.DescendingOrder)
            qapp.processEvents()
            assert win.proxy_model.data(win.proxy_model.index(0, 0), Qt.DisplayRole) == "2"

            _select_source_row_in_proxy(win, canonicalize_url(u2))
            win.btn_skip_selected.click()
            qapp.processEvents()
            u2_rec = db.get_opened_status(canonicalize_url(u2))
            assert u2_rec is not None and u2_rec["opening_status"] == "skipped"

            dlg.close()
            qapp.processEvents()
            assert win._scraper_dialog is None
            assert win.scraper_runner.is_running() is True  # Child remains managed when dialog hidden

            dlg_reopened = win.open_scraper_runner()
            assert dlg_reopened is not None and dlg_reopened.isVisible() is True
            assert "WROTE_URL_3" in dlg_reopened.output_log.toPlainText()
            assert dlg_reopened.btn_start.isEnabled() is False

            # Complete fake scraper
            go_stage2.write_text("go", encoding="utf-8")
            assert _wait_until(
                qapp, lambda: win.scraper_runner.state == ScraperState.COMPLETED, timeout_ms=5000
            )
            assert _wait_until(
                qapp,
                lambda: "SCAN_FINISHED" in dlg_reopened.output_log.toPlainText(),
                timeout_ms=3000,
            )

            assert "Exit code 0" in dlg_reopened.lbl_exit_status.text()
            assert dlg_reopened.btn_start.isEnabled() is True
            assert "Run Scraper" in win.btn_scraper.text()

            # Final watcher evaluation raises ONE user-controlled reload banner
            assert win.source_watcher.notifications_deferred is False
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)
            assert len(watcher_notifications) == 1
            assert win.table_model.rowCount() == 2  # Still requires explicit user reload

            # User clicks Reload Now -> all 4 links appear, skipped u2 status preserved
            win.btn_banner_reload.click()
            qapp.processEvents()
            assert win.reload_banner.isVisible() is False
            assert win.table_model.rowCount() == 4
            assert [it.original_url for it in win.table_model.get_items()] == [u1, u2, u3, u4]
            assert win.table_model.get_item(1).status == LinkStatus.SKIPPED
        finally:
            go_stage2.write_text("go", encoding="utf-8")
            if win.scraper_runner.is_running():
                _wait_until(qapp, lambda: not win.scraper_runner.is_running(), timeout_ms=3000)
            win.close()

    def test_scenario_b_atomic_file_replacement_during_run_and_subsequent_edits(
        self, qapp, tmp_path
    ):
        u1, u2, u3, u4 = _url(1), _url(2), _url(3), _url(4)
        links_target = tmp_path / "data" / "urls" / "udemy_links.txt"
        swap_done = tmp_path / "swap_done.flag"
        allow_exit = tmp_path / "allow_exit.flag"

        script = _write_script(
            tmp_path,
            "atomic_replace_scraper.py",
            (
                "import os, pathlib, time\n"
                f"target = pathlib.Path({str(links_target)!r})\n"
                "tmp_file = target.with_suffix('.txt.tmp')\n"
                f"tmp_file.write_text({u1!r} + '\\n' + {u2!r} + '\\n' + {u3!r} + '\\n', encoding='utf-8')\n"
                "for attempt in range(6):\n"
                "    try:\n"
                "        os.replace(tmp_file, target)\n"
                "        break\n"
                "    except PermissionError:\n"
                "        if attempt == 5: raise\n"
                "        time.sleep(0.02)\n"
                f"pathlib.Path({str(swap_done)!r}).write_text('1', encoding='utf-8')\n"
                f"while not pathlib.Path({str(allow_exit)!r}).exists():\n"
                "    time.sleep(0.02)\n"
                "print('ATOMIC_REPLACE_COMPLETE', flush=True)\n"
            ),
        )

        win, db, links_file = _build_e2e_window(tmp_path, [u1, u2], script)
        events: List[tuple] = []
        win.source_watcher.source_changed.connect(lambda k, p: events.append((k, list(p))))
        try:
            win.show()
            qapp.processEvents()
            assert win.scraper_runner.start() is True
            assert _wait_until(qapp, lambda: swap_done.exists(), timeout_ms=5000)

            # Mid-run atomic replacement must NOT trigger premature reload or notifications
            assert win.reload_banner.isVisible() is False
            assert events == []
            assert win.table_model.rowCount() == 2

            # Allow scraper completion; multiple FS events coalesce into ONE banner alert
            allow_exit.write_text("1", encoding="utf-8")
            assert _wait_until(
                qapp, lambda: win.scraper_runner.state == ScraperState.COMPLETED, timeout_ms=5000
            )
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)
            assert len(events) == 1

            # Duplicate signals for same replaced content do not multiply notifications
            win.source_watcher._on_file_changed(str(links_file))
            win.source_watcher._on_directory_changed(str(links_file.parent))
            assert not _wait_until(qapp, lambda: len(events) > 1, timeout_ms=150)
            assert len(events) == 1

            # Watched handle re-registered on target file cleanly after os.replace
            assert any(
                os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(str(links_file)))
                for p in win.source_watcher.watched_files()
            )

            win.btn_banner_reload.click()
            qapp.processEvents()
            assert win.table_model.rowCount() == 3

            # Subsequent external write post-replacement is still detected cleanly
            links_file.write_text(f"{u1}\n{u2}\n{u3}\n{u4}\n", encoding="utf-8")
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)
            assert len(events) == 2
        finally:
            allow_exit.write_text("1", encoding="utf-8")
            if win.scraper_runner.is_running():
                _wait_until(qapp, lambda: not win.scraper_runner.is_running(), timeout_ms=3000)
            win.close()

    def test_scenario_c_tracking_curation_duplicates_removed_and_reintroduced_across_runs(
        self, qapp, tmp_path
    ):
        u_open = "https://www.udemy.com/course/e2e-opened/?couponCode=OP1"
        u_open_dup = "https://udemy.com/course/e2e-opened/?couponCode=OP1"
        u_skip = "https://www.udemy.com/course/e2e-skipped/?couponCode=SK1"
        u_fail = "https://www.udemy.com/course/e2e-failed/?couponCode=FL1"
        u_rem = "https://www.udemy.com/course/e2e-rem/?couponCode=RM1"
        u_new = "https://www.udemy.com/course/e2e-new/?couponCode=NW1"

        c_open = canonicalize_url(u_open)
        c_skip = canonicalize_url(u_skip)
        c_fail = canonicalize_url(u_fail)

        links_target = tmp_path / "data" / "urls" / "udemy_links.txt"
        mode_file = tmp_path / "run_phase.txt"
        mode_file.write_text("run1", encoding="utf-8")

        script = _write_script(
            tmp_path,
            "curation_scraper.py",
            (
                "import pathlib\n"
                f"target = pathlib.Path({str(links_target)!r})\n"
                f"phase = pathlib.Path({str(mode_file)!r}).read_text(encoding='utf-8').strip()\n"
                "if phase == 'run1':\n"
                f"    lines = [{u_open!r}, {u_fail!r}, {u_rem!r}, {u_new!r}, {u_open_dup!r}]\n"
                "else:\n"
                f"    lines = [{u_open!r}, {u_skip!r}, {u_fail!r}, {u_rem!r}, {u_new!r}]\n"
                "target.write_text('\\n'.join(lines) + '\\n', encoding='utf-8')\n"
                "print(f'PHASE_{phase}_DONE', flush=True)\n"
            ),
        )

        win, db, links_file = _build_e2e_window(tmp_path, [u_open, u_skip, u_fail, u_rem], script)
        try:
            # Seed comprehensive tracking and curation records in disposable DB
            db.record_launch_success(c_open, u_open, links_file.name)
            db.set_favorite(c_open, True, original_url=u_open, source_file=links_file.name)
            db.update_tags(c_open, "python, testing", original_url=u_open, source_file=links_file.name)
            db.update_notes(c_open, "Opened note", original_url=u_open, source_file=links_file.name)
            coll_id = db.create_collection("Core Picks")
            db.add_to_collection(coll_id, c_open)

            db.record_skipped(c_skip, u_skip, links_file.name)
            db.update_tags(c_skip, "watch-later", original_url=u_skip, source_file=links_file.name)
            db.set_favorite(c_skip, True, original_url=u_skip, source_file=links_file.name)
            db.add_to_collection(coll_id, c_skip)

            db.record_launch_failure(c_fail, u_fail, links_file.name, "timeout")
            db.update_notes(c_fail, "Retry manually", original_url=u_fail, source_file=links_file.name)

            win.reload_current_source()
            win.show()
            qapp.processEvents()

            # Apply collection filter to verify filter continuity across reload
            idx = win.combo_filter_collection.findData(coll_id)
            assert idx >= 0
            win.combo_filter_collection.setCurrentIndex(idx)
            qapp.processEvents()
            assert win.proxy_model.rowCount() == 2

            # Run 1: removes u_skip from file, adds u_new and u_open_dup
            assert win.scraper_runner.start() is True
            assert _wait_until(
                qapp, lambda: win.scraper_runner.state == ScraperState.COMPLETED, timeout_ms=5000
            )
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)

            win.btn_banner_reload.click()
            qapp.processEvents()

            items_r1 = win.table_model.get_items()
            by_orig = {it.original_url: it for it in items_r1}
            assert c_skip not in {it.canonical_url for it in items_r1}  # Removed from current view
            assert by_orig[u_open].status == LinkStatus.OPENED
            assert by_orig[u_open].is_favorite is True
            assert by_orig[u_open].tags == "python, testing"
            assert by_orig[u_open].notes == "Opened note"
            assert by_orig[u_fail].status == LinkStatus.FAILED
            assert by_orig[u_fail].notes == "Retry manually"
            assert by_orig[u_rem].status == LinkStatus.REMAINING
            assert by_orig[u_new].status == LinkStatus.REMAINING
            assert by_orig[u_open_dup].status == LinkStatus.DUPLICATE

            # Removed link's SQLite tracking & curation MUST remain intact
            skip_rec = db.get_opened_status(c_skip)
            assert skip_rec is not None and skip_rec["opening_status"] == "skipped"
            assert skip_rec["tags"] == "watch-later"
            assert skip_rec["is_favorite"] == 1
            assert c_skip in db.get_collection_items(coll_id)

            # Collection filter remained active: both canonical matches (u_open + duplicate) stay filtered
            assert win.combo_filter_collection.currentData() == coll_id
            filtered_r1 = [
                win.table_model.get_item(win.proxy_model.mapToSource(win.proxy_model.index(r, 0)).row()).original_url
                for r in range(win.proxy_model.rowCount())
            ]
            assert set(filtered_r1) == {u_open, u_open_dup}

            # Run 2: reintroduces u_skip cleanly
            mode_file.write_text("run2", encoding="utf-8")
            assert win.scraper_runner.start() is True
            assert _wait_until(
                qapp, lambda: win.scraper_runner.state == ScraperState.COMPLETED, timeout_ms=5000
            )
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)

            win.btn_banner_reload.click()
            qapp.processEvents()

            items_r2 = {it.canonical_url: it for it in win.table_model.get_items()}
            assert items_r2[c_skip].status == LinkStatus.SKIPPED
            assert items_r2[c_skip].tags == "watch-later"
            assert items_r2[c_skip].is_favorite is True
            assert win.proxy_model.rowCount() == 2

            # Verify CAND-04 bulk unskip works seamlessly after reintroduced reload
            _select_source_row_in_proxy(win, c_skip)
            win.btn_unskip_selected.click()
            qapp.processEvents()
            assert items_r2[c_skip].status == LinkStatus.REMAINING
            assert db.get_opened_status(c_skip)["opening_status"] == "unopened"
            assert db.get_opened_status(c_skip)["is_favorite"] == 1
        finally:
            if win.scraper_runner.is_running():
                _wait_until(qapp, lambda: not win.scraper_runner.is_running(), timeout_ms=3000)
            win.close()

    def test_scenario_d_failures_secrets_large_output_and_post_failure_recovery(
        self, qapp, tmp_path
    ):
        u1, u2, u3, u4 = _url(1), _url(2), _url(3), _url(4)
        links_target = tmp_path / "data" / "urls" / "udemy_links.txt"
        missing_script = tmp_path / "missing_entry.py"

        fail_script = _write_script(
            tmp_path,
            "fail_flood_scraper.py",
            (
                "import pathlib, sys\n"
                "secret_id = '99' + '8877' + '66'\n"
                "secret_hash = 'hash_' + 'abcdef123456'\n"
                "tok = '12345678:' + 'ABCDefGhIjKlMnOpQrStUvWxYz_012345'\n"
                "print(f'TELEGRAM_API_ID={secret_id} API_HASH={secret_hash}', flush=True)\n"
                "print(f'auth={tok} bare={tok} end {tok}', file=sys.stderr, flush=True)\n"
                "for i in range(2500):\n"
                "    print(f'flood-stdout-{i:04d}', flush=False)\n"
                f"with pathlib.Path({str(links_target)!r}).open('a', encoding='utf-8') as f:\n"
                f"    f.write({u3!r} + '\\n')\n"
                "print('FAILING_NOW', file=sys.stderr, flush=True)\n"
                "print(f'TAIL_SECRET API_HASH={secret_hash}', flush=True)\n"
                "sys.exit(4)\n"
            ),
        )
        crash_script = _write_script(
            tmp_path,
            "crash_scraper.py",
            (
                "import pathlib, time\n"
                f"pathlib.Path({str(tmp_path / 'crash_started.flag')!r}).write_text('1', encoding='utf-8')\n"
                "while True:\n"
                "    time.sleep(0.05)\n"
            ),
        )
        ok_script = _write_script(
            tmp_path,
            "recover_scraper.py",
            (
                "import pathlib\n"
                f"with pathlib.Path({str(links_target)!r}).open('a', encoding='utf-8') as f:\n"
                f"    f.write({u4!r} + '\\n')\n"
                "print('RECOVERED_RUN_OK', flush=True)\n"
            ),
        )

        win, db, links_file = _build_e2e_window(
            tmp_path, [u1, u2], missing_script, max_log_lines=400
        )
        streamed_lines: List[str] = []
        win.scraper_runner.output_lines_received.connect(streamed_lines.extend)
        try:
            win.show()
            qapp.processEvents()
            dlg = win.open_scraper_runner()
            assert dlg is not None

            # 1) Startup failure keeps existing table intact and preserves runnable state
            dlg.btn_start.click()
            qapp.processEvents()
            assert win.scraper_runner.state == ScraperState.FAILED
            assert win.table_model.rowCount() == 2
            assert dlg.btn_start.isEnabled() is True

            # 2) Failed run with secrets, large output (2500 lines), partial file change, non-zero exit
            win.scraper_runner._entry_script = fail_script
            dlg.btn_start.click()
            assert _wait_until(
                qapp, lambda: not win.scraper_runner.is_running() and win.scraper_runner.state == ScraperState.FAILED, timeout_ms=8000
            )
            qapp.processEvents()

            res = win.scraper_runner.last_result
            assert res is not None and res.exit_code == 4 and res.crashed is False
            assert "Failed (exit code 4)" in dlg.lbl_exit_status.text()
            assert len(win.scraper_runner.get_log_lines()) <= 400
            assert dlg.output_log.document().blockCount() <= 400

            rendered_log = dlg.output_log.toPlainText()
            all_streamed = "\n".join(streamed_lines)
            for haystack in (all_streamed, rendered_log):
                assert "99" + "8877" + "66" not in haystack
                assert "hash_" + "abcdef123456" not in haystack
                assert "ABCDefGhIjKlMnOpQrStUvWxYz_012345" not in haystack
            assert "[REDACTED_TOKEN]" in all_streamed
            assert "TELEGRAM_API_ID=[REDACTED]" in all_streamed
            assert "[REDACTED]" in rendered_log
            assert "[stderr] FAILING_NOW" in rendered_log

            # Never auto-reloads on failed run; existing table remains untouched until user chooses
            assert win.table_model.rowCount() == 2
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)

            # 3) Abrupt process termination leaves runner cleanly reusable
            win.scraper_runner._entry_script = crash_script
            dlg.btn_start.click()
            assert _wait_until(
                qapp, lambda: (tmp_path / "crash_started.flag").exists(), timeout_ms=5000
            )
            win.scraper_runner._process.kill()
            assert _wait_until(
                qapp, lambda: not win.scraper_runner.is_running() and win.scraper_runner.state == ScraperState.FAILED, timeout_ms=5000
            )
            assert win.scraper_runner.last_result.crashed is True
            assert win.scraper_runner._process is None
            assert dlg.btn_start.isEnabled() is True

            # 4) Recovery run succeeds & watcher continues normal operation cleanly
            win.btn_banner_reload.click()
            qapp.processEvents()
            assert win.table_model.rowCount() == 3

            win.scraper_runner._entry_script = ok_script
            dlg.btn_start.click()
            assert _wait_until(
                qapp, lambda: win.scraper_runner.state == ScraperState.COMPLETED, timeout_ms=5000
            )
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)
            win.btn_banner_reload.click()
            qapp.processEvents()
            assert win.table_model.rowCount() == 4
        finally:
            if win.scraper_runner.is_running():
                if win.scraper_runner._process is not None:
                    win.scraper_runner._process.kill()
                _wait_until(qapp, lambda: not win.scraper_runner.is_running(), timeout_ms=3000)
            win.close()

    def test_scenario_e_shutdown_cleanup_phase614_and_production_integrity(
        self, qapp, tmp_path
    ):
        # Verify opening baselines inside this test before workflow runs
        before_hashes = {
            path: (path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest().upper())
            for path in PROTECTED_BASELINES
        }
        assert before_hashes == PROTECTED_BASELINES

        ready = tmp_path / "shutdown_ready.flag"
        allow_done = tmp_path / "shutdown_allow.flag"
        child_pid_file = tmp_path / "child_pid.txt"

        script = _write_script(
            tmp_path,
            "managed_waiter.py",
            (
                "import os, pathlib, time\n"
                f"pathlib.Path({str(child_pid_file)!r}).write_text(str(os.getpid()), encoding='utf-8')\n"
                f"pathlib.Path({str(ready)!r}).write_text('1', encoding='utf-8')\n"
                f"while not pathlib.Path({str(allow_done)!r}).exists():\n"
                "    time.sleep(0.02)\n"
                "print('CHILD_EXITED_CLEANLY', flush=True)\n"
            ),
        )
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"])
        win, db, links_file = _build_e2e_window(tmp_path, [_url(1)], script)
        try:
            win.show()
            qapp.processEvents()

            assert win.scraper_runner.start() is True
            assert _wait_until(qapp, lambda: ready.exists(), timeout_ms=5000)
            assert win.scraper_runner.is_running() is True

            # Attempt MainWindow close while scraper runs -> MUST be refused without killing/orphaning
            win.close()
            qapp.processEvents()
            assert win.isVisible() is True
            assert win.scraper_runner.is_running() is True
            assert win._last_close_blocked_reason is not None
            assert win._scraper_dialog is not None and win._scraper_dialog.isVisible() is True

            # Complete child gracefully
            allow_done.write_text("1", encoding="utf-8")
            assert _wait_until(
                qapp, lambda: win.scraper_runner.state == ScraperState.COMPLETED, timeout_ms=5000
            )
            assert unrelated.poll() is None

            # Second close succeeds and cleans up handles, watcher registrations, timers, and signals
            win.close()
            qapp.processEvents()
            assert win.isVisible() is False
            assert win._scraper_dialog is None
            assert win.source_watcher.watched_files() == []
            assert win.source_watcher.watched_directories() == []
            assert win.source_watcher._debounce_timer.isActive() is False
            assert win.source_watcher._retry_timer.isActive() is False
            assert win.scraper_runner._process is None
            assert win.scraper_runner._flush_timer.isActive() is False

            assert not win.source_watcher.isSignalConnected(
                QMetaMethod.fromSignal(win.source_watcher.source_changed)
            )
            assert not win.scraper_runner.isSignalConnected(
                QMetaMethod.fromSignal(win.scraper_runner.state_changed)
            )
            assert not win.scraper_runner.isSignalConnected(
                QMetaMethod.fromSignal(win.scraper_runner.run_finished)
            )
            assert unrelated.poll() is None

            # Verify Phase 6.1.4 lock and reaper contracts remain intact on isolated fixture
            iso_lock = InstanceLock(lock_file=tmp_path / "isolated_app.lock")
            assert iso_lock.acquire() is True
            iso_lock_dup = InstanceLock(lock_file=tmp_path / "isolated_app.lock")
            assert iso_lock_dup.acquire() is False
            iso_lock.release()
            assert AbandonedWorkerReaper.has_active_workers() is False

            # Closing baseline integrity check
            after_hashes = {
                path: (path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest().upper())
                for path in PROTECTED_BASELINES
            }
            assert after_hashes == PROTECTED_BASELINES
        finally:
            allow_done.write_text("1", encoding="utf-8")
            unrelated.kill()
            unrelated.wait(timeout=5)
            if win.scraper_runner.is_running():
                _wait_until(qapp, lambda: not win.scraper_runner.is_running(), timeout_ms=3000)
            win.close()
