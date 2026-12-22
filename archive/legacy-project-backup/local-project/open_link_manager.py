"""
open_link_manager.py — Udemy Link Manager Desktop Application Launcher
======================================================================

USAGE:
    py -3.12 open_link_manager.py

PURPOSE:
    Launches the modern desktop UI to manage, search, organize, track,
    and open Udemy course links in controlled batches with persistent
    tracking across sessions.

    Runs completely independently from Telegram scraping:
    - Never connects to Telegram.
    - Never modifies Telegram session files or checkpoints.
    - Preserves all existing URL archive files.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Ensure src/ is at the head of sys.path in source checkouts before dispatching.
_project_root = Path(__file__).resolve().parent
_src_dir = _project_root / "src"

if not getattr(sys, "frozen", False):
    if _src_dir.is_dir() and str(_src_dir) not in sys.path:
        sys.path.insert(0, str(_src_dir))
    if str(_project_root) not in sys.path:
        sys.path.insert(0, str(_project_root))

from udemy_common.entry_dispatch import dispatch_scraper_cli, should_dispatch_scraper


def run_app(*args, **kwargs):
    """Lazily import and invoke the Qt desktop GUI runner without pre-loading PySide6."""
    from udemy_link_manager.app import run_app as _run_app

    return _run_app(*args, **kwargs)


def _cleanup_test_dir(path: Path | str) -> None:
    """Safely delete temporary test directory and verify its removal."""
    target = Path(path)
    if not target.exists():
        return
    import shutil
    try:
        shutil.rmtree(target)
    except Exception:
        import time
        time.sleep(0.15)
        try:
            shutil.rmtree(target)
        except Exception as exc:
            raise RuntimeError(
                f"Failed to cleanly delete temporary test directory '{target}': {exc}"
            ) from exc

    if target.exists():
        raise RuntimeError(
            f"Temporary test directory '{target}' still exists after deletion attempt."
        )


def main():
    if should_dispatch_scraper(sys.argv):
        sys.exit(dispatch_scraper_cli(sys.argv, app_root=_project_root))

    if "--test" in sys.argv:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        import gc
        import tempfile
        from PySide6.QtWidgets import QApplication
        from udemy_link_manager.database.tracking_db import TrackingDatabase
        from udemy_link_manager.ui.main_window import MainWindow

        temp_dir = tempfile.mkdtemp(prefix="link_mgr_offline_test_")
        temp_db_path = Path(temp_dir) / "isolated_test_opened_links.sqlite3"
        isolated_db = None
        win = None
        title = "Udemy Link Manager"

        try:
            isolated_db = TrackingDatabase(db_path=temp_db_path)
            app = QApplication.instance() or QApplication([])
            win = MainWindow(db=isolated_db)
            win.show()
            app.processEvents()
            title = win.windowTitle() or title
            win.close()
            app.processEvents()
        except Exception as run_exc:
            del win
            del isolated_db
            gc.collect()
            clean_err = None
            try:
                _cleanup_test_dir(temp_dir)
            except Exception as exc:
                clean_err = exc

            if clean_err is not None:
                print(
                    f"[FAIL] Offline test mode cleanup failed after runtime error: {clean_err}",
                    file=sys.stderr,
                )
                raise RuntimeError(
                    f"Offline test cleanup failed ({clean_err}) following runtime error: {run_exc}"
                ) from run_exc
            raise run_exc
        else:
            del win
            del isolated_db
            gc.collect()
            cleanup_error = None
            try:
                _cleanup_test_dir(temp_dir)
            except Exception as clean_exc:
                cleanup_error = clean_exc

            if cleanup_error is not None:
                print(
                    f"[FAIL] Offline test mode cleanup failed: {cleanup_error}",
                    file=sys.stderr,
                )
                sys.exit(1)

        print(f"[OK] {title} initialized successfully in offline test mode.")
        sys.exit(0)

    sys.exit(run_app(sys.argv))


if __name__ == "__main__":
    main()
