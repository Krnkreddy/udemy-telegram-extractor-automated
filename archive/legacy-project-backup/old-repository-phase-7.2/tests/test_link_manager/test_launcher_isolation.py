"""
tests/test_link_manager/test_launcher_isolation.py
==================================================

Focused regression tests verifying that the offline launcher test mode (--test):
1. Injects an isolated temporary database path into MainWindow.
2. Never opens, locks, or writes to the production TRACKING_DB_FILE.
3. Preserves MainWindow component wiring (LinkLoader, BatchManager).
4. Safely cleans up temporary directory and database sidecars on exit.
5. Preserves normal (non-test) launcher execution flow.
6. Guarantees 100% hash invariance on data/state/opened_links.sqlite3.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication

from udemy_link_manager.config import TRACKING_DB_FILE
from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.ui.main_window import MainWindow
import open_link_manager

ACCEPTED_PRODUCTION_DB_HASH = "24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C"


@pytest.fixture(autouse=True)
def ensure_qapp(qapp):
    """Ensure offscreen QApplication exists for all Qt tests."""
    yield qapp


def test_mainwindow_uses_injected_database(tmp_path: Path):
    """Verify that MainWindow strictly uses the injected database instance."""
    isolated_db_path = tmp_path / "isolated.sqlite3"
    isolated_db = TrackingDatabase(db_path=isolated_db_path)

    win = MainWindow(db=isolated_db)
    try:
        assert win.db is isolated_db
        assert win.db.db_path == isolated_db_path
        assert win.db.db_path != TRACKING_DB_FILE
        assert win.loader.db is isolated_db
        assert win.batch_manager.db is isolated_db
    finally:
        win.close()


def test_closing_test_window_does_not_touch_production_database(tmp_path: Path):
    """Verify that window closeEvent writes settings only to the injected temporary DB."""
    # Record production DB hash before test
    assert TRACKING_DB_FILE.exists(), "Production DB must exist"
    with open(TRACKING_DB_FILE, "rb") as f:
        prod_hash_before = hashlib.sha256(f.read()).hexdigest().upper()
    assert prod_hash_before == ACCEPTED_PRODUCTION_DB_HASH

    isolated_db_path = tmp_path / "test_write.sqlite3"
    isolated_db = TrackingDatabase(db_path=isolated_db_path)

    win = MainWindow(db=isolated_db)
    win.show()
    QApplication.processEvents()

    # Close window (triggers _save_current_state)
    win.close()
    QApplication.processEvents()

    # Settings should be saved in the isolated DB
    saved_source = isolated_db.get_setting("last_source_type", None)
    assert saved_source is not None

    # Production DB hash must remain strictly unchanged
    with open(TRACKING_DB_FILE, "rb") as f:
        prod_hash_after = hashlib.sha256(f.read()).hexdigest().upper()
    assert prod_hash_after == ACCEPTED_PRODUCTION_DB_HASH


def test_offline_launcher_uses_isolated_db_path(tmp_path: Path):
    """Verify that open_link_manager.main() with --test instantiates an isolated DB path."""
    created_paths: list[Path] = []
    original_init = TrackingDatabase.__init__

    def tracking_db_init_spy(self, db_path=None):
        if db_path is not None:
            created_paths.append(Path(db_path))
        original_init(self, db_path=db_path)

    with patch.object(TrackingDatabase, "__init__", side_effect=tracking_db_init_spy, autospec=True):
        with patch.object(sys, "argv", ["open_link_manager.py", "--test"]):
            with pytest.raises(SystemExit) as exc_info:
                open_link_manager.main()

            assert exc_info.value.code == 0

    assert len(created_paths) >= 1
    for p in created_paths:
        assert p != TRACKING_DB_FILE
        assert "isolated_test_opened_links.sqlite3" in str(p) or "test_" in str(p)


def test_offline_launcher_cleans_up_temporary_resources():
    """Verify that temporary directories created by --test are deleted on exit."""
    import tempfile
    recorded_temp_dirs: list[str] = []
    original_mkdtemp = tempfile.mkdtemp

    def mkdtemp_spy(*args, **kwargs):
        td = original_mkdtemp(*args, **kwargs)
        recorded_temp_dirs.append(td)
        return td

    with patch("tempfile.mkdtemp", side_effect=mkdtemp_spy):
        with patch.object(sys, "argv", ["open_link_manager.py", "--test"]):
            with pytest.raises(SystemExit) as exc_info:
                open_link_manager.main()

            assert exc_info.value.code == 0

    assert len(recorded_temp_dirs) == 1
    temp_dir = recorded_temp_dirs[0]
    # Temporary directory must be deleted by finally block
    assert not os.path.exists(temp_dir), f"Temporary directory was not cleaned up: {temp_dir}"


def test_normal_launcher_behavior_remains_unchanged():
    """Verify that without --test, main() delegates directly to run_app(sys.argv)."""
    with patch("open_link_manager.run_app", return_value=42) as mock_run_app:
        with patch.object(sys, "argv", ["open_link_manager.py"]):
            with pytest.raises(SystemExit) as exc_info:
                open_link_manager.main()

            assert exc_info.value.code == 42
            mock_run_app.assert_called_once_with(["open_link_manager.py"])


def test_production_database_hash_invariance_under_launcher_subprocess():
    """End-to-end verification running open_link_manager.py --test in a subprocess."""
    with open(TRACKING_DB_FILE, "rb") as f:
        hash_before = hashlib.sha256(f.read()).hexdigest().upper()
    assert hash_before == ACCEPTED_PRODUCTION_DB_HASH

    result = subprocess.run(
        [sys.executable, "open_link_manager.py", "--test"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "[OK]" in result.stdout
    assert "initialized successfully in offline test mode." in result.stdout

    with open(TRACKING_DB_FILE, "rb") as f:
        hash_after = hashlib.sha256(f.read()).hexdigest().upper()
    assert hash_after == ACCEPTED_PRODUCTION_DB_HASH


def test_tracking_database_stateless_connection_lifecycle(tmp_path: Path):
    """Verify that TrackingDatabase owns no persistent connections and has no no-op close()."""
    db_file = tmp_path / "lifecycle_test.sqlite3"
    db = TrackingDatabase(db_path=db_file)

    # 1. Verify no misleading no-op close method exists
    assert not hasattr(db, "close"), "Misleading no-op close() method must not exist"

    # 2. Verify no persistent connection attributes exist on the instance
    assert not hasattr(db, "conn")
    assert not hasattr(db, "_conn")
    assert not hasattr(db, "connection")

    # 3. Verify transactions open and cleanly close ephemeral connections
    v = db.get_schema_version()
    assert v == 2
    db.set_setting("k", "v")
    assert db.get_setting("k") == "v"


def test_initialization_failure_with_cleanup_failure(capsys):
    """Verify that cleanup failure during an init failure reports both errors unambiguously."""
    with patch("udemy_link_manager.ui.main_window.MainWindow.__init__", side_effect=RuntimeError("Simulated UI Init Failure")):
        with patch("open_link_manager._cleanup_test_dir", side_effect=RuntimeError("Simulated Cleanup Lock Error")):
            with patch.object(sys, "argv", ["open_link_manager.py", "--test"]):
                with pytest.raises(RuntimeError) as exc_info:
                    open_link_manager.main()

                # Verify both the cleanup error and original error are identifiable
                err_msg = str(exc_info.value)
                assert "Simulated Cleanup Lock Error" in err_msg
                assert "Simulated UI Init Failure" in err_msg
                # Verify original runtime exception is chained as __cause__
                assert isinstance(exc_info.value.__cause__, RuntimeError)
                assert str(exc_info.value.__cause__) == "Simulated UI Init Failure"

    captured = capsys.readouterr()
    assert "[FAIL] Offline test mode cleanup failed after runtime error" in captured.err
    assert "Simulated Cleanup Lock Error" in captured.err
    assert "[OK]" not in captured.out


def test_cleanup_after_initialization_failure():
    """Verify that temporary resources are cleanly unlinked even if MainWindow raises an error."""
    import tempfile
    recorded_temp_dirs: list[str] = []
    original_mkdtemp = tempfile.mkdtemp

    def mkdtemp_spy(*args, **kwargs):
        td = original_mkdtemp(*args, **kwargs)
        recorded_temp_dirs.append(td)
        return td

    with patch("tempfile.mkdtemp", side_effect=mkdtemp_spy):
        with patch("udemy_link_manager.ui.main_window.MainWindow.__init__", side_effect=RuntimeError("Simulated UI Init Failure")):
            with patch.object(sys, "argv", ["open_link_manager.py", "--test"]):
                with pytest.raises(RuntimeError, match="Simulated UI Init Failure"):
                    open_link_manager.main()

    assert len(recorded_temp_dirs) == 1
    temp_dir = recorded_temp_dirs[0]
    # Temporary directory and sidecars must be cleaned up despite the failure
    assert not os.path.exists(temp_dir), f"Temporary directory was not cleaned up after init failure: {temp_dir}"


def test_no_remaining_temporary_database_wal_or_shm_files():
    """Verify that no .sqlite3, -wal, or -shm files remain in tempdir after --test exit."""
    import tempfile
    recorded_temp_dirs: list[str] = []
    original_mkdtemp = tempfile.mkdtemp

    def mkdtemp_spy(*args, **kwargs):
        td = original_mkdtemp(*args, **kwargs)
        recorded_temp_dirs.append(td)
        return td

    with patch("tempfile.mkdtemp", side_effect=mkdtemp_spy):
        with patch.object(sys, "argv", ["open_link_manager.py", "--test"]):
            with pytest.raises(SystemExit) as exc_info:
                open_link_manager.main()
            assert exc_info.value.code == 0

    assert len(recorded_temp_dirs) == 1
    temp_dir = Path(recorded_temp_dirs[0])
    assert not temp_dir.exists(), "Temporary directory still exists after clean test shutdown"


def test_cleanup_failure_reports_error_and_exits_nonzero(capsys):
    """Verify that a cleanup failure is never silently reported as successful."""
    with patch("open_link_manager._cleanup_test_dir", side_effect=RuntimeError("Simulated WinError 32")):
        with patch.object(sys, "argv", ["open_link_manager.py", "--test"]):
            with pytest.raises(SystemExit) as exc_info:
                open_link_manager.main()

            assert exc_info.value.code == 1

    captured = capsys.readouterr()
    assert "[FAIL] Offline test mode cleanup failed" in captured.err
    assert "Simulated WinError 32" in captured.err
    assert "[OK]" not in captured.out

