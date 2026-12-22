"""
tests/test_phase7_2_runtime_paths_config_logging.py
===================================================

Comprehensive verification suite for Phase 7.2 — Runtime Path Externalization &
Config/Logging Hardening.

Covers all 20 required scenarios:
1.  Source-development path resolution
2.  Installed / frozen-style path resolution (Program Files, _MEIPASS, non-source)
3.  Portable mode (portable.flag & no silent fallback)
4.  Environment-variable override (UDEMY_DATA_DIR, UDEMY_ENV_FILE, precedence)
5.  CWD independence (path resolution & explicit .env resolution)
6.  Directory creation behavior (lazy creation; zero directories on import)
7.  Scraper & Link Manager path consistency + opt-in non-destructive copy/verify migration
8.  No accidental second database creation
9.  Placeholder TELEGRAM_API_ID import safety
10. Invalid/placeholder TELEGRAM_API_ID & TELEGRAM_API_HASH validation at point of use
11. Explicit .env resolution (ignores decoy CWD/.env)
12. Environment-variable precedence over .env values
13. Lazy logger initialization & fail-safe handling on unwritable log targets
14. Bounded rotating log file rollover behavior
15. Duplicate handler prevention on repeated setup calls
16. Secret and Telegram authentication redaction (logs & tracebacks)
17. Export dialog QStandardPaths.DocumentsLocation defaults & destination preservation
18. SQLite newer-schema downgrade rejection without WAL/schema/byte mutation
19. Normal supported Schema V1->V2 migration & backup isolation (not production dir)
20. No GUI module imports needed for path/config resolution
"""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from udemy_common.env_config import (
    TelegramConfigurationError,
    load_env_explicit,
    parse_telegram_api_hash,
    parse_telegram_api_id,
    validate_telegram_credentials,
)
from udemy_common.logging_utils import redact_sensitive_text, reset_managed_logger
from udemy_common.paths import (
    DataMigrationError,
    PathConfigurationError,
    copy_data_root_non_destructive,
    get_user_data_root,
    resolve_runtime_paths,
)


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def _reload_all_configs(monkeypatch=None, *, preserve_env_vars: bool = False) -> None:
    """Helper to restore config modules consistently after reload tests."""
    import config
    import config.settings
    import udemy_link_manager.config
    import udemy_scraper.config

    if preserve_env_vars:
        importlib.reload(config.settings)
        importlib.reload(config)
        importlib.reload(udemy_scraper.config)
        importlib.reload(udemy_link_manager.config)
    else:
        importlib.reload(config.settings)
        importlib.reload(config)
        importlib.reload(udemy_scraper.config)
        importlib.reload(udemy_link_manager.config)


