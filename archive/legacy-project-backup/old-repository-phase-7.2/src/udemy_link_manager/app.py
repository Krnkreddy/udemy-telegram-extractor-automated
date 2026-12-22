"""
udemy_link_manager/app.py — Application runner
==============================================

Initializes the Qt application event loop, applies theme stylesheets,
enforces single-instance protection, executes startup session recovery,
and displays the Udemy Link Manager main window with clean shutdown.
"""

from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from udemy_common.logging_utils import configure_rotating_logger, reset_managed_logger
from udemy_link_manager.config import (
    APP_NAME,
    LINK_MANAGER_LOG_FILE,
    ORGANIZATION_NAME,
    TRACKING_DB_FILE,
)
from udemy_link_manager.database.tracking_db import InstanceLock, TrackingDatabase
from udemy_link_manager.services.browser_service import BrowserLauncherInterface
from udemy_link_manager.ui.analytics_models import AbandonedWorkerReaper
from udemy_link_manager.ui.main_window import MainWindow
from udemy_link_manager.ui.styles import DARK_THEME_QSS


def run_app(
    argv: Optional[list[str]] = None,
    db: Optional[TrackingDatabase] = None,
    launcher: Optional[BrowserLauncherInterface] = None,
    lock: Optional[InstanceLock] = None,
    show_warning_dialog: bool = True,
    drain_timeout_ms: int = 2500,
    max_shutdown_wait_ms: Optional[int] = None,
) -> int:
    """
    Launch the Udemy Link Manager desktop application with single-instance protection,
    clean background worker shutdown, and startup session recovery.

    Returns:
        Process exit code from QApplication.exec() or 0 if duplicate instance.
    """
    app = QApplication.instance()
    if not app:
        app = QApplication(argv or sys.argv)

    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORGANIZATION_NAME)
    app.setStyleSheet(DARK_THEME_QSS)

    # Configure lazy rotating log file under resolved writable root (no dir creation until log emit).
    log_target = (
        LINK_MANAGER_LOG_FILE
        if db is None or db.db_path == TRACKING_DB_FILE
        else (db.db_path.parent / "link_manager.log")
    )
    configure_rotating_logger(
        "udemy_link_manager",
        log_target,
        attach_console=False,
        attach_file=True,
        propagate=True,
    )

    # Ensure reaper is hooked to QApplication.aboutToQuit
    AbandonedWorkerReaper.ensure_hooked()

    # M6.1-A: Single-instance lock acquisition
    if lock is None:
        if db is not None and db.db_path != TRACKING_DB_FILE:
            lock_file = db.db_path.parent / (db.db_path.stem + ".lock")
            lock = InstanceLock(lock_file=lock_file)
        else:
            lock = InstanceLock()

    if not lock.acquire():
        is_locked, owning_pid = lock.is_locked()
        pid_info = f" (PID {owning_pid})" if owning_pid else ""
        warning_msg = (
            f"{APP_NAME} is already running{pid_info}.\n"
            "Only one instance may run at a time to prevent database corruption."
        )
        if show_warning_dialog and not getattr(app, "_is_headless", False):
            try:
                QMessageBox.warning(None, f"{APP_NAME} — Already Running", warning_msg)
            except Exception:
                print(f"[WARNING] {warning_msg}", file=sys.stderr)
        else:
            print(f"[WARNING] {warning_msg}", file=sys.stderr)
        return 0

    exec_code = 0
    try:
        if db is None:
            db = TrackingDatabase()

        # M6.1-B: Recover abandoned sessions after lock is owned and DB is ready
        recovered_count = db.recover_abandoned_sessions()

        window = MainWindow(db=db, launcher=launcher, recovered_sessions=recovered_count)
        window.show()

        exec_code = app.exec()
    except Exception as exc:
        # Ensure any worker somehow started before startup exception finishes before releasing lock
        if AbandonedWorkerReaper.has_active_workers():
            all_clean = AbandonedWorkerReaper.drain_workers(timeout_ms=drain_timeout_ms)
            if not all_clean:
                AbandonedWorkerReaper.wait_for_all_workers(
                    poll_interval_ms=50,
                    timeout_ms=max_shutdown_wait_ms,
                )
        reset_managed_logger("udemy_link_manager")
        lock.release()
        raise exc

    # Explicit application shutdown contract (§Task B, hardened Phase 6.1.4):
    # Phase 1: Fast cooperative drain across all active/abandoned workers
    all_clean = AbandonedWorkerReaper.drain_workers(timeout_ms=drain_timeout_ms)

    # Phase 2: Unbounded process-preservation wait (§Phase 6.1.2 & §Phase 6.1.4).
    # INVARIANT: The process owning the instance lock MUST NOT exit while any
    # protected-resource worker remains active. Exiting returns to sys.exit(),
    # causing the OS kernel to close the .oslock handle and drop mutual exclusion.
    # If a finite max_shutdown_wait_ms is configured, wait_for_all_workers() emits
    # periodic warnings on stderr when that threshold is exceeded and continues
    # waiting until all tracked workers complete cleanly.
    # Note: An unresponsive worker can keep the process alive indefinitely.
    while not all_clean or AbandonedWorkerReaper.has_active_workers():
        print(
            f"[WARNING] {APP_NAME} shutdown incomplete: {AbandonedWorkerReaper.get_active_count()} "
            "worker(s) still active. Preserving application process to retain kernel lock "
            "and protect database integrity until workers finish...",
            file=sys.stderr,
            flush=True,
        )
        all_clean = AbandonedWorkerReaper.wait_for_all_workers(
            poll_interval_ms=50,
            timeout_ms=max_shutdown_wait_ms,
        )

    # All tracked workers finished cleanly; safe to release instance lock
    reset_managed_logger("udemy_link_manager")
    lock.release()
    return exec_code
