"""
tests/test_link_manager/conftest.py
===================================
Pytest session configuration and shared fixtures for Link Manager tests.
Provides a single session-wide offscreen QApplication instance.
"""

from __future__ import annotations

import gc
import os
import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qapp():
    """Ensure a single session-wide offscreen QApplication exists for all tests.

    QApplication inherits from QGuiApplication and QCoreApplication, providing
    full compatibility for non-GUI core/thread/signal/model tests and GUI
    widget/dialog tests without creating multiple Qt application singletons.
    """
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication.instance()
    if app is None:
        app = QApplication(["--platform", "offscreen"])
    return app


@pytest.fixture(autouse=True)
def reset_reaper_state():
    """
    Reset AbandonedWorkerReaper test state and dispose top-level Qt widgets
    after each test so cumulative stylesheet re-polishing cannot degrade tests.
    """
    try:
        from udemy_link_manager.ui.analytics_models import AbandonedWorkerReaper
        AbandonedWorkerReaper.clear_for_testing()
    except Exception:
        pass
    yield
    try:
        from udemy_link_manager.ui.analytics_models import AbandonedWorkerReaper

        app = QApplication.instance()
        if app is not None:
            for widget in list(app.topLevelWidgets()):
                try:
                    if hasattr(widget, "coordinator") and widget.coordinator is not None:
                        widget.coordinator.shutdown(timeout_ms=500)
                except Exception:
                    pass
                try:
                    if hasattr(widget, "_analytics_dialog") and widget._analytics_dialog is not None:
                        widget._analytics_dialog.close()
                except Exception:
                    pass
                try:
                    if hasattr(widget, "batch_manager") and widget.batch_manager.is_busy():
                        widget.batch_manager.stop_batch()
                        w = widget.batch_manager.active_worker
                        if w is not None:
                            w.wait(500)
                except Exception:
                    pass
                try:
                    widget.hide()
                    widget.deleteLater()
                except Exception:
                    pass

            if AbandonedWorkerReaper.has_active_workers():
                AbandonedWorkerReaper.drain_workers(timeout_ms=500)

            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
            app.setStyleSheet("")

        AbandonedWorkerReaper.clear_for_testing()
        gc.collect()
    except Exception:
        pass