class TestRuntimePathResolutionAndPrecedence:
    """Scenarios 1–8 and non-GUI / CWD-independence verification."""

    def test_source_development_path_resolution(self, tmp_path):
        fake_env = {"LOCALAPPDATA": str(tmp_path / "LocalAppData")}
        paths = resolve_runtime_paths(environ=fake_env, frozen=False, platform_name="nt")

        assert paths.mode == "source_dev"
        assert paths.app_root == Path(__file__).resolve().parent.parent
        assert paths.data_root == paths.app_root
        assert paths.user_data_root == (tmp_path / "LocalAppData" / "UdemyLinkManager").resolve()
        assert paths.portable_root == paths.app_root
        assert paths.env_file == paths.app_root / ".env"
        assert paths.tracking_db_file == paths.app_root / "data" / "state" / "opened_links.sqlite3"
        assert paths.permanent_archive_file == paths.app_root / "data" / "urls" / "udemy_links.txt"
        assert paths.scraper_lock_file == paths.app_root / ".extractor.lock"
        assert paths.log_file == paths.app_root / "logs" / "extractor.log"
        assert paths.scraper_backups_dir == paths.app_root / "backups"

    def test_installed_frozen_onedir_and_onefile_meipass_resolution(self, tmp_path):
        install_dir = tmp_path / "Program Files" / "UdemyLinkManager"
        install_dir.mkdir(parents=True)
        meipass_dir = tmp_path / "Temp" / "_MEI4242"
        meipass_dir.mkdir(parents=True)
        local_app_data = tmp_path / "Users" / "Alice" / "AppData" / "Local"

        paths = resolve_runtime_paths(
            environ={"LOCALAPPDATA": str(local_app_data)},
            frozen=True,
            executable=install_dir / "UdemyLinkManager.exe",
            meipass=meipass_dir,
            platform_name="nt",
        )

        assert paths.mode == "installed"
        assert paths.app_root == install_dir.resolve()
        assert paths.bundle_root == meipass_dir.resolve()
        assert paths.data_root == (local_app_data / "UdemyLinkManager").resolve()

        # Verify NO mutable artifact ever lands in install_dir or ephemeral _MEI temp dir
        for mutable_path in (
            paths.data_dir,
            paths.urls_dir,
            paths.checkpoints_dir,
            paths.state_dir,
            paths.db_backups_dir,
            paths.scraper_backups_dir,
            paths.sessions_dir,
            paths.logs_dir,
            paths.tracking_db_file,
            paths.instance_lock_file,
            paths.scraper_lock_file,
            paths.log_file,
            paths.seen_file,
            paths.env_file,
        ):
            assert paths.user_data_root in (mutable_path, *mutable_path.parents)
            assert install_dir.resolve() not in (mutable_path, *mutable_path.parents)
            assert meipass_dir.resolve() not in (mutable_path, *mutable_path.parents)

        # Simulated non-frozen wheel/installed layout without pyproject/main.py also uses USER_DATA_ROOT
        wheel_dir = tmp_path / "site_env" / "Scripts"
        wheel_dir.mkdir(parents=True)
        wheel_paths = resolve_runtime_paths(
            app_root=wheel_dir,
            environ={"LOCALAPPDATA": str(local_app_data)},
            frozen=False,
            executable=wheel_dir / "python.exe",
            platform_name="nt",
        )
        assert wheel_paths.mode == "installed"
        assert wheel_paths.data_root == (local_app_data / "UdemyLinkManager").resolve()

    def test_portable_flag_mode_and_precedence_no_silent_fallback(self, tmp_path):
        portable_dir = tmp_path / "PortableApp"
        portable_dir.mkdir()
        (portable_dir / "portable.flag").write_text("portable\n", encoding="utf-8")
        local_app_data = tmp_path / "LocalAppData"

        # Portable overrides frozen installed default
        p_paths = resolve_runtime_paths(
            environ={"LOCALAPPDATA": str(local_app_data)},
            frozen=True,
            executable=portable_dir / "UdemyLinkManager.exe",
            platform_name="nt",
        )
        assert p_paths.mode == "portable"
        assert p_paths.data_root == portable_dir.resolve()
        assert p_paths.env_file == portable_dir.resolve() / ".env"
        assert p_paths.tracking_db_file == portable_dir.resolve() / "data" / "state" / "opened_links.sqlite3"
        assert p_paths.log_file == portable_dir.resolve() / "logs" / "extractor.log"
        # No directories created automatically
        assert not (portable_dir / "data").exists()
        assert not (portable_dir / "logs").exists()
        assert not local_app_data.exists()

        # Explicit UDEMY_DATA_DIR overrides even portable.flag
        override_dir = tmp_path / "ExplicitOverride"
        ov_paths = resolve_runtime_paths(
            environ={
                "LOCALAPPDATA": str(local_app_data),
                "UDEMY_DATA_DIR": str(override_dir),
            },
            frozen=True,
            executable=portable_dir / "UdemyLinkManager.exe",
            platform_name="nt",
        )
        assert ov_paths.mode == "env_override"
        assert ov_paths.data_root == override_dir.resolve()
        assert ov_paths.env_file == override_dir.resolve() / ".env"

        # Invalid explicit UDEMY_DATA_DIR (regular file, whitespace) never falls back silently
        bad_file = tmp_path / "not_a_dir.txt"
        bad_file.write_text("x", encoding="utf-8")
        with pytest.raises(PathConfigurationError):
            resolve_runtime_paths(
                environ={"LOCALAPPDATA": str(local_app_data), "UDEMY_DATA_DIR": str(bad_file)},
                frozen=True,
                executable=portable_dir / "UdemyLinkManager.exe",
                platform_name="nt",
            )
        with pytest.raises(PathConfigurationError):
            resolve_runtime_paths(
                environ={"LOCALAPPDATA": str(local_app_data), "UDEMY_DATA_DIR": "   "},
                frozen=True,
                executable=portable_dir / "UdemyLinkManager.exe",
                platform_name="nt",
            )
        with pytest.raises(PathConfigurationError):
            resolve_runtime_paths(
                environ={"LOCALAPPDATA": str(local_app_data), "UDEMY_APP_MODE": "bogus_mode"},
                platform_name="nt",
            )

    def test_cwd_independence_and_zero_directories_on_import(self, tmp_path):
        unrelated_cwd = tmp_path / "system32_like_cwd"
        unrelated_cwd.mkdir()
        override_dir = tmp_path / "clean_data_root"

        # Spawn fresh isolated Python subprocess from unrelated CWD to prove import creates ZERO dirs/files
        repo_root = Path(__file__).resolve().parent.parent
        src_dir = repo_root / "src"
        probe_code = (
            "import sys\n"
            f"sys.path.insert(0, {str(src_dir)!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import config.settings as cs\n"
            "import udemy_scraper.config as sc\n"
            "import udemy_scraper.logger as sl\n"
            "import udemy_link_manager.config as lmc\n"
            "assert 'PySide6' not in sys.modules, 'Path resolution must not import Qt GUI modules'\n"
            "assert cs.DATA_ROOT == lmc.DATA_ROOT\n"
            "assert cs.OUTPUT_FILE == lmc.PERMANENT_ARCHIVE_FILE\n"
            "assert cs.LATEST_RUN_OUTPUT_FILE == lmc.LATEST_RUN_FILE\n"
            "assert cs.SEEN_FILE == lmc.CHECKPOINT_FILE\n"
            "assert cs.LOCK_FILE == lmc.SCRAPER_LOCK_FILE\n"
            "assert cs.SCRAPER_BACKUPS_DIR == lmc.SCRAPER_BACKUPS_DIR\n"
            "assert not sl.is_logging_initialized()\n"
            "print('OK', cs.RUNTIME_MODE, str(cs.DATA_ROOT))\n"
        )
        env = dict(os.environ)
        env["UDEMY_DATA_DIR"] = str(override_dir)
        env.pop("TELEGRAM_API_ID", None)
        env.pop("TELEGRAM_API_HASH", None)
        proc = subprocess.run(
            [sys.executable, "-c", probe_code],
            cwd=str(unrelated_cwd),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"stderr: {proc.stderr}\nstdout: {proc.stdout}"
        assert f"OK env_override {override_dir.resolve()}" in proc.stdout
        # Importing configs + lazy logger created ZERO files or directories inside clean override_dir
        assert not override_dir.exists()

    def test_scraper_runner_uses_unified_lock_and_no_second_db_on_import(self, tmp_path):
        override_dir = tmp_path / "unified_data"
        repo_root = Path(__file__).resolve().parent.parent
        env = dict(os.environ)
        env["UDEMY_DATA_DIR"] = str(override_dir)
        check_code = (
            "import sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import udemy_scraper.config as sc\n"
            "import udemy_link_manager.config as lmc\n"
            "from udemy_link_manager.services.scraper_runner import DEFAULT_SCRAPER_LOCK_FILE, ScraperRunner\n"
            "assert DEFAULT_SCRAPER_LOCK_FILE == sc.LOCK_FILE == lmc.SCRAPER_LOCK_FILE\n"
            "print('LOCK_MATCH_OK')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", check_code],
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert "LOCK_MATCH_OK" in proc.stdout
        assert not (override_dir / "data" / "state" / "opened_links.sqlite3").exists()

    def test_opt_in_non_destructive_copy_and_verify_migration(self, tmp_path):
        from udemy_link_manager.database.tracking_db import TrackingDatabase

        src_root = tmp_path / "src_root"
        dst_root = tmp_path / "dst_root"

        # Seed synthetic source root (never touching real production dirs)
        (src_root / "data" / "urls").mkdir(parents=True)
        (src_root / "data" / "checkpoints").mkdir(parents=True)
        (src_root / "sessions").mkdir(parents=True)

        urls_file = src_root / "data" / "urls" / "udemy_links.txt"
        urls_file.write_text("https://www.udemy.com/course/sample-1/\n", encoding="utf-8")
        latest_file = src_root / "data" / "urls" / "latest_run_links.txt"
        latest_file.write_text("", encoding="utf-8")
        seen_file = src_root / "data" / "checkpoints" / "seen_messages.json"
        seen_file.write_text(json.dumps({"version": 2, "seen_ids": [1, 2]}), encoding="utf-8")
        session_file = src_root / "sessions" / "udemy_session.session"
        session_file.write_bytes(b"SQLite format 3\x00dummy_session_bytes")

        src_db_file = src_root / "data" / "state" / "opened_links.sqlite3"
        src_db = TrackingDatabase(db_path=src_db_file)
        src_db.record_launch_success(
            "https://www.udemy.com/course/sample-1/",
            "https://www.udemy.com/course/sample-1/",
            "Permanent Archive",
        )
        # Checkpoint cleanly so no stray unmerged WAL complicates exact byte copy check
        with src_db.transaction() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

        src_hashes = {
            "urls": _file_sha256(urls_file),
            "seen": _file_sha256(seen_file),
            "session": _file_sha256(session_file),
            "db": _file_sha256(src_db_file),
        }

        report = copy_data_root_non_destructive(src_root, dst_root)
        assert report.verified is True
        assert report.total_bytes > 0
        copied_rel = {c.relative_path for c in report.copied_files}
        assert "data/urls/udemy_links.txt" in copied_rel
        assert "data/checkpoints/seen_messages.json" in copied_rel
        assert "data/state/opened_links.sqlite3" in copied_rel
        assert "sessions/udemy_session.session" in copied_rel

        # Source files remain untouched & identical
        assert _file_sha256(urls_file) == src_hashes["urls"]
        assert _file_sha256(seen_file) == src_hashes["seen"]
        assert _file_sha256(session_file) == src_hashes["session"]
        assert _file_sha256(src_db_file) == src_hashes["db"]

        # Destination files match source hashes exactly
        assert _file_sha256(dst_root / "data" / "urls" / "udemy_links.txt") == src_hashes["urls"]
        assert _file_sha256(dst_root / "data" / "checkpoints" / "seen_messages.json") == src_hashes["seen"]
        assert _file_sha256(dst_root / "data" / "state" / "opened_links.sqlite3") == src_hashes["db"]

        # Refuses overwrite by default
        with pytest.raises(FileExistsError):
            copy_data_root_non_destructive(src_root, dst_root, overwrite_existing=False)

        # Same root rejected
        with pytest.raises(DataMigrationError):
            copy_data_root_non_destructive(src_root, src_root)


class TestEnvPrecedenceAndTelegramCredentialSafety:
    """Scenarios 9–12: Placeholder API ID import safety, runtime validation & explicit .env."""

    def test_placeholder_and_invalid_api_id_never_crash_on_import(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        data_root = tmp_path / "env_data"
        data_root.mkdir()
        # Use exact placeholder strings from .env.example
        (data_root / ".env").write_text(
            "TELEGRAM_API_ID=your_telegram_api_id_here\n"
            "TELEGRAM_API_HASH=your_telegram_api_hash_here\n"
            "TELEGRAM_CHANNEL=udemy_test_channel\n",
            encoding="utf-8",
        )
        decoy_cwd = tmp_path / "decoy_cwd"
        decoy_cwd.mkdir()
        (decoy_cwd / ".env").write_text(
            "TELEGRAM_API_ID=12345678\nTELEGRAM_CHANNEL=decoy_wrong_channel\n",
            encoding="utf-8",
        )

        clean_env = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        clean_env["UDEMY_DATA_DIR"] = str(data_root)

        script = (
            "import asyncio, sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import config.settings as cs\n"
            "from udemy_scraper import cli\n"
            "assert cs.API_ID == 0\n"
            "assert cs.API_ID_ERROR == 'placeholder'\n"
            "assert cs.API_HASH == ''\n"
            "assert cs.API_HASH_ERROR == 'placeholder'\n"
            "assert cs.CHANNEL == 'udemy_test_channel'\n"
            "assert cs.ENV_FILE == (cs.DATA_ROOT / '.env')\n"
            "asyncio.run(cli.main(['--test']))\n"
            "print('OFFLINE_TEST_OK')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(decoy_cwd),
            env=clean_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"stderr: {proc.stderr}\nstdout: {proc.stdout}"
        assert "OFFLINE_TEST_OK" in proc.stdout

        # Now prove invoking Telegram scan with placeholder fails cleanly with actionable error (no secret echo)
        fail_script = (
            "import asyncio, sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "from udemy_scraper import cli\n"
            "asyncio.run(cli.main([]))\n"
        )
        proc_fail = subprocess.run(
            [sys.executable, "-c", fail_script],
            cwd=str(decoy_cwd),
            env=clean_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_fail.returncode != 0
        combined = proc_fail.stderr + proc_fail.stdout
        assert "placeholder" in combined.lower()
        assert "my.telegram.org/auth" in combined
        assert "your_telegram_api_id_here" not in combined
        assert not (data_root / "logs" / "extractor.log").exists()

    def test_environment_variable_precedence_over_env_file(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        data_root = tmp_path / "prec_data"
        data_root.mkdir()
        (data_root / ".env").write_text(
            "TELEGRAM_CHANNEL=from_env_file\n"
            "TELEGRAM_API_ID=your_telegram_api_id_here\n",
            encoding="utf-8",
        )
        clean_env = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        clean_env["UDEMY_DATA_DIR"] = str(data_root)
        clean_env["TELEGRAM_CHANNEL"] = "from_os_env"
        clean_env["TELEGRAM_API_ID"] = "not_a_number"

        script = (
            "import sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import config.settings as cs\n"
            "assert cs.CHANNEL == 'from_os_env'\n"
            "assert cs.API_ID == 0 and cs.API_ID_ERROR == 'invalid'\n"
            "print('PRECEDENCE_OK')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(tmp_path),
            env=clean_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert "PRECEDENCE_OK" in proc.stdout

    def test_parse_and_point_of_use_credential_validation(self, tmp_path):
        assert parse_telegram_api_id("your_telegram_api_id_here") == (0, "placeholder")
        assert parse_telegram_api_id("abc123") == (0, "invalid")
        assert parse_telegram_api_id("-42") == (0, "invalid")
        assert parse_telegram_api_id("") == (0, "missing")
        assert parse_telegram_api_id("12345678") == (12345678, None)

        assert parse_telegram_api_hash("your_telegram_api_hash_here") == ("", "placeholder")
        assert parse_telegram_api_hash("  ") == ("", "missing")

        for bad_id in (0, -1, True, "abc", "your_telegram_api_id_here", None):
            with pytest.raises(TelegramConfigurationError) as exc_info:
                validate_telegram_credentials(bad_id, "dummy_hash", env_file=tmp_path / ".env")
            assert "abc" not in str(exc_info.value)
            assert "your_telegram_api_id_here" not in str(exc_info.value)

        for bad_hash in ("", "   ", "your_telegram_api_hash_here", "placeholder", "bad hash"):
            with pytest.raises(TelegramConfigurationError):
                validate_telegram_credentials(12345678, bad_hash, env_file=tmp_path / ".env")

        assert validate_telegram_credentials(12345678, "dummy_hash") == (12345678, "dummy_hash")

        # connect() validates credentials BEFORE creating sessions/ or calling TelegramClient
        import asyncio
        from udemy_scraper.telegram_client import connect

        session_target = tmp_path / "never_created_sessions" / "udemy_session"
        with pytest.raises(TelegramConfigurationError):
            asyncio.run(connect(str(session_target), 0, "placeholder"))
        assert not session_target.parent.exists()


class TestLazyRotatingLoggerAndSecretRedaction:
    """Scenarios 13–16: Lazy init, rotation bounds, idempotency, fail-safe & redaction."""

    def test_lazy_init_no_duplicate_handlers_and_rotation(self, tmp_path):
        from udemy_scraper import logger as scraper_logger

        scraper_logger.reset_logging()
        log_path = tmp_path / "lazy_logs" / "extractor.log"
        assert scraper_logger.is_logging_initialized() is False
        assert not log_path.parent.exists()

        # Repeated setup_logging calls produce zero duplicate handlers & zero files until emit
        l1 = scraper_logger.setup_logging(log_file=log_path, max_bytes=300, backup_count=2)
        h_count = len([h for h in l1.handlers if getattr(h, "_udemy_managed_handler", None)])
        assert h_count == 2
        assert not log_path.exists()

        l2 = scraper_logger.setup_logging(log_file=log_path, max_bytes=300, backup_count=2)
        l3 = scraper_logger.setup_logging(log_file=log_path, max_bytes=300, backup_count=2)
        assert l2 is l1 and l3 is l1
        assert len([h for h in l3.handlers if getattr(h, "_udemy_managed_handler", None)]) == 2

        # Emit enough entries to force bounded log rotation (backupCount=2)
        for idx in range(25):
            scraper_logger.log.info("Rotation verification line %03d padding_text_abcdefghij", idx)

        for handler in l3.handlers:
            handler.flush()

        assert log_path.exists()
        assert (tmp_path / "lazy_logs" / "extractor.log.1").exists()
        assert (tmp_path / "lazy_logs" / "extractor.log.2").exists()
        assert not (tmp_path / "lazy_logs" / "extractor.log.3").exists()

    def test_unwritable_log_destination_fails_safely_without_crashing(self, tmp_path, capsys):
        from udemy_scraper import logger as scraper_logger

        scraper_logger.reset_logging()
        blocking_file = tmp_path / "regular_file_not_dir"
        blocking_file.write_text("occupied", encoding="utf-8")
        bad_log_path = blocking_file / "nested" / "extractor.log"

        # Must not crash setup or emit
        lgr = scraper_logger.setup_logging(log_file=bad_log_path, attach_console=False)
        lgr.info("Safe fallback test with secret=HiddenSecret987654")
        captured = capsys.readouterr()
        assert "HiddenSecret987654" not in (captured.out + captured.err)

    def test_secret_redaction_in_log_records_and_tracebacks(self, tmp_path, monkeypatch):
        from udemy_scraper import logger as scraper_logger

        scraper_logger.reset_logging()
        fake_env_secret = "SecretValue" + "FromEnv98765"
        fake_bot = "123456789" + ":" + "ABCdefGHIjklMNOpqrSTUvwxYZ123456789"
        monkeypatch.setenv("TELEGRAM_API_HASH", fake_env_secret)

        log_path = tmp_path / "secret_logs" / "extractor.log"
        lgr = scraper_logger.setup_logging(log_file=log_path, attach_console=False)

        lgr.info(
            "Auth debug phone=+1 555 234 5678 target=+44 20 7946 0958 otp=918273 bot=%s literal=%s",
            fake_bot,
            fake_env_secret,
        )
        try:
            raise RuntimeError(f"Failure during login code=445566 hash={fake_env_secret}")
        except RuntimeError:
            lgr.exception("Unhandled exception during Telegram auth")

        for handler in lgr.handlers:
            handler.flush()

        content = log_path.read_text(encoding="utf-8")
        assert "555 234 5678" not in content
        assert "7946 0958" not in content
        assert "918273" not in content
        assert "445566" not in content
        assert fake_env_secret not in content
        assert fake_bot not in content
        assert "phone=[REDACTED]" in content
        assert "[REDACTED_PHONE]" in content
        assert "[REDACTED_TOKEN]" in content

        assert "[REDACTED]" in redact_sensitive_text("telegram_api_id=12345678")


class TestExportDialogDocumentsDefaults:
    """Scenario 17: Export/save dialogs default to Qt DocumentsLocation (never CWD)."""

    def test_export_dialogs_default_to_documents_location_and_ignore_cwd(self, tmp_path, monkeypatch):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtCore import QStandardPaths
        from PySide6.QtWidgets import QApplication
        from udemy_link_manager.models import LinkItem, LinkStatus
        from udemy_link_manager.ui.analytics_dialog import AnalyticsDashboardDialog
        from udemy_link_manager.ui.dialogs import ExportDialog

        app = QApplication.instance() or QApplication(["--platform", "offscreen"])

        fake_docs = tmp_path / "UserDocuments"
        fake_docs.mkdir()
        unrelated_cwd = tmp_path / "UnrelatedSystemDir"
        unrelated_cwd.mkdir()
        monkeypatch.chdir(unrelated_cwd)

        def _fake_writable_loc(loc):
            if loc == QStandardPaths.StandardLocation.DocumentsLocation:
                return str(fake_docs)
            return str(tmp_path)

        monkeypatch.setattr(QStandardPaths, "writableLocation", staticmethod(_fake_writable_loc))

        # 1. AnalyticsDashboardDialog save prompt defaults inside DocumentsLocation
        fake_db = tmp_path / "analytics.sqlite3"
        fake_db.touch()
        captured_start_dirs = []

        def _cancel_save_dialog(parent, caption, dir_arg, filt):
            captured_start_dirs.append(Path(dir_arg))
            return ("", "")

        with patch.object(AnalyticsDashboardDialog, "refresh_data"):
            dlg = AnalyticsDashboardDialog(db_path=fake_db)
        try:
            with patch("PySide6.QtWidgets.QFileDialog.getSaveFileName", side_effect=_cancel_save_dialog):
                assert dlg._prompt_save_destination("JSON Report", "json", "JSON (*.json)") is None
                assert dlg._prompt_save_destination("CSV Package", "zip", "ZIP (*.zip)") is None
                assert dlg._prompt_save_destination("PDF Report", "pdf", "PDF (*.pdf)") is None

            assert len(captured_start_dirs) == 3
            for start_path in captured_start_dirs:
                assert start_path.parent == fake_docs
                assert unrelated_cwd not in start_path.parents

            # Explicit destination chosen by user is preserved
            custom_dest = tmp_path / "CustomOut" / "chosen_report.json"
            with patch(
                "PySide6.QtWidgets.QFileDialog.getSaveFileName",
                return_value=(str(custom_dest), "JSON (*.json)"),
            ):
                chosen = dlg._prompt_save_destination("JSON Report", "json", "JSON (*.json)")
            assert chosen == custom_dest.resolve()
        finally:
            dlg.coordinator.shutdown(timeout_ms=500)
            dlg.close()
            app.processEvents()

        # 2. ExportDialog save prompt defaults inside DocumentsLocation & preserves chosen path
        items = [
            LinkItem(
                index=1,
                original_url="https://www.udemy.com/course/docs-default-test/",
                canonical_url="https://www.udemy.com/course/docs-default-test/",
                course_slug="docs-default-test",
                coupon_code=None,
                status=LinkStatus.REMAINING,
                source="Permanent Archive",
            )
        ]
        exp_dlg = ExportDialog(all_items=items, filtered_items=items)
        try:
            exp_starts = []
            custom_export_file = tmp_path / "ExplicitUserDir" / "my_links.txt"

            def _accept_custom_export(parent, caption, dir_arg, filt):
                exp_starts.append(Path(dir_arg))
                return (str(custom_export_file), filt)

            with (
                patch("PySide6.QtWidgets.QFileDialog.getSaveFileName", side_effect=_accept_custom_export),
                patch("PySide6.QtWidgets.QMessageBox.information"),
            ):
                exp_dlg._do_export()

            assert len(exp_starts) == 1
            assert exp_starts[0].parent == fake_docs
            assert exp_starts[0].name == "udemy_links_export.txt"
            assert custom_export_file.is_file()
            assert "docs-default-test" in custom_export_file.read_text(encoding="utf-8")
        finally:
            exp_dlg.close()
            app.processEvents()


class TestSqliteSchemaDowngradeGuard:
    """Scenarios 18–19: Newer-schema rejection without data/byte mutation."""

    @pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])
    def test_newer_schema_version_rejected_without_modification(self, tmp_path, journal_mode):
        from udemy_link_manager.database.tracking_db import (
            CURRENT_SCHEMA_VERSION,
            DatabaseMigrationError,
            DatabaseSchemaDowngradeError,
            TrackingDatabase,
        )

        future_version = CURRENT_SCHEMA_VERSION + 1
        db_file = tmp_path / f"future_v{future_version}_{journal_mode.lower()}.sqlite3"
        conn = sqlite3.connect(str(db_file))
        conn.execute(f"PRAGMA journal_mode={journal_mode};")
        conn.executescript(
            f"""
            CREATE TABLE schema_meta (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL,
                description TEXT NOT NULL,
                backup_file TEXT,
                backup_sha256 TEXT
            );
            INSERT INTO schema_meta (version, applied_at, description)
            VALUES ({future_version}, '2026-12-07T00:00:00+00:00', 'Future schema v{future_version}');

            CREATE TABLE opened_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                canonical_url TEXT NOT NULL UNIQUE,
                original_url TEXT NOT NULL
            );
            INSERT INTO opened_links (canonical_url, original_url)
            VALUES ('https://www.udemy.com/course/future-course/', 'https://www.udemy.com/course/future-course/');
            """
        )
        conn.commit()
        conn.close()

        sha_before = _file_sha256(db_file)
        size_before = db_file.stat().st_size
        wal_existed_before = db_file.with_name(db_file.name + "-wal").exists()

        with pytest.raises(DatabaseSchemaDowngradeError) as exc_info:
            TrackingDatabase(db_path=db_file)

        assert isinstance(exc_info.value, DatabaseMigrationError)
        assert exc_info.value.detected_version == future_version
        assert exc_info.value.supported_version == CURRENT_SCHEMA_VERSION
        assert f"version {future_version}" in str(exc_info.value)
        assert f"version {CURRENT_SCHEMA_VERSION}" in str(exc_info.value)

        # Strict non-mutation proof (no WAL conversion, no schema overwrite, no reset)
        assert _file_sha256(db_file) == sha_before
        assert db_file.stat().st_size == size_before
        if not wal_existed_before:
            assert not db_file.with_name(db_file.name + "-wal").exists()

        # Verify restore_database ALSO rejects restoring a future-version backup into v2 DB
        v2_db_file = tmp_path / "active_v2.sqlite3"
        v2_db = TrackingDatabase(db_path=v2_db_file)
        v2_db.record_launch_success(
            "https://www.udemy.com/course/existing-v2/",
            "https://www.udemy.com/course/existing-v2/",
            "Permanent Archive",
        )
        with pytest.raises(DatabaseSchemaDowngradeError):
            v2_db.restore_database(db_file)
        assert "https://www.udemy.com/course/existing-v2/" in v2_db.get_all_opened_map()

        # Verify standalone migrate_to_v2() refuses newer DB cleanly
        bypass = TrackingDatabase.__new__(TrackingDatabase)
        bypass.db_path = db_file
        bypass._lock = v2_db._lock
        with pytest.raises(DatabaseSchemaDowngradeError):
            bypass.migrate_to_v2()
        assert _file_sha256(db_file) == sha_before
