"""
tests/test_phase7_3_component1_frozen_dispatch.py
==================================================

Focused verification suite for Phase 7.3 — Component 1: Frozen Executable Dispatch.

All tests execute in isolated temporary directories (`tmp_path`) using ``UDEMY_DATA_DIR``,
mocked/stub subprocess commands, zero live Telegram network calls, and zero touches
to protected production data.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from udemy_common.entry_dispatch import (
    RUN_SCRAPER_FLAG,
    configure_standard_streams,
    dispatch_scraper_cli,
    extract_scraper_cli_args,
    should_dispatch_scraper,
)
from udemy_link_manager.config import PROJECT_ROOT
from udemy_link_manager.services.scraper_runner import (
    DEFAULT_SCRAPER_ENTRY_SCRIPT,
    ScraperRunner,
    ScraperState,
    build_scraper_command,
    check_external_scraper_lock,
)
from udemy_scraper import file_lock


@pytest.fixture
def qapp():
    """Local offscreen QApplication fixture (avoids touching tests/conftest.py)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication(["--platform", "offscreen"])
    return app


def _wait_until(app, predicate, timeout_ms: int = 8000) -> bool:
    """Pump Qt events cleanly until predicate() becomes True or timeout expires."""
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


class TestEntryDispatchAndPreQtIsolation:
    """AC-1 & AC-3: Stdlib-only early dispatch, PySide6 non-import, and patchable run_app."""

    def test_entry_dispatch_module_has_zero_gui_or_telethon_imports(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        probe = (
            "import sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            "import udemy_common.entry_dispatch as ed\n"
            "assert not any(m.startswith(('PySide6', 'telethon', 'udemy_link_manager')) for m in sys.modules), "
            "[m for m in sys.modules if m.startswith(('PySide6', 'telethon', 'udemy_link_manager'))]\n"
            "print('DISPATCH_IMPORT_CLEAN')\n"
        )
        res = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr
        assert "DISPATCH_IMPORT_CLEAN" in res.stdout

    def test_should_dispatch_and_arg_extraction(self):
        assert should_dispatch_scraper([]) is False
        assert should_dispatch_scraper(["UdemyLinkManager.exe"]) is False
        assert should_dispatch_scraper(["UdemyLinkManager.exe", "--test"]) is False
        assert should_dispatch_scraper(["UdemyLinkManager.exe", "--channel", "--run-scraper"]) is False
        assert should_dispatch_scraper(["UdemyLinkManager.exe", RUN_SCRAPER_FLAG]) is True
        assert should_dispatch_scraper(["UdemyLinkManager.exe", RUN_SCRAPER_FLAG, "--full", "--limit", "5"]) is True

        assert extract_scraper_cli_args(["UdemyLinkManager.exe", RUN_SCRAPER_FLAG, "--full", "--limit", "5"]) == [
            "--full",
            "--limit",
            "5",
        ]
        with pytest.raises(ValueError, match="--run-scraper"):
            extract_scraper_cli_args(["UdemyLinkManager.exe", "--test"])

    def test_dispatch_preserves_exit_codes_and_explicit_system_exit(self):
        code = dispatch_scraper_cli(
            ["app.exe", RUN_SCRAPER_FLAG, "--custom"],
            cli_runner=lambda args: 7 if args == ["--custom"] else 1,
        )
        assert code == 7

        code_none = dispatch_scraper_cli(
            ["app.exe", RUN_SCRAPER_FLAG],
            cli_runner=lambda _args: None,
        )
        assert code_none == 0

        def _raise_exit(_args):
            raise SystemExit(11)

        with pytest.raises(SystemExit) as exc_info:
            dispatch_scraper_cli(["app.exe", RUN_SCRAPER_FLAG], cli_runner=_raise_exit)
        assert exc_info.value.code == 11

    def test_open_link_manager_import_and_run_scraper_never_load_pyside6_or_instance_lock(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        data_root = tmp_path / "isolated_dispatch_data"
        unrelated_cwd = tmp_path / "unrelated_cwd"
        unrelated_cwd.mkdir()

        env = dict(os.environ)
        env["UDEMY_DATA_DIR"] = str(data_root)
        env.pop("TELEGRAM_API_ID", None)
        env.pop("TELEGRAM_API_HASH", None)

        # 1. Subprocess CLI run via open_link_manager.py --run-scraper --test
        cli_proc = subprocess.run(
            [sys.executable, str(repo_root / "open_link_manager.py"), RUN_SCRAPER_FLAG, "--test"],
            cwd=str(unrelated_cwd),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert cli_proc.returncode == 0, f"stderr={cli_proc.stderr}\nstdout={cli_proc.stdout}"
        assert "All 25 self-tests passed." in cli_proc.stdout
        assert not (data_root / "data" / "state" / "opened_links.oslock").exists()
        assert not (data_root / "data" / "state" / "opened_links.sqlite3").exists()

        # 2. Prove inside process executing open_link_manager.main() that PySide6 never loaded
        probe = (
            "import sys\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import open_link_manager\n"
            "assert 'PySide6' not in sys.modules, 'Import must not load PySide6'\n"
            "assert callable(open_link_manager.run_app)\n"
            "sys.argv = ['open_link_manager.py', '--run-scraper', '--test']\n"
            "try:\n"
            "    open_link_manager.main()\n"
            "except SystemExit as exc:\n"
            "    assert exc.code == 0, f'Unexpected exit {exc.code}'\n"
            "assert 'PySide6' not in sys.modules, 'Dispatch must not load PySide6'\n"
            "assert not any(m.startswith('PySide6') for m in sys.modules)\n"
            "print('PRE_QT_DISPATCH_OK')\n"
        )
        inproc = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(unrelated_cwd),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert inproc.returncode == 0, f"stderr={inproc.stderr}\nstdout={inproc.stdout}"
        assert "PRE_QT_DISPATCH_OK" in inproc.stdout

    def test_lazy_run_app_wrapper_preserves_patching_and_forwarding(self):
        import open_link_manager

        with patch("udemy_link_manager.app.run_app", return_value=99) as mock_real_run_app:
            rc = open_link_manager.run_app(["open_link_manager.py"])
            assert rc == 99
            mock_real_run_app.assert_called_once_with(["open_link_manager.py"])

        with patch("open_link_manager.run_app", return_value=42) as mock_wrapper:
            with patch.object(sys, "argv", ["open_link_manager.py"]):
                with pytest.raises(SystemExit) as exc_info:
                    open_link_manager.main()
            assert exc_info.value.code == 42
            mock_wrapper.assert_called_once_with(["open_link_manager.py"])


class TestFrozenAndSourceScraperRunnerDispatch:
    """AC-2, AC-3, AC-4, AC-7: Command building, frozen dispatch, UTF-8 pipes & env inheritance."""

    def test_build_scraper_command_source_vs_frozen(self, monkeypatch, tmp_path):
        # Default source mode stays identical to Phase 6.3.2
        exe, args = build_scraper_command(frozen=False)
        assert exe == sys.executable
        assert args == [str(DEFAULT_SCRAPER_ENTRY_SCRIPT)]

        # Frozen mode uses --run-scraper subcommand without main.py
        fake_exe = tmp_path / "UdemyLinkManager.exe"
        f_exe, f_args = build_scraper_command(
            mode="full",
            limit=25,
            channel="udemyzap",
            python_executable=str(fake_exe),
            frozen=True,
        )
        assert f_exe == str(fake_exe)
        assert f_args == [RUN_SCRAPER_FLAG, "--full", "--limit", "25", "--channel", "udemyzap"]

        # Explicit entry_script takes precedence when testing script fixtures
        custom_script = tmp_path / "custom.py"
        c_exe, c_args = build_scraper_command(entry_script=custom_script, frozen=True)
        assert c_exe == sys.executable
        assert c_args == [str(custom_script)]

        # Auto-detect sys.frozen=True
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        auto_exe, auto_args = build_scraper_command(mode="fill_gaps")
        assert auto_exe == sys.executable
        assert auto_args == [RUN_SCRAPER_FLAG, "--fill-gaps"]

    def test_frozen_scraper_runner_executes_without_main_py_on_disk(self, qapp, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        # Empty working root lacking main.py completely
        empty_app_root = tmp_path / "ProgramFiles_Like"
        empty_app_root.mkdir()
        assert not (empty_app_root / "main.py").exists()

        # Wrapper binary simulating a frozen single-executable supporting --run-scraper
        wrapper = tmp_path / "UdemyLinkManagerSim.cmd"
        boot_py = tmp_path / "sim_frozen_entry.py"
        boot_py.write_text(
            (
                "import sys\n"
                "sys.frozen = True\n"
                f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
                f"sys.path.insert(0, {str(repo_root)!r})\n"
                "from udemy_common.entry_dispatch import should_dispatch_scraper, dispatch_scraper_cli\n"
                "import open_link_manager\n"
                "assert 'PySide6' not in sys.modules\n"
                "assert should_dispatch_scraper(sys.argv) is True\n"
                "print('RECEIVED_ARGS=' + repr(sys.argv[1:]), flush=True)\n"
                "rc = dispatch_scraper_cli(['UdemyLinkManager.exe', '--run-scraper', '--test'], app_root=None, frozen=False)\n"
                "assert 'PySide6' not in sys.modules\n"
                "raise SystemExit(rc)\n"
            ),
            encoding="utf-8",
        )
        wrapper.write_text(
            f'@echo off\r\n"{sys.executable}" "{boot_py}" %*\r\n',
            encoding="utf-8",
        )

        # Configure isolated data dir so test stays completely sandboxed
        isolated_data = tmp_path / "frozen_runner_data"
        old_val = os.environ.get("UDEMY_DATA_DIR")
        os.environ["UDEMY_DATA_DIR"] = str(isolated_data)
        try:
            runner = ScraperRunner(
                project_root=empty_app_root,
                python_executable=str(wrapper),
                lock_file=isolated_data / ".extractor.lock",
                frozen=True,
            )
            finished = []
            runner.run_finished.connect(lambda res: finished.append(res))

            assert runner.start(mode="full", limit=15, channel="udemyzap") is True
            assert _wait_until(qapp, lambda: len(finished) == 1, timeout_ms=10000)
            assert finished[0].state == ScraperState.COMPLETED, runner.get_log_lines()
            assert finished[0].exit_code == 0
            logs = "\n".join(runner.get_log_lines())
            assert "RECEIVED_ARGS=['--run-scraper', '--full', '--limit', '15', '--channel', 'udemyzap']" in logs
            assert "All 25 self-tests passed." in logs
            assert not (isolated_data / "data" / "state" / "opened_links.oslock").exists()
        finally:
            if old_val is None:
                os.environ.pop("UDEMY_DATA_DIR", None)
            else:
                os.environ["UDEMY_DATA_DIR"] = old_val

    def test_frozen_missing_executable_triggers_async_failed_to_start(self, qapp, tmp_path):
        empty_app_root = tmp_path / "no_main_py"
        empty_app_root.mkdir()

        runner = ScraperRunner(
            project_root=empty_app_root,
            python_executable="definitely_missing_frozen_exe_731",
            lock_file=tmp_path / ".extractor.lock",
            frozen=True,
        )
        errors = []
        finished = []
        runner.error_message.connect(lambda msg: errors.append(msg))
        runner.run_finished.connect(lambda res: finished.append(res))

        assert runner.start() is True
        assert _wait_until(qapp, lambda: len(finished) == 1, timeout_ms=5000)
        assert finished[0].state == ScraperState.FAILED
        assert finished[0].exit_code == -1
        assert runner.is_running() is False
        assert errors

    def test_utf8_pipe_encoding_and_unicode_logs_over_qprocess(self, qapp, tmp_path, monkeypatch):
        repo_root = Path(__file__).resolve().parent.parent
        # Ensure clean parent without pre-existing UTF-8 overrides
        monkeypatch.delenv("PYTHONUTF8", raising=False)
        monkeypatch.delenv("PYTHONIOENCODING", raising=False)

        unicode_script = tmp_path / "unicode_emit.py"
        unicode_script.write_text(
            (
                "import os, sys\n"
                f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
                "from udemy_common.entry_dispatch import configure_standard_streams\n"
                "assert os.environ.get('PYTHONUTF8') == '1'\n"
                "assert os.environ.get('PYTHONIOENCODING') == 'utf-8'\n"
                "configure_standard_streams()\n"
                "print('BOX=' + ('\\u2550' * 5) + '\\u2500', flush=True)\n"
                "print('PUNCT=em\\u2014en\\u2013ell\\u2026', flush=True)\n"
                "print('ERR_UNICODE=\\u2550ok', file=sys.stderr, flush=True)\n"
            ),
            encoding="utf-8",
        )
        runner = ScraperRunner(
            project_root=tmp_path,
            entry_script=unicode_script,
            lock_file=tmp_path / ".extractor.lock",
        )
        finished = []
        runner.run_finished.connect(lambda res: finished.append(res))

        assert runner.start() is True
        assert _wait_until(qapp, lambda: len(finished) == 1, timeout_ms=5000)
        assert finished[0].state == ScraperState.COMPLETED, runner.get_log_lines()
        assert finished[0].exit_code == 0

        joined = "\n".join(runner.get_log_lines())
        assert "BOX=\u2550\u2550\u2550\u2550\u2550\u2500" in joined
        assert "PUNCT=em\u2014en\u2013ell\u2026" in joined
        assert "[stderr] ERR_UNICODE=\u2550ok" in joined
        assert "\ufffd" not in joined

    def test_none_standard_streams_handled_safely_without_touching_stdin(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        probe = (
            "import logging, sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            "from udemy_common.entry_dispatch import dispatch_scraper_cli\n"
            "sentinel_stdin = sys.stdin\n"
            "sys.stdout = None\n"
            "sys.stderr = None\n"
            "def _cli(_args):\n"
            "    assert sys.stdin is sentinel_stdin, 'stdin must remain untouched'\n"
            "    assert sys.stdout is not None and sys.stderr is not None\n"
            "    print('SAFE_PRINT_UNICODE \\u2550 \\u2026')\n"
            "    print('SAFE_STDERR \\u2500', file=sys.stderr)\n"
            "    h = logging.StreamHandler(sys.stderr)\n"
            "    h.emit(logging.LogRecord('t', logging.INFO, 'x.py', 1, 'LOG \\u2550', (), None))\n"
            "    return 0\n"
            "rc = dispatch_scraper_cli(['exe', '--run-scraper'], cli_runner=_cli)\n"
            "assert rc == 0\n"
        )
        res = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"stderr={res.stderr}\nstdout={res.stdout}"

    def test_runtime_env_and_data_dir_inheritance_from_unrelated_cwd(self, qapp, tmp_path, monkeypatch):
        repo_root = Path(__file__).resolve().parent.parent
        custom_data = tmp_path / "custom_env_data"
        custom_env_file = tmp_path / "explicit.env"
        custom_env_file.write_text("TELEGRAM_CHANNEL=from_explicit_env\n", encoding="utf-8")
        unrelated_cwd = tmp_path / "System32_Simulated"
        unrelated_cwd.mkdir()

        monkeypatch.setenv("UDEMY_DATA_DIR", str(custom_data))
        monkeypatch.setenv("UDEMY_ENV_FILE", str(custom_env_file))
        monkeypatch.setenv("UDEMY_APP_MODE", "auto")

        wrapper = tmp_path / "EnvProbeApp.cmd"
        probe_py = tmp_path / "env_probe.py"
        probe_py.write_text(
            (
                "import sys\n"
                f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
                f"sys.path.insert(0, {str(repo_root)!r})\n"
                "import udemy_scraper.config as sc\n"
                "print('CHILD_DATA_ROOT=' + str(sc.DATA_ROOT), flush=True)\n"
                "print('CHILD_ENV_FILE=' + str(sc.ENV_FILE), flush=True)\n"
                "print('CHILD_LOCK_FILE=' + str(sc.LOCK_FILE), flush=True)\n"
                "print('CHILD_CHANNEL=' + sc.CHANNEL, flush=True)\n"
            ),
            encoding="utf-8",
        )
        wrapper.write_text(
            f'@echo off\r\n"{sys.executable}" "{probe_py}" %*\r\n',
            encoding="utf-8",
        )

        runner = ScraperRunner(
            project_root=unrelated_cwd,
            python_executable=str(wrapper),
            lock_file=custom_data / ".extractor.lock",
            frozen=True,
        )
        finished = []
        runner.run_finished.connect(lambda res: finished.append(res))

        assert runner.start() is True
        assert _wait_until(qapp, lambda: len(finished) == 1, timeout_ms=8000)
        assert finished[0].state == ScraperState.COMPLETED

        logs = "\n".join(runner.get_log_lines())
        assert f"CHILD_DATA_ROOT={custom_data.resolve()}" in logs
        assert f"CHILD_ENV_FILE={custom_env_file.resolve()}" in logs
        assert f"CHILD_LOCK_FILE={(custom_data / '.extractor.lock').resolve()}" in logs
        assert "CHILD_CHANNEL=from_explicit_env" in logs


class TestNonTruncatingFileLockAndCrashRecovery:
    """AC-6: Non-truncating OS lock acquisition, PID preservation, and crash cleanup."""

    def test_contention_never_truncates_active_owner_pid_or_deletes_lock(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        lock_path = tmp_path / ".extractor.lock"
        ready_flag = tmp_path / "holder_ready.flag"
        release_flag = tmp_path / "holder_release.flag"

        holder_code = (
            "import pathlib, sys, time\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            "from udemy_scraper import file_lock\n"
            f"lp = pathlib.Path({str(lock_path)!r})\n"
            "assert file_lock.acquire_lock(lp) is True\n"
            f"pathlib.Path({str(ready_flag)!r}).write_text('1', encoding='utf-8')\n"
            f"while not pathlib.Path({str(release_flag)!r}).exists():\n"
            "    time.sleep(0.02)\n"
            # Explicitly close without unlink just before exit so test can read exact preserved PID bytes
            "if file_lock._lock_handle:\n"
            "    file_lock._lock_handle.close()\n"
            "    file_lock._lock_handle = None\n"
        )
        holder = subprocess.Popen(
            [sys.executable, "-c", holder_code],
            cwd=str(tmp_path),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 5.0
            while not ready_flag.exists():
                assert time.monotonic() < deadline, "Holder did not acquire lock in time"
                time.sleep(0.02)

            # GUI read-only probe detects active lock without truncation
            assert check_external_scraper_lock(lock_path) is True

            # Second process fails acquisition cleanly without truncating holder PID
            contender_code = (
                "import pathlib, sys\n"
                f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
                "from udemy_scraper import file_lock\n"
                f"assert file_lock.acquire_lock(pathlib.Path({str(lock_path)!r})) is False\n"
                "print('CONTENDER_BLOCKED')\n"
            )
            contender = subprocess.run(
                [sys.executable, "-c", contender_code],
                cwd=str(tmp_path),
                capture_output=True,
                text=True,
                check=False,
            )
            assert contender.returncode == 0, contender.stderr
            assert "CONTENDER_BLOCKED" in contender.stdout
            assert lock_path.exists()

            release_flag.write_text("go", encoding="utf-8")
            out, err = holder.communicate(timeout=5)
            assert holder.returncode == 0, err

            # Verify PID written by holder was NEVER truncated to 0 bytes by contended process
            assert lock_path.exists()
            preserved = lock_path.read_bytes()
            assert preserved == str(holder.pid).encode("ascii")
        finally:
            if holder.poll() is None:
                holder.kill()
                holder.wait(timeout=3)

    def test_crashed_owner_releases_kernel_lock_for_next_run(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        lock_path = tmp_path / ".extractor.lock"
        ready_flag = tmp_path / "crash_holder_ready.flag"

        crasher_code = (
            "import pathlib, sys, time\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            "from udemy_scraper import file_lock\n"
            f"assert file_lock.acquire_lock(pathlib.Path({str(lock_path)!r})) is True\n"
            f"pathlib.Path({str(ready_flag)!r}).write_text('1', encoding='utf-8')\n"
            "while True:\n"
            "    time.sleep(0.05)\n"
        )
        crasher = subprocess.Popen([sys.executable, "-c", crasher_code], cwd=str(tmp_path))
        try:
            deadline = time.monotonic() + 5.0
            while not ready_flag.exists():
                assert time.monotonic() < deadline
                time.sleep(0.02)

            assert check_external_scraper_lock(lock_path) is True
            crasher.kill()
            crasher.wait(timeout=5)

            assert check_external_scraper_lock(lock_path) is False
            assert file_lock.acquire_lock(lock_path) is True
            assert lock_path.exists()
            file_lock.release_lock(lock_path)
            assert not lock_path.exists()
        finally:
            if crasher.poll() is None:
                crasher.kill()
                crasher.wait(timeout=3)
            if file_lock._lock_handle is not None:
                file_lock.release_lock(lock_path)
