"""
Milestone 4.3 Integration Tests — MainWindow Analytics Dashboard Integration.

Verifies:
- TC-M43-01: MainWindow action and button existence and label correctness.
- TC-M43-02: Keyboard shortcut configuration (Ctrl+Shift+A) and conflict absence.
- TC-M43-03: Correct database path propagation to AnalyticsDashboardDialog.
- TC-M43-04: First launch displays dialog with correct parent and ownership.
- TC-M43-05: Repeated activation does not create duplicate active dialogs (brings to front).
- TC-M43-06: Close and reopen lifecycle creates fresh dialog after closing.
- TC-M43-07: MainWindow shutdown cleanly handles open dashboard and coordinator shutdown.
- TC-M43-08: Construction failure is handled gracefully with user notifications.
- TC-M43-09: Existing dashboard preservation (tabs, KPI cards, charts, models).
- TC-M43-10: Production database isolation (zero writes to production database).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.services.analytics_service import AnalyticsContext, AnalyticsService
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.ui.analytics_dialog import AnalyticsDashboardDialog
from udemy_link_manager.ui.analytics_models import AbandonedWorkerReaper, AnalyticsCoordinator
from udemy_link_manager.ui.main_window import MainWindow

PROD_DB_PATH = Path("data/state/opened_links.sqlite3")
PROD_DB_HASH = "24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C"


@pytest.fixture
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture
def test_db(tmp_path: Path) -> TrackingDatabase:
    """Create an isolated temporary database for testing."""
    db_path = tmp_path / "test_m43_integration.sqlite3"
    db = TrackingDatabase(db_path=db_path)
    return db


@pytest.fixture
def main_win(qapp, test_db: TrackingDatabase) -> MainWindow:
    """Create a MainWindow instance backed by an isolated database and mock launcher."""
    win = MainWindow(db=test_db, launcher=MockBrowserLauncher())
    yield win
    try:
        win.close()
    except Exception:
        pass


class TestMainWindowAnalyticsIntegration:
    """Milestone 4.3 verification test suite."""

    def test_tc_m43_01_action_and_button_existence(self, main_win: MainWindow):
        """TC-M43-01: Analytics Dashboard action and status bar button exist with correct labels."""
        # 1. Verify QAction on MainWindow
        assert hasattr(main_win, "action_analytics"), "MainWindow missing action_analytics attribute"
        assert main_win.action_analytics is not None
        assert main_win.action_analytics.text() == "Analytics Dashboard"
        assert main_win.action_analytics in main_win.actions()

        # 2. Verify QPushButton on status bar
        assert hasattr(main_win, "btn_analytics"), "MainWindow missing btn_analytics attribute"
        assert main_win.btn_analytics is not None
        assert main_win.btn_analytics.text() == "Analytics Dashboard"
        assert main_win.btn_analytics.parent() == main_win.status_bar

    def test_tc_m43_02_keyboard_shortcut(self, main_win: MainWindow):
        """TC-M43-02: Ctrl+Shift+A shortcut is configured without conflicts."""
        # Check action shortcut
        shortcut = main_win.action_analytics.shortcut()
        assert not shortcut.isEmpty(), "action_analytics shortcut is empty"
        assert shortcut.toString() == "Ctrl+Shift+A"

        # Verify no duplicate actions share the same shortcut
        shortcuts = [act.shortcut().toString() for act in main_win.actions() if not act.shortcut().isEmpty()]
        assert shortcuts.count("Ctrl+Shift+A") == 1, "Duplicate Ctrl+Shift+A shortcut found on MainWindow"

    def test_tc_m43_03_correct_database_path(self, main_win: MainWindow, test_db: TrackingDatabase):
        """TC-M43-03: Dashboard receives the exact database path configured on MainWindow."""
        dlg = main_win._open_analytics_dashboard()
        try:
            assert dlg is not None
            assert isinstance(dlg, AnalyticsDashboardDialog)
            # Must match the MainWindow's database path, NOT production
            assert dlg._db_path == test_db.db_path.resolve()
            assert dlg._db_path != PROD_DB_PATH.resolve()
        finally:
            if dlg is not None:
                dlg.close()

    def test_tc_m43_04_first_launch(self, main_win: MainWindow):
        """TC-M43-04: Activating action creates and displays dashboard with correct parent ownership."""
        assert main_win._analytics_dialog is None

        # Trigger action
        main_win.action_analytics.trigger()

        dlg = main_win._analytics_dialog
        try:
            assert dlg is not None
            assert isinstance(dlg, AnalyticsDashboardDialog)
            assert dlg.isVisible() is True
            assert dlg.parent() == main_win
        finally:
            if dlg is not None:
                dlg.close()

    def test_tc_m43_05_repeated_activation(self, main_win: MainWindow):
        """TC-M43-05: Repeated activation does not create duplicate dialogs; brings existing to front."""
        # First activation via button
        main_win.btn_analytics.click()
        dlg1 = main_win._analytics_dialog
        assert dlg1 is not None
        assert dlg1.isVisible() is True

        # Second activation via action trigger
        main_win.action_analytics.trigger()
        dlg2 = main_win._analytics_dialog

        try:
            # Must return the identical instance without creating a second dialog
            assert dlg2 is dlg1
            assert dlg1.isVisible() is True
        finally:
            dlg1.close()

    def test_tc_m43_06_close_and_reopen(self, main_win: MainWindow):
        """TC-M43-06: Closing dashboard cleans up reference, allowing clean reopening."""
        # Launch first dialog
        dlg1 = main_win._open_analytics_dashboard()
        assert dlg1 is not None
        assert main_win._analytics_dialog is dlg1
        assert dlg1.isVisible() is True

        # Close first dialog
        dlg1.close()

        # Dialog reference should be reset
        assert main_win._analytics_dialog is None or not main_win._analytics_dialog.isVisible()

        # Reopen dialog
        dlg2 = main_win._open_analytics_dashboard()
        try:
            assert dlg2 is not None
            assert dlg2 is not dlg1, "Reopened dialog should be a fresh instance"
            assert dlg2.isVisible() is True
            assert main_win._analytics_dialog is dlg2
        finally:
            if dlg2 is not None:
                dlg2.close()

    def test_tc_m43_07_mainwindow_shutdown(self, qapp, test_db: TrackingDatabase):
        """TC-M43-07: MainWindow shutdown cleanly handles open dashboard and coordinator shutdown."""
        # Scenario A: Shutdown with no dashboard open
        win_a = MainWindow(db=test_db, launcher=MockBrowserLauncher())
        win_a.close()

        # Scenario B: Shutdown with dashboard open
        win_b = MainWindow(db=test_db, launcher=MockBrowserLauncher())
        dlg = win_b._open_analytics_dashboard()
        assert dlg is not None
        assert dlg.isVisible() is True

        # Close MainWindow while dashboard is open
        win_b.close()

        # Dashboard should have been closed and coordinator shut down
        assert dlg.isVisible() is False
        assert win_b._analytics_dialog is None

    def test_tc_m43_08_construction_failure(self, main_win: MainWindow):
        """TC-M43-08: Construction failure is handled gracefully with logging and user alert."""
        with patch(
            "udemy_link_manager.ui.main_window.AnalyticsDashboardDialog",
            side_effect=RuntimeError("Simulated database failure"),
        ):
            with patch("udemy_link_manager.ui.main_window.QMessageBox.critical") as mock_critical:
                result = main_win._open_analytics_dashboard()
                assert result is None
                assert main_win._analytics_dialog is None
                # Error dialog presented
                assert mock_critical.called
                # MainWindow remains completely operational
                assert main_win.isEnabled()

    def test_tc_m43_09_existing_dashboard_preservation(self, main_win: MainWindow):
        """TC-M43-09: Integrated dashboard preserves all M4.1 and M4.2 tabs, KPI cards, charts, and models."""
        dlg = main_win._open_analytics_dashboard()
        try:
            assert dlg is not None

            # 1. 4 Tabs
            assert hasattr(dlg, "tab_widget")
            assert dlg.tab_widget.count() == 4
            expected_tabs = [
                "Activity & Trends",
                "Session Performance",
                "Failure Hotspots",
                "Collections & Audit",
            ]
            for i, expected_title in enumerate(expected_tabs):
                assert dlg.tab_widget.tabText(i) == expected_title

            # 2. 5 KPI Cards
            for attr in [
                "card_total_courses",
                "card_launch_requests",
                "card_failed_launches",
                "card_dispatch_rate",
                "card_starred_courses",
            ]:
                assert hasattr(dlg, attr), f"Missing KPI card {attr}"

            # 3. 4 Charts
            for attr in [
                "chart_daily",
                "chart_day_of_week",
                "chart_lifecycle",
                "chart_collection",
            ]:
                assert hasattr(dlg, attr), f"Missing chart {attr}"

            # 4. 4 Table Models
            for attr in [
                "session_model",
                "failure_model",
                "collection_model",
                "anomaly_model",
            ]:
                assert hasattr(dlg, attr), f"Missing table model {attr}"
        finally:
            if dlg is not None:
                dlg.close()

    def test_tc_m43_10_production_isolation(self, qapp, tmp_path: Path):
        """TC-M43-10: Complete production database isolation; zero writes to opened_links.sqlite3."""
        # 1. Check production database hash before test
        with open(PROD_DB_PATH, "rb") as f:
            pre_hash = hashlib.sha256(f.read()).hexdigest().upper()
        assert pre_hash == PROD_DB_HASH, "Production database was modified prior to test!"

        # 2. Run MainWindow + Analytics Dashboard workflow with temporary database
        isolated_db_path = tmp_path / "production_isolation_test.sqlite3"
        isolated_db = TrackingDatabase(db_path=isolated_db_path)
        win = MainWindow(db=isolated_db, launcher=MockBrowserLauncher())

        try:
            dlg = win._open_analytics_dashboard()
            assert dlg is not None
            assert dlg._db_path == isolated_db_path.resolve()
            dlg.refresh_data()
            dlg.close()
        finally:
            win.close()

        # 3. Verify production database hash remained identical
        with open(PROD_DB_PATH, "rb") as f:
            post_hash = hashlib.sha256(f.read()).hexdigest().upper()
        assert post_hash == PROD_DB_HASH, "Production database was modified during integration test!"


class TestAnalyticsDialogLifecycleHardening:
    """
    Milestone 4.4 Lifecycle Hardening and Disposal Verification Suite.

    Verifies:
    - TC-M44-01: Opening dashboard creates exactly one dialog child.
    - TC-M44-02: Repeated activation while visible does not create another dialog child.
    - TC-M44-03: Closing dialog and processing Qt deferred deletion destroys the C++ QObject.
    - TC-M44-04: Closed dialog is no longer present in MainWindow.children().
    - TC-M44-05: Reopening creates a fresh dialog instance.
    - TC-M44-06: At least five repeated open/close cycles do not accumulate hidden dialog children.
    - TC-M44-07: Stale finished/destroyed callbacks cannot clear a newer dialog reference.
    - TC-M44-08: MainWindow shutdown while dashboard is open initiates coordinator shutdown safely.
    - TC-M44-09: Coordinator shutdown and reaper retention work cooperatively without forced termination.
    - TC-M44-10: Construction failures still leave MainWindow usable with clean hierarchy.
    """

    def test_tc_m44_01_single_child_creation(self, main_win: MainWindow, qapp: QApplication):
        """TC-M44-01: Opening the dashboard creates exactly one dialog child under MainWindow."""
        assert len([c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]) == 0

        dlg = main_win._open_analytics_dashboard()
        try:
            assert dlg is not None
            assert dlg.isVisible() is True
            dialog_children = [c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]
            assert len(dialog_children) == 1
            assert dialog_children[0] is dlg
        finally:
            if dlg is not None:
                dlg.close()
                qapp.sendPostedEvents(None, int(QEvent.Type.DeferredDelete))
                qapp.processEvents()

    def test_tc_m44_02_repeated_activation_no_new_child(self, main_win: MainWindow, qapp: QApplication):
        """TC-M44-02: Activating dashboard again while visible does not create another dialog child."""
        dlg1 = main_win._open_analytics_dashboard()
        assert dlg1 is not None

        dialog_children_first = [c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]
        assert len(dialog_children_first) == 1

        # Second activation
        dlg2 = main_win._open_analytics_dashboard()
        try:
            assert dlg2 is dlg1
            dialog_children_second = [c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]
            assert len(dialog_children_second) == 1
            assert dialog_children_second[0] is dlg1
        finally:
            dlg1.close()
            qapp.sendPostedEvents(None, int(QEvent.Type.DeferredDelete))
            qapp.processEvents()

    def test_tc_m44_03_closing_and_deferred_delete_destroys_cpp_dialog(self, main_win: MainWindow, qapp: QApplication):
        """TC-M44-03: Closing dialog and processing Qt deferred deletion destroys the old C++ dialog."""
        dlg = main_win._open_analytics_dashboard()
        assert dlg is not None

        # Close dialog
        dlg.close()

        # Process Qt deferred deletion events
        qapp.sendPostedEvents(None, int(QEvent.Type.DeferredDelete))
        qapp.processEvents()

        # Attempting to call a C++ method on the deleted QObject must raise RuntimeError
        with pytest.raises(RuntimeError, match="already deleted"):
            dlg.isVisible()

    def test_tc_m44_04_dialog_absent_from_mainwindow_children(self, main_win: MainWindow, qapp: QApplication):
        """TC-M44-04: Closed dialog is no longer present in MainWindow.children()."""
        dlg = main_win._open_analytics_dashboard()
        assert dlg is not None
        assert len([c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]) == 1

        dlg.close()
        qapp.sendPostedEvents(None, int(QEvent.Type.DeferredDelete))
        qapp.processEvents()

        dialog_children = [c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]
        assert len(dialog_children) == 0
        assert main_win._analytics_dialog is None

    def test_tc_m44_05_reopening_creates_fresh_instance(self, main_win: MainWindow, qapp: QApplication):
        """TC-M44-05: Reopening creates a fresh, valid dialog instance."""
        dlg1 = main_win._open_analytics_dashboard()
        assert dlg1 is not None
        dlg1.close()
        qapp.sendPostedEvents(None, int(QEvent.Type.DeferredDelete))
        qapp.processEvents()

        dlg2 = main_win._open_analytics_dashboard()
        try:
            assert dlg2 is not None
            assert dlg2 is not dlg1
            assert dlg2.isVisible() is True
            assert main_win._analytics_dialog is dlg2
            dialog_children = [c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]
            assert len(dialog_children) == 1
            assert dialog_children[0] is dlg2
        finally:
            if dlg2 is not None:
                dlg2.close()
                qapp.sendPostedEvents(None, int(QEvent.Type.DeferredDelete))
                qapp.processEvents()

    def test_tc_m44_06_five_open_close_cycles_zero_child_accumulation(self, main_win: MainWindow, qapp: QApplication):
        """TC-M44-06: At least five repeated open/close cycles do not accumulate hidden dialog children."""
        for cycle in range(5):
            dlg = main_win._open_analytics_dashboard()
            assert dlg is not None
            assert dlg.isVisible() is True

            children_open = [c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]
            assert len(children_open) == 1, f"Cycle {cycle}: Expected 1 child while open, got {len(children_open)}"

            dlg.close()
            qapp.sendPostedEvents(None, int(QEvent.Type.DeferredDelete))
            qapp.processEvents()

            children_closed = [c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]
            assert len(children_closed) == 0, f"Cycle {cycle}: Expected 0 children after close, got {len(children_closed)}"
            assert main_win._analytics_dialog is None

        # Final assertion on MainWindow hierarchy
        final_children = [c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]
        assert len(final_children) == 0

    def test_tc_m44_07_stale_callbacks_cannot_clear_newer_reference(self, main_win: MainWindow, qapp: QApplication):
        """TC-M44-07: The old dialog's delayed finished or destroyed callback cannot clear a newer dialog reference."""
        # 1. Open first dialog
        dlg1 = main_win._open_analytics_dashboard()
        assert dlg1 is not None

        # 2. Simulate opening a newer second dialog reference
        newer_dlg_mock = MagicMock()
        main_win._analytics_dialog = newer_dlg_mock

        # 3. Deliver stale finished callback from dlg1
        main_win._on_analytics_dialog_finished(0, dialog=dlg1)
        assert main_win._analytics_dialog is newer_dlg_mock, "Stale finished callback cleared newer dialog reference!"

        # 4. Deliver stale destroyed callback from dlg1
        main_win._on_analytics_dialog_destroyed(None, dialog=dlg1)
        assert main_win._analytics_dialog is newer_dlg_mock, "Stale destroyed callback cleared newer dialog reference!"

        # 5. Deliver callback from the actual active dialog
        main_win._on_analytics_dialog_finished(0, dialog=newer_dlg_mock)
        assert main_win._analytics_dialog is None, "Matching dialog callback should reset reference."

        # Clean up dlg1
        dlg1.close()
        qapp.sendPostedEvents(None, int(QEvent.Type.DeferredDelete))
        qapp.processEvents()

    def test_tc_m44_08_mainwindow_shutdown_safe_coordinator_shutdown(
        self, qapp: QApplication, test_db: TrackingDatabase
    ):
        """TC-M44-08: MainWindow shutdown while dashboard is open initiates coordinator shutdown safely."""
        win = MainWindow(db=test_db, launcher=MockBrowserLauncher())
        dlg = win._open_analytics_dashboard()
        assert dlg is not None
        assert dlg.isVisible() is True

        with patch.object(dlg.coordinator, "shutdown", wraps=dlg.coordinator.shutdown) as mock_shutdown:
            win.close()
            mock_shutdown.assert_called_once_with(timeout_ms=500)

        qapp.sendPostedEvents(None, int(QEvent.Type.DeferredDelete))
        qapp.processEvents()
        assert win._analytics_dialog is None

    def test_tc_m44_09_coordinator_shutdown_and_reaper_retention(
        self, qapp: QApplication, test_db: TrackingDatabase
    ):
        """TC-M44-09: Coordinator shutdown and reaper retention work cooperatively without forced termination."""
        coord = AnalyticsCoordinator(service=AnalyticsService(test_db.db_path))

        # Start a refresh with default AnalyticsContext
        coord.refresh(AnalyticsContext())
        assert coord.active_worker is not None

        # Shut down with small timeout - worker must be cooperatively cancelled
        coord.shutdown(timeout_ms=50)

        # Worker should either be finished or registered in reaper
        if coord.active_worker is not None and not coord.active_worker.isFinished():
            with AbandonedWorkerReaper._LOCK:
                assert coord.active_worker in AbandonedWorkerReaper._ABANDONED_WORKERS

        # Final application quit cleanup must run safely without raising exceptions
        AbandonedWorkerReaper.on_application_quit(timeout_ms=500)

    def test_tc_m44_10_construction_failure_resilience(self, main_win: MainWindow, qapp: QApplication):
        """TC-M44-10: Construction failures still leave MainWindow usable with clean child hierarchy."""
        with patch(
            "udemy_link_manager.ui.main_window.AnalyticsDashboardDialog",
            side_effect=RuntimeError("Simulated database failure"),
        ):
            with patch("udemy_link_manager.ui.main_window.QMessageBox.critical") as mock_critical:
                res = main_win._open_analytics_dashboard()
                assert res is None
                assert main_win._analytics_dialog is None
                assert mock_critical.called

        # MainWindow remains enabled and interactive
        assert main_win.isEnabled() is True
        assert main_win.btn_analytics.isEnabled() is True

        # Zero orphaned dialog children
        dialog_children = [c for c in main_win.children() if isinstance(c, AnalyticsDashboardDialog)]
        assert len(dialog_children) == 0
