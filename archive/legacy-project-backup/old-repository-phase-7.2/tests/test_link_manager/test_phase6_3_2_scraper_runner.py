"""
tests/test_link_manager/test_phase6_3_2_scraper_runner.py
=========================================================
Deterministic tests for CAND-06: In-app Desktop Scraper Runner.

All tests execute isolated controlled Python scripts in ``tmp_path`` and
temporary lock/URL/SQLite files. Never launches the real scraper or connects
to Telegram.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List

import pytest
from PySide6.QtCore import QEventLoop, QTimer, Qt

from udemy_link_manager.config import PROJECT_ROOT
from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.services.scraper_runner import (
    DEFAULT_SCRAPER_ENTRY_SCRIPT,
    MAX_RUNNER_LOG_LINES,
    ScraperRunner,
    ScraperState,
    build_scraper_command,
    check_external_scraper_lock,
    redact_secrets,
)
from udemy_link_manager.ui.main_window import MainWindow


def _wait_until(app, predicate, timeout_ms: int = 5000) -> bool:
    """Pump Qt events cleanly until predicate() returns True or timeout expires."""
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


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_script(tmp_path: Path, name: str, body: str) -> Path:
    script = tmp_path / name
    script.write_text(body, encoding="utf-8")
    return script


class TestScraperCommandAndSecrets:
    """Unit tests for safe command building and secret redaction."""

    def test_build_scraper_command_uses_verified_entry_point_and_safe_args(self, tmp_path):
        assert DEFAULT_SCRAPER_ENTRY_SCRIPT == PROJECT_ROOT / "main.py"

        exe, args = build_scraper_command()
        assert exe == sys.executable
        assert args == [str(PROJECT_ROOT / "main.py")]

        _, args_full = build_scraper_command(mode="full", limit=50, channel="udemyzap")
        assert args_full == [
            str(PROJECT_ROOT / "main.py"),
            "--full",
            "--limit",
            "50",
            "--channel",
            "udemyzap",
        ]

        _, args_gaps = build_scraper_command(mode="fill_gaps")
        assert args_gaps == [str(PROJECT_ROOT / "main.py"), "--fill-gaps"]

        with pytest.raises(ValueError, match="Unsupported"):
            build_scraper_command(mode="bad; rm -rf")
        with pytest.raises(ValueError, match="positive"):
            build_scraper_command(limit=0)
        with pytest.raises(ValueError, match="whitespace"):
            build_scraper_command(channel="bad channel && whoami")

    def test_redact_secrets_strips_credentials_tokens_and_env_values(self, monkeypatch):
        fake_id = "99" + "8877" + "66"
        fake_hash = "secret_hash_" + "abcdef1234567890"
        fake_tok_suffix = "ABCDefGhIjKlMnOpQrStUvWxYz_012345"
        monkeypatch.setenv("TELEGRAM_API_ID", fake_id)
        monkeypatch.setenv("TELEGRAM_API_HASH", fake_hash)

        raw = (
            f"Booting with TELEGRAM_API_ID={fake_id} API_HASH: {fake_hash} "
            f"bot=123456789:{fake_tok_suffix} "
            f"password=MySuperSecret123! literal={fake_hash} normal_count=42"
        )
        cleaned = redact_secrets(raw)

        assert fake_id not in cleaned
        assert fake_hash not in cleaned
        assert fake_tok_suffix not in cleaned
        assert "MySuperSecret123!" not in cleaned
        assert "normal_count=42" in cleaned
        assert "[REDACTED]" in cleaned
        assert "[REDACTED_TOKEN]" in cleaned


class TestScraperRunnerLifecycle:
    """Process lifecycle, error handling, lock safety, and output bounding tests."""

    def test_successful_run_captures_stdout_stderr_and_transitions_cleanly(self, qapp, tmp_path):
        script = _write_script(
            tmp_path,
            "ok_scraper.py",
            (
                "import sys\n"
                "print('stdout line 1', flush=True)\n"
                "print('stderr warn 1', file=sys.stderr, flush=True)\n"
                "print('TELEGRAM_API_HASH=hiddenhash9876543210', flush=True)\n"
            ),
        )
        runner = ScraperRunner(
            project_root=tmp_path,
            entry_script=script,
            lock_file=tmp_path / ".extractor.lock",
        )
        seen_states: List[str] = []
        finished = []
        runner.state_changed.connect(lambda st: seen_states.append(st))
        runner.run_finished.connect(lambda res: finished.append(res))

        assert runner.supports_graceful_stop is False
        assert runner.start() is True
        assert _wait_until(qapp, lambda: len(finished) == 1, timeout_ms=5000)

        res = finished[0]
        assert res.state == ScraperState.COMPLETED
        assert res.exit_code == 0
        assert res.crashed is False
        assert runner.is_running() is False
        assert runner._process is None
        assert ScraperState.STARTING.value in seen_states
        assert ScraperState.RUNNING.value in seen_states
        assert seen_states[-1] == ScraperState.COMPLETED.value

        logs = "\n".join(runner.get_log_lines())
        assert "stdout line 1" in logs
        assert "[stderr] stderr warn 1" in logs
        assert "hiddenhash9876543210" not in logs
        assert "[REDACTED]" in logs

    def test_startup_failure_bad_executable_and_missing_script_restore_runnable_state(
        self, qapp, tmp_path
    ):
        missing = tmp_path / "does_not_exist.py"
        runner_missing = ScraperRunner(
            project_root=tmp_path,
            entry_script=missing,
            lock_file=tmp_path / ".extractor.lock",
        )
        assert runner_missing.start() is False
        assert runner_missing.state == ScraperState.FAILED
        assert runner_missing.is_running() is False

        real_script = _write_script(tmp_path, "valid.py", "print('recovered ok', flush=True)\n")
        runner = ScraperRunner(
            project_root=tmp_path,
            python_executable="definitely_missing_python_exe_632",
            entry_script=real_script,
            lock_file=tmp_path / ".extractor.lock",
        )
        errors: List[str] = []
        finished = []
        runner.error_message.connect(lambda msg: errors.append(msg))
        runner.run_finished.connect(lambda res: finished.append(res))

        assert runner.start() is True
        assert _wait_until(qapp, lambda: len(finished) == 1, timeout_ms=5000)
        assert finished[0].state == ScraperState.FAILED
        assert runner.is_running() is False
        assert runner._process is None
        assert errors

        # Restored state permits launching once executable is valid
        runner._python_executable = sys.executable
        assert runner.start() is True
        assert _wait_until(qapp, lambda: len(finished) == 2, timeout_ms=5000)
        assert finished[1].state == ScraperState.COMPLETED
        assert "recovered ok" in "\n".join(runner.get_log_lines())

    def test_duplicate_start_blocked_and_external_lock_detected_without_interference(
        self, qapp, tmp_path
    ):
        ready_flag = tmp_path / "ready.flag"
        release_flag = tmp_path / "release.flag"
        pid_file = tmp_path / "child_pid.txt"
        script = _write_script(
            tmp_path,
            "gate_scraper.py",
            (
                "import os, pathlib, sys, time\n"
                f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()), encoding='utf-8')\n"
                f"pathlib.Path({str(ready_flag)!r}).write_text('1', encoding='utf-8')\n"
                f"while not pathlib.Path({str(release_flag)!r}).exists():\n"
                "    time.sleep(0.02)\n"
                "print('done', flush=True)\n"
            ),
        )
        runner = ScraperRunner(
            project_root=tmp_path,
            entry_script=script,
            lock_file=tmp_path / ".extractor.lock",
        )
        finished = []
        errors = []
        runner.run_finished.connect(lambda res: finished.append(res))
        runner.error_message.connect(lambda msg: errors.append(msg))

        try:
            assert runner.start() is True
            assert _wait_until(qapp, lambda: ready_flag.exists(), timeout_ms=5000)
            assert runner.is_running() is True

            # Duplicate start must be refused cleanly
            assert runner.start() is False
            assert any("already active" in e.lower() for e in errors)
        finally:
            release_flag.write_text("go", encoding="utf-8")

        assert _wait_until(qapp, lambda: len(finished) == 1, timeout_ms=5000)
        assert finished[0].state == ScraperState.COMPLETED

        # External process holding .extractor.lock blocks launch without stealing/killing lock
        ext_lock = tmp_path / ".extractor.lock"
        ext_ready = tmp_path / "ext_ready.flag"
        ext_release = tmp_path / "ext_release.flag"
        ext_holder = _write_script(
            tmp_path,
            "hold_lock.py",
            (
                "import pathlib, sys, time\n"
                "from udemy_scraper.file_lock import acquire_lock, release_lock\n"
                f"assert acquire_lock(pathlib.Path({str(ext_lock)!r}))\n"
                "try:\n"
                f"    pathlib.Path({str(ext_ready)!r}).write_text('1', encoding='utf-8')\n"
                f"    while not pathlib.Path({str(ext_release)!r}).exists():\n"
                "        time.sleep(0.02)\n"
                "finally:\n"
                f"    release_lock(pathlib.Path({str(ext_lock)!r}))\n"
            ),
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
        ext_proc = subprocess.Popen([sys.executable, str(ext_holder)], env=env)
        try:
            assert _wait_until(qapp, lambda: ext_ready.exists(), timeout_ms=5000)
            assert check_external_scraper_lock(ext_lock) is True
            assert runner.is_external_scraper_running() is True
            assert runner.start() is False
            assert ext_proc.poll() is None  # External process untouched
        finally:
            ext_release.write_text("done", encoding="utf-8")
            ext_proc.wait(timeout=5)

        assert check_external_scraper_lock(ext_lock) is False
        assert runner.start() is True
        assert _wait_until(qapp, lambda: len(finished) == 2, timeout_ms=5000)

    def test_nonzero_exit_and_unexpected_crash_reported_accurately(self, qapp, tmp_path):
        fail_script = _write_script(
            tmp_path,
            "fail_exit.py",
            "import sys\nprint('fatal oops', file=sys.stderr, flush=True)\nsys.exit(3)\n",
        )
        crash_script = _write_script(
            tmp_path,
            "crash_exit.py",
            (
                "import os, pathlib, time\n"
                f"ready = pathlib.Path({str(tmp_path / 'crash_ready.flag')!r})\n"
                "ready.write_text('1', encoding='utf-8')\n"
                "while True:\n"
                "    time.sleep(0.05)\n"
            ),
        )
        runner = ScraperRunner(
            project_root=tmp_path,
            entry_script=fail_script,
            lock_file=tmp_path / ".extractor.lock",
        )
        finished = []
        runner.run_finished.connect(lambda res: finished.append(res))

        assert runner.start() is True
        assert _wait_until(qapp, lambda: len(finished) == 1, timeout_ms=5000)
        assert finished[0].state == ScraperState.FAILED
        assert finished[0].exit_code == 3
        assert finished[0].crashed is False
        assert "[stderr] fatal oops" in "\n".join(runner.get_log_lines())

        # Unexpected external process termination / crash
        runner._entry_script = crash_script
        assert runner.start() is True
        assert _wait_until(qapp, lambda: (tmp_path / "crash_ready.flag").exists(), timeout_ms=5000)
        assert runner._process is not None
        runner._process.kill()
        assert _wait_until(qapp, lambda: len(finished) == 2, timeout_ms=5000)
        assert finished[1].state == ScraperState.FAILED
        assert finished[1].crashed is True
        assert runner._process is None

    def test_large_output_volume_stays_bounded_and_ui_remains_responsive(self, qapp, tmp_path):
        flood_script = _write_script(
            tmp_path,
            "flood.py",
            (
                "for i in range(4500):\n"
                "    print(f'line-{i:04d} TELEGRAM_API_HASH=supersecretvalue999', flush=False)\n"
                "print('FINAL_SENTINEL', flush=True)\n"
            ),
        )
        runner = ScraperRunner(
            project_root=tmp_path,
            entry_script=flood_script,
            lock_file=tmp_path / ".extractor.lock",
            max_log_lines=500,
        )
        finished = []
        runner.run_finished.connect(lambda res: finished.append(res))

        assert runner.start() is True
        assert _wait_until(qapp, lambda: len(finished) == 1, timeout_ms=10000)
        assert finished[0].state == ScraperState.COMPLETED

        lines = runner.get_log_lines()
        assert len(lines) <= 500
        assert "FINAL_SENTINEL" in lines[-2] or "FINAL_SENTINEL" in lines[-1]
        assert all("supersecretvalue999" not in ln for ln in lines)


class TestPhase632MainWindowRunnerWatcherAndShutdown:
    """Integration tests covering UI responsiveness, watcher coordination, and shutdown policy."""

    @staticmethod
    def _build_window_with_script(
        tmp_path: Path,
        script: Path,
        initial_urls: List[str],
    ) -> tuple[MainWindow, TrackingDatabase, Path, Path]:
        links_file = tmp_path / "udemy_links.txt"
        latest_file = tmp_path / "latest_run_links.txt"
        links_file.write_text(
            "\n".join(initial_urls) + ("\n" if initial_urls else ""),
            encoding="utf-8",
        )
        latest_file.write_text("", encoding="utf-8")

        db = TrackingDatabase(db_path=tmp_path / "runner_ui.sqlite3")
        db.set_setting("last_source_type", "custom")
        db.set_setting("last_custom_path", str(links_file))

        runner = ScraperRunner(
            project_root=tmp_path,
            entry_script=script,
            lock_file=tmp_path / ".extractor.lock",
        )
        win = MainWindow(db=db, launcher=MockBrowserLauncher(), scraper_runner=runner)
        win.source_watcher._debounce_ms = 40
        win.source_watcher._debounce_timer.setInterval(40)
        return win, db, links_file, latest_file

    def test_ui_controls_live_output_clear_responsiveness_and_shutdown_policy(
        self, qapp, tmp_path
    ):
        ready_flag = tmp_path / "ui_ready.flag"
        finish_flag = tmp_path / "ui_finish.flag"
        disk_log = tmp_path / "logs" / "extractor.log"
        disk_log.parent.mkdir(parents=True, exist_ok=True)
        disk_log.write_text("persistent disk log\n", encoding="utf-8")

        script = _write_script(
            tmp_path,
            "interactive_fake.py",
            (
                "import pathlib, time\n"
                "print('SCRAPER_BOOT TELEGRAM_API_ID=12345678', flush=True)\n"
                f"pathlib.Path({str(ready_flag)!r}).write_text('1', encoding='utf-8')\n"
                f"while not pathlib.Path({str(finish_flag)!r}).exists():\n"
                "    time.sleep(0.02)\n"
                "print('SCRAPER_DONE', flush=True)\n"
            ),
        )
        # Unrelated process that must never be touched by MainWindow close
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])

        u1 = "https://www.udemy.com/course/initial-1/?couponCode=C1"
        win, db, links_file, _ = self._build_window_with_script(tmp_path, script, [u1])
        try:
            win.show()
            qapp.processEvents()

            # Open non-modal ScraperRunnerDialog via MainWindow toolbar button
            win.btn_scraper.click()
            qapp.processEvents()
            dlg = win._scraper_dialog
            assert dlg is not None and dlg.isVisible() is True
            assert dlg.isModal() is False
            assert dlg.btn_start.isEnabled() is True
            # No misleading stop button is presented when graceful stop is unsupported
            assert not any("stop" in btn.text().lower() for btn in dlg.findChildren(type(dlg.btn_start)))

            # Start scraper asynchronously
            dlg.btn_start.click()
            assert _wait_until(qapp, lambda: ready_flag.exists(), timeout_ms=5000)
            assert _wait_until(
                qapp,
                lambda: "SCRAPER_BOOT" in dlg.output_log.toPlainText(),
                timeout_ms=3000,
            )

            assert dlg.btn_start.isEnabled() is False
            assert "Running" in dlg.lbl_state.text()
            assert "12345678" not in dlg.output_log.toPlainText()
            assert "[REDACTED]" in dlg.output_log.toPlainText()
            assert "Running" in win.btn_scraper.text()

            # GUI remains responsive during active execution (Qt timer ticks & table sorts)
            ticks = {"n": 0}
            t = QTimer()
            t.timeout.connect(lambda: ticks.__setitem__("n", ticks["n"] + 1))
            t.start(20)
            assert _wait_until(qapp, lambda: ticks["n"] >= 3, timeout_ms=1000)
            t.stop()
            win.table_view.sortByColumn(0, Qt.DescendingOrder)

            # Safe shutdown policy: close refused cleanly while child is running (never orphaned/killed!)
            win.close()
            qapp.processEvents()
            assert win.isVisible() is True
            assert win.scraper_runner.is_running() is True
            assert win._last_close_blocked_reason is not None
            assert "still running" in win._last_close_blocked_reason

            # Clear output clears ONLY UI display, preserving disk logs and URL file
            dlg.btn_clear_output.click()
            qapp.processEvents()
            assert dlg.output_log.toPlainText() == ""
            assert disk_log.read_text(encoding="utf-8") == "persistent disk log\n"
            assert links_file.read_text(encoding="utf-8").strip() == u1

            # Allow controlled scraper to complete cleanly
            finish_flag.write_text("done", encoding="utf-8")
            assert _wait_until(
                qapp,
                lambda: win.scraper_runner.state == ScraperState.COMPLETED,
                timeout_ms=5000,
            )
            assert _wait_until(
                qapp,
                lambda: "SCRAPER_DONE" in dlg.output_log.toPlainText(),
                timeout_ms=3000,
            )
            assert dlg.btn_start.isEnabled() is True
            assert "Exit code 0" in dlg.lbl_exit_status.text()
            assert "Run Scraper" in win.btn_scraper.text()
            assert unrelated.poll() is None

            # Now closing MainWindow succeeds cleanly
            win.close()
            qapp.processEvents()
            assert win.isVisible() is False
            assert win.source_watcher.watched_files() == []
            assert unrelated.poll() is None
        finally:
            finish_flag.write_text("done", encoding="utf-8")
            unrelated.kill()
            unrelated.wait(timeout=5)
            if win.scraper_runner.is_running():
                _wait_until(qapp, lambda: not win.scraper_runner.is_running(), timeout_ms=3000)
            win.close()

    def test_watcher_defers_midrun_writes_and_notifies_only_on_completion(self, qapp, tmp_path):
        step1_flag = tmp_path / "step1_written.flag"
        allow_finish_flag = tmp_path / "allow_finish.flag"

        u1 = "https://www.udemy.com/course/course-1/?couponCode=C1"
        u2 = "https://www.udemy.com/course/course-2/?couponCode=C2"
        u3 = "https://www.udemy.com/course/course-3/?couponCode=C3"

        links_file = tmp_path / "udemy_links.txt"
        script = _write_script(
            tmp_path,
            "writer_scraper.py",
            (
                "import pathlib, time\n"
                f"target = pathlib.Path({str(links_file)!r})\n"
                "with target.open('a', encoding='utf-8') as f:\n"
                f"    f.write({u2!r} + '\\n')\n"
                "    f.flush()\n"
                f"pathlib.Path({str(step1_flag)!r}).write_text('1', encoding='utf-8')\n"
                f"while not pathlib.Path({str(allow_finish_flag)!r}).exists():\n"
                "    time.sleep(0.02)\n"
                "with target.open('a', encoding='utf-8') as f:\n"
                f"    f.write({u3!r} + '\\n')\n"
                "    f.flush()\n"
                "print('wrote 2 URLs cleanly', flush=True)\n"
            ),
        )

        win, db, _, _ = self._build_window_with_script(tmp_path, script, [u1])
        watcher_events: List[tuple] = []
        win.source_watcher.source_changed.connect(lambda k, p: watcher_events.append((k, list(p))))
        try:
            win.show()
            qapp.processEvents()
            assert win.table_model.rowCount() == 1

            assert win.scraper_runner.start() is True
            assert _wait_until(qapp, lambda: step1_flag.exists(), timeout_ms=5000)

            # While active scraper is mid-run, banner MUST NOT appear and table MUST NOT auto-reload
            assert win.source_watcher.notifications_deferred is True
            assert not _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=250)
            assert win.reload_banner.isVisible() is False
            assert watcher_events == []
            assert win.table_model.rowCount() == 1

            # Manual reload while active scraper runs is refused safely
            assert win.reload_current_source(preserve_existing_on_error=True) is False
            assert win.table_model.rowCount() == 1

            # Let scraper finish writing u3 and exit
            allow_finish_flag.write_text("go", encoding="utf-8")
            assert _wait_until(
                qapp,
                lambda: win.scraper_runner.state == ScraperState.COMPLETED,
                timeout_ms=5000,
            )

            # Watcher resumes cleanly, coalesces writes into ONE banner notification without auto-reloading
            assert win.source_watcher.notifications_deferred is False
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)
            assert len(watcher_events) == 1
            assert win.table_model.rowCount() == 1  # Strictly user-controlled reload!

            # User clicks Reload Now -> sees complete snapshot [u1, u2, u3]
            win.btn_banner_reload.click()
            qapp.processEvents()
            assert win.reload_banner.isVisible() is False
            assert win.table_model.rowCount() == 3

            # CAND-05 still catches subsequent external edits after runner finished
            u4 = "https://www.udemy.com/course/course-4/?couponCode=C4"
            links_file.write_text(f"{u1}\n{u2}\n{u3}\n{u4}\n", encoding="utf-8")
            assert _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=2000)
        finally:
            allow_finish_flag.write_text("go", encoding="utf-8")
            if win.scraper_runner.is_running():
                _wait_until(qapp, lambda: not win.scraper_runner.is_running(), timeout_ms=3000)
            win.close()

    def test_failed_scraper_run_without_change_shows_no_banner_and_never_reloads(
        self, qapp, tmp_path
    ):
        u1 = "https://www.udemy.com/course/course-1/?couponCode=C1"
        fail_script = _write_script(
            tmp_path,
            "failing_scraper.py",
            "import sys\nprint('connection error', file=sys.stderr, flush=True)\nsys.exit(2)\n",
        )
        win, db, links_file, _ = self._build_window_with_script(tmp_path, fail_script, [u1])
        try:
            win.show()
            qapp.processEvents()
            before_hash = _file_sha256(links_file)

            assert win.scraper_runner.start() is True
            assert _wait_until(
                qapp,
                lambda: win.scraper_runner.state == ScraperState.FAILED,
                timeout_ms=5000,
            )

            assert win.source_watcher.notifications_deferred is False
            assert not _wait_until(qapp, lambda: win.reload_banner.isVisible(), timeout_ms=200)
            assert win.reload_banner.isVisible() is False
            assert win.table_model.rowCount() == 1
            assert _file_sha256(links_file) == before_hash

            # Failed scraper writing partial line must still never trigger auto-reload
            partial_fail = _write_script(
                tmp_path,
                "partial_fail_scraper.py",
                (
                    "import pathlib, sys\n"
                    f"with pathlib.Path({str(links_file)!r}).open('a', encoding='utf-8') as f:\n"
                    "    f.write('https://www.udemy.com/course/partial-5/?couponCode=C5\\n')\n"
                    "sys.exit(1)\n"
                ),
            )
            win.scraper_runner._entry_script = partial_fail
            assert win.scraper_runner.start() is True
            assert _wait_until(
                qapp,
                lambda: not win.scraper_runner.is_running() and win.scraper_runner.state == ScraperState.FAILED,
                timeout_ms=5000,
            )
            qapp.processEvents()
            assert win.table_model.rowCount() == 1  # Never auto-reloaded

            # Probing non-existent lock never creates a lock file, and reopening dialog retains logs
            assert check_external_scraper_lock(tmp_path / "never_created.lock") is False
            assert (tmp_path / "never_created.lock").exists() is False
            dlg = win.open_scraper_runner()
            assert dlg is not None
            assert dlg.output_log.document().blockCount() <= MAX_RUNNER_LOG_LINES
            assert "exit code 1" in dlg.output_log.toPlainText().lower()
        finally:
            win.close()
