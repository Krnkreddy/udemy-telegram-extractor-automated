"""
tests/test_link_manager/test_cand08_browser_preferences.py
==========================================================

Isolated unit & integration tests for CAND-08: Application Preferences &
Browser Selection.

Design guarantees:
- Never launches real browser processes.
- Never depends on host machine browser installations (uses tmp_path fake executables
  and monkeypatched discovery/spawner/webbrowser helpers).
- Uses strictly temporary SQLite databases and URL files.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import EventType, LinkItem, LinkStatus
from udemy_link_manager.services.browser_service import (
    BrowserDiscoveryService,
    BrowserInfo,
    ConfiguredBrowserLauncher,
    DefaultBrowserLauncher,
    MockBrowserLauncher,
    SYSTEM_DEFAULT_BROWSER_ID,
    SYSTEM_DEFAULT_DISPLAY_NAME,
    extract_executable_from_command,
    is_valid_browser_executable,
)
from udemy_link_manager.services.preferences_service import (
    BROWSER_PREFERENCES_KEY,
    BrowserPreference,
    BrowserPreferenceManager,
)
from udemy_link_manager.ui.main_window import MainWindow
from udemy_link_manager.ui.preferences_dialog import PreferencesDialog
from udemy_link_manager.ui.session_history_dialog import SessionHistoryDialog


@pytest.fixture(autouse=True)
def ensure_qapp(qapp):
    """Ensure a Qt application instance is active for UI dialog and window tests."""
    yield qapp


def _touch_fake_exe(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    exe = directory / name
    exe.write_bytes(b"MZ-fake-executable-for-unit-test")
    return exe


def _make_links_file(tmp_path: Path, count: int = 3) -> Path:
    urls = [
        f"https://www.udemy.com/course/cand08-course-{i}/?couponCode=CAND08_{i:02d}"
        for i in range(1, count + 1)
    ]
    links_file = tmp_path / "links.txt"
    links_file.write_text("\n".join(urls) + "\n", encoding="utf-8")
    return links_file


def _pump_until(predicate, timeout_ms: int = 4000) -> bool:
    import time

    deadline = time.monotonic() + (timeout_ms / 1000.0)
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    QApplication.processEvents()
    return bool(predicate())


# -----------------------------------------------------------------------------
# 1. Read-Only Browser Discovery & Validation
# -----------------------------------------------------------------------------


def test_extract_executable_from_command_handles_quotes_spaces_and_rejects_bad_inputs(tmp_path: Path):
    chrome_dir = tmp_path / "Program Files" / "Google" / "Chrome"
    chrome_exe = _touch_fake_exe(chrome_dir, "chrome.exe")

    assert extract_executable_from_command(f'"{chrome_exe}" --single-argument %1', ("chrome.exe",)) == chrome_exe
    assert extract_executable_from_command(f"{chrome_exe} --flag %1", ("chrome.exe",)) == chrome_exe
    assert extract_executable_from_command(str(chrome_exe), ("chrome.exe",)) == chrome_exe

    # Reject wrong exe name, missing closing quote, null bytes, empty strings
    assert extract_executable_from_command(f'"{tmp_path / "calc.exe"}"', ("chrome.exe",)) is None
    assert extract_executable_from_command(f'"{chrome_exe}', ("chrome.exe",)) is None
    assert extract_executable_from_command(f"{chrome_exe}\x00--bad", ("chrome.exe",)) is None
    assert extract_executable_from_command("", ("chrome.exe",)) is None
    assert extract_executable_from_command(None, ("chrome.exe",)) is None


def test_discovery_returns_only_system_default_when_no_browsers_found(tmp_path: Path):
    discovery = BrowserDiscoveryService(
        registry_lookup_fn=lambda spec: (None, ""),
        which_fn=lambda name: None,
        env={
            "LOCALAPPDATA": str(tmp_path / "empty_local"),
            "PROGRAMFILES": str(tmp_path / "empty_pf"),
            "PROGRAMFILES(X86)": str(tmp_path / "empty_pf86"),
        },
    )
    found = discovery.discover_browsers(include_unavailable=False)
    assert len(found) == 1
    assert found[0].browser_id == SYSTEM_DEFAULT_BROWSER_ID
    assert found[0].display_name == SYSTEM_DEFAULT_DISPLAY_NAME
    assert found[0].available is True
    assert found[0].is_system_default is True

    all_specs = discovery.discover_browsers(include_unavailable=True)
    assert len(all_specs) >= 4
    assert all(not entry.available for entry in all_specs if not entry.is_system_default)


def test_discovery_finds_installed_browsers_from_registry_standard_paths_and_which(tmp_path: Path):
    chrome_exe = _touch_fake_exe(tmp_path / "reg_chrome", "chrome.exe")
    edge_exe = _touch_fake_exe(
        tmp_path / "pf86" / "Microsoft" / "Edge" / "Application",
        "msedge.exe",
    )
    firefox_exe = _touch_fake_exe(tmp_path / "bin", "firefox.exe")

    def fake_registry(spec):
        if spec.browser_id == "chrome":
            return chrome_exe, "registry_app_paths"
        # Broken/nonexistent registry path for edge should safely fall through to standard_path
        if spec.browser_id == "edge":
            return tmp_path / "missing" / "msedge.exe", "registry_app_paths"
        return None, ""

    discovery = BrowserDiscoveryService(
        registry_lookup_fn=fake_registry,
        which_fn=lambda exe_name: str(firefox_exe) if exe_name == "firefox.exe" else None,
        env={
            "LOCALAPPDATA": str(tmp_path / "local"),
            "PROGRAMFILES": str(tmp_path / "pf"),
            "PROGRAMFILES(X86)": str(tmp_path / "pf86"),
        },
    )

    discovered = discovery.discover_browsers()
    by_id = {b.browser_id: b for b in discovered}

    assert SYSTEM_DEFAULT_BROWSER_ID in by_id
    assert by_id["chrome"].executable_path == chrome_exe
    assert by_id["chrome"].discovery_source == "registry_app_paths"
    assert by_id["edge"].executable_path == edge_exe
    assert by_id["edge"].discovery_source == "standard_path"
    assert by_id["firefox"].executable_path == firefox_exe
    assert by_id["firefox"].discovery_source == "which"
    assert "brave" not in by_id  # not present -> cleanly excluded

    # Validation helper rejects directories or mismatched names
    assert is_valid_browser_executable(chrome_exe, ("chrome.exe",)) is True
    assert is_valid_browser_executable(chrome_exe.parent, ("chrome.exe",)) is False
    assert is_valid_browser_executable(chrome_exe, ("firefox.exe",)) is False


def test_windows_registry_lookup_is_strictly_read_only(tmp_path: Path, monkeypatch):
    import sys
    import types
    from udemy_link_manager.services.browser_service import (
        SUPPORTED_BROWSER_SPECS,
        _read_windows_registry_browser,
    )

    chrome_exe = _touch_fake_exe(tmp_path / "Program Files" / "Google" / "Chrome" / "Application", "chrome.exe")
    edge_exe = _touch_fake_exe(tmp_path / "Edge", "msedge.exe")

    opened_flags = []

    class FakeKey:
        def __init__(self, val):
            self._val = val

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_winreg = types.ModuleType("winreg")
    fake_winreg.HKEY_CURRENT_USER = 1
    fake_winreg.HKEY_LOCAL_MACHINE = 2
    fake_winreg.KEY_READ = 0x20019

    def fake_open_key(hive, subkey, reserved=0, access=0):
        opened_flags.append(access)
        if hive == fake_winreg.HKEY_CURRENT_USER and subkey.endswith(r"App Paths\chrome.exe"):
            return FakeKey(f'"{chrome_exe}"')
        if hive == fake_winreg.HKEY_LOCAL_MACHINE and subkey.endswith(r"Microsoft Edge\shell\open\command"):
            return FakeKey(f'"{edge_exe}" --single-argument %1')
        raise FileNotFoundError(subkey)

    fake_winreg.OpenKey = fake_open_key
    fake_winreg.QueryValueEx = lambda key, name: (key._val, 1)

    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)

    path_c, src_c = _read_windows_registry_browser(SUPPORTED_BROWSER_SPECS["chrome"])
    assert path_c == chrome_exe
    assert src_c == "registry_app_paths"

    path_e, src_e = _read_windows_registry_browser(SUPPORTED_BROWSER_SPECS["edge"])
    assert path_e == edge_exe
    assert src_e == "registry_start_menu"

    assert opened_flags and all(flag == fake_winreg.KEY_READ for flag in opened_flags)


# -----------------------------------------------------------------------------
# 2. Persistence, Corruption Recovery, Unrelated Setting Preservation & Privacy
# -----------------------------------------------------------------------------


def test_preferences_default_persist_across_restarts_and_preserve_unrelated_settings(tmp_path: Path):
    db_path = tmp_path / "prefs_test.sqlite3"
    chrome_exe = _touch_fake_exe(tmp_path / "browsers", "chrome.exe")

    discovery = BrowserDiscoveryService(
        discover_fn=lambda: [
            BrowserInfo("chrome", "Google Chrome", chrome_exe, available=True, discovery_source="test")
        ]
    )

    db1 = TrackingDatabase(db_path=db_path)
    db1.set_setting("last_source_type", "custom")
    db1.set_setting("last_batch_size", "50")

    mgr1 = BrowserPreferenceManager(db=db1, discovery_service=discovery)
    assert mgr1.get_current_preference().browser_id == SYSTEM_DEFAULT_BROWSER_ID
    assert mgr1.last_load_warning is None

    ok, msg = mgr1.save_preference("chrome")
    assert ok is True, msg
    assert mgr1.get_current_preference().browser_id == "chrome"

    # Simulate restart by instantiating a brand new TrackingDatabase & Manager against same file
    db2 = TrackingDatabase(db_path=db_path)
    mgr2 = BrowserPreferenceManager(db=db2, discovery_service=discovery)
    assert mgr2.get_current_preference() == BrowserPreference("chrome", "Google Chrome")
    assert db2.get_setting("last_source_type") == "custom"
    assert db2.get_setting("last_batch_size") == "50"

    # Privacy guarantee: stored JSON contains ONLY non-sensitive preference metadata
    raw_payload = json.loads(db2.get_setting(BROWSER_PREFERENCES_KEY))
    assert set(raw_payload.keys()) == {"version", "browser_id", "display_name"}
    assert raw_payload["browser_id"] == "chrome"

    # Explicit reset back to default also preserves unrelated settings
    ok_reset, _ = mgr2.reset_to_default()
    assert ok_reset is True
    assert mgr2.get_current_preference().browser_id == SYSTEM_DEFAULT_BROWSER_ID
    assert db2.get_setting("last_source_type") == "custom"


@pytest.mark.parametrize(
    "corrupt_payload",
    [
        "{not valid json",
        '{"browser_id": "ch',
        '["chrome"]',
        "{}",
        '{"browser_id": ""}',
        '{"browser_id": 12345}',
        '{"browser_id": "../../Windows/System32/cmd.exe"}',
        '{"browser_id": "unknown_shell_cmd"}',
    ],
)
def test_malformed_or_corrupt_settings_recover_safely_to_system_default(tmp_path: Path, corrupt_payload: str):
    db = TrackingDatabase(db_path=tmp_path / "corrupt_prefs.sqlite3")
    db.set_setting("last_batch_size", "15")
    db.set_setting(BROWSER_PREFERENCES_KEY, corrupt_payload)

    mgr = BrowserPreferenceManager(db=db)
    pref = mgr.get_current_preference()
    assert pref.browser_id == SYSTEM_DEFAULT_BROWSER_ID
    assert pref.display_name == SYSTEM_DEFAULT_DISPLAY_NAME
    assert mgr.last_load_warning is not None
    assert db.get_setting("last_batch_size") == "15"


def test_inaccessible_database_read_and_write_handled_safely(tmp_path: Path):
    db = TrackingDatabase(db_path=tmp_path / "inaccessible_prefs.sqlite3")
    db.set_setting(BROWSER_PREFERENCES_KEY, json.dumps({"version": 1, "browser_id": "edge"}))

    with patch.object(db, "get_setting", side_effect=sqlite3.OperationalError("database locked")):
        mgr = BrowserPreferenceManager(db=db)
        assert mgr.get_current_preference().browser_id == SYSTEM_DEFAULT_BROWSER_ID
        assert mgr.last_load_warning is not None

    with patch.object(db, "set_setting", side_effect=PermissionError("read-only storage")):
        ok, err_msg = mgr.save_preference("chrome")
        assert ok is False
        assert "Permission" in err_msg or "Failed" in err_msg
        # Previous valid in-memory preference preserved cleanly
        assert mgr.get_current_preference().browser_id == SYSTEM_DEFAULT_BROWSER_ID


# -----------------------------------------------------------------------------
# 3. Launcher Behavior, URL Validation, Spawn Safety & No Silent Fallback
# -----------------------------------------------------------------------------


def test_configured_launcher_routes_default_and_named_browsers_safely(tmp_path: Path):
    db = TrackingDatabase(db_path=tmp_path / "launcher.sqlite3")
    chrome_exe = _touch_fake_exe(tmp_path / "chrome", "chrome.exe")
    firefox_exe = _touch_fake_exe(tmp_path / "firefox", "firefox.exe")

    discovery = BrowserDiscoveryService(
        discover_fn=lambda: [
            BrowserInfo("chrome", "Google Chrome", chrome_exe, available=True, discovery_source="test"),
            BrowserInfo("firefox", "Mozilla Firefox", firefox_exe, available=True, discovery_source="test"),
        ]
    )
    pref_mgr = BrowserPreferenceManager(db=db, discovery_service=discovery)

    web_calls: List[str] = []
    spawned: List[List[str]] = []

    launcher = ConfiguredBrowserLauncher(
        preference_manager=pref_mgr,
        discovery_service=discovery,
        default_launcher=DefaultBrowserLauncher(),
        process_spawner=lambda argv: spawned.append(list(argv)),
    )

    valid_url = "https://www.udemy.com/course/python-testing/?couponCode=SAFE123"
    invalid_url = "https://evil.example.com/phish"

    # Invalid URL is refused before any browser launch
    ok_bad, msg_bad = launcher.launch(invalid_url)
    assert ok_bad is False
    assert "Refused" in msg_bad
    assert web_calls == []
    assert spawned == []

    # Default mode delegates to webbrowser.open_new_tab cleanly
    with patch("udemy_link_manager.services.browser_service.webbrowser.open_new_tab", side_effect=lambda u: web_calls.append(u) or True):
        ok_def, msg_def = launcher.launch(valid_url)
        assert ok_def is True
        assert web_calls == [valid_url]
        assert spawned == []

        # Switch to Chrome -> spawns exact fake chrome.exe WITHOUT calling webbrowser
        assert pref_mgr.save_preference("chrome")[0] is True
        ok_chr, msg_chr = launcher.launch(valid_url)
        assert ok_chr is True
        assert "Google Chrome" in msg_chr
        assert spawned == [[str(chrome_exe), valid_url]]
        assert web_calls == [valid_url]  # unchanged

        # Switch to Firefox -> spawns exact fake firefox.exe
        assert pref_mgr.save_preference("firefox")[0] is True
        ok_ff, msg_ff = launcher.launch(valid_url)
        assert ok_ff is True
        assert "Mozilla Firefox" in msg_ff
        assert spawned[-1] == [str(firefox_exe), valid_url]
        assert web_calls == [valid_url]


def test_configured_launcher_refuses_silent_fallback_when_selected_browser_unavailable(tmp_path: Path):
    db = TrackingDatabase(db_path=tmp_path / "unavailable.sqlite3")
    chrome_exe = _touch_fake_exe(tmp_path / "chrome", "chrome.exe")

    discovery = BrowserDiscoveryService(
        discover_fn=lambda: [
            BrowserInfo("chrome", "Google Chrome", chrome_exe, available=True, discovery_source="test"),
        ]
    )
    pref_mgr = BrowserPreferenceManager(db=db, discovery_service=discovery)
    assert pref_mgr.save_preference("chrome")[0] is True

    # Simulate Chrome being uninstalled cleanly
    chrome_exe.unlink()

    web_calls: List[str] = []
    spawn_calls: List[List[str]] = []
    launcher = ConfiguredBrowserLauncher(
        preference_manager=pref_mgr,
        discovery_service=discovery,
        process_spawner=lambda argv: spawn_calls.append(list(argv)),
    )

    valid_url = "https://www.udemy.com/course/missing-browser-test/?couponCode=NONE"
    with patch("udemy_link_manager.services.browser_service.webbrowser.open_new_tab", side_effect=lambda u: web_calls.append(u) or True):
        ok, msg = launcher.launch(valid_url)

    assert ok is False
    assert "Google Chrome" in msg
    assert "not available" in msg.lower()
    # CRITICAL INVARIANT: no silent fallback to default browser or spawning
    assert web_calls == []
    assert spawn_calls == []
    # CRITICAL INVARIANT: saved preference is preserved until user explicitly changes it
    assert pref_mgr.get_current_preference().browser_id == "chrome"


def test_configured_launcher_never_uses_shell_true_and_handles_spawner_errors(tmp_path: Path):
    db = TrackingDatabase(db_path=tmp_path / "spawn_err.sqlite3")
    edge_exe = _touch_fake_exe(tmp_path / "edge", "msedge.exe")
    discovery = BrowserDiscoveryService(
        discover_fn=lambda: [
            BrowserInfo("edge", "Microsoft Edge", edge_exe, available=True, discovery_source="test"),
        ]
    )
    pref_mgr = BrowserPreferenceManager(db=db, discovery_service=discovery)
    pref_mgr.save_preference("edge")

    url = "https://www.udemy.com/course/edge-launch/?couponCode=EDGE1"

    # Verify default _spawn_browser_process passes shell=False explicitly to subprocess.Popen
    launcher = ConfiguredBrowserLauncher(preference_manager=pref_mgr, discovery_service=discovery)
    popen_calls = []

    class DummyProc:
        pass

    def fake_popen(argv, **kwargs):
        popen_calls.append((argv, kwargs))
        return DummyProc()

    with patch("udemy_link_manager.services.browser_service.subprocess.Popen", side_effect=fake_popen):
        ok, _ = launcher.launch(url)
    assert ok is True
    assert len(popen_calls) == 1
    assert popen_calls[0][0] == [str(edge_exe), url]
    assert popen_calls[0][1]["shell"] is False

    # Verify OSError during Popen fails cleanly without calling webbrowser
    web_calls = []
    with (
        patch("udemy_link_manager.services.browser_service.subprocess.Popen", side_effect=PermissionError("denied")),
        patch("udemy_link_manager.services.browser_service.webbrowser.open_new_tab", side_effect=lambda u: web_calls.append(u) or True),
    ):
        ok_err, msg_err = launcher.launch(url)
    assert ok_err is False
    assert "Permission denied" in msg_err
    assert web_calls == []


# -----------------------------------------------------------------------------
# 4. Preferences Dialog UI Behavior
# -----------------------------------------------------------------------------


def test_preferences_dialog_ui_selection_cancel_unavailable_warning_and_reset(tmp_path: Path):
    db = TrackingDatabase(db_path=tmp_path / "ui_prefs.sqlite3")
    chrome_exe = _touch_fake_exe(tmp_path / "chrome", "chrome.exe")
    firefox_exe = _touch_fake_exe(tmp_path / "firefox", "firefox.exe")

    available_list = [
        BrowserInfo("chrome", "Google Chrome", chrome_exe, available=True, discovery_source="test"),
        BrowserInfo("firefox", "Mozilla Firefox", firefox_exe, available=True, discovery_source="test"),
    ]
    discovery = BrowserDiscoveryService(discover_fn=lambda: available_list)
    pref_mgr = BrowserPreferenceManager(db=db, discovery_service=discovery)

    # 1. Cancel discards unapplied selection
    dlg1 = PreferencesDialog(preference_manager=pref_mgr, discovery_service=discovery)
    chrome_idx = dlg1.combo_browser.findData("chrome")
    assert chrome_idx >= 0
    dlg1.combo_browser.setCurrentIndex(chrome_idx)
    dlg1.btn_cancel.click()
    assert pref_mgr.get_current_preference().browser_id == SYSTEM_DEFAULT_BROWSER_ID

    # 2. Save persists selected browser
    dlg2 = PreferencesDialog(preference_manager=pref_mgr, discovery_service=discovery)
    emitted: List[BrowserPreference] = []
    dlg2.preference_changed.connect(emitted.append)
    dlg2.combo_browser.setCurrentIndex(dlg2.combo_browser.findData("chrome"))
    dlg2.btn_save.click()
    assert pref_mgr.get_current_preference().browser_id == "chrome"
    assert len(emitted) == 1
    assert emitted[0].browser_id == "chrome"

    # 3. Uninstall Chrome -> Preferences dialog displays warning & missing item, allows safe reset
    chrome_exe.unlink()
    dlg3 = PreferencesDialog(preference_manager=pref_mgr, discovery_service=discovery)
    dlg3.show()
    QApplication.processEvents()
    try:
        assert dlg3.warning_banner.isVisible() is True
        assert "Google Chrome" in dlg3.lbl_warning.text()
        assert dlg3.combo_browser.currentData() == "chrome"
        assert "Unavailable" in dlg3.lbl_browser_status.text()

        # Re-create chrome and test Refresh button picks it back up cleanly while keeping selection
        _touch_fake_exe(tmp_path / "chrome", "chrome.exe")
        dlg3.btn_refresh.click()
        QApplication.processEvents()
        assert dlg3.combo_browser.currentData() == "chrome"
        assert dlg3.lbl_browser_status.text() == "Available"

        # Apply button saves selection without closing dialog
        dlg3.combo_browser.setCurrentIndex(dlg3.combo_browser.findData("firefox"))
        dlg3.btn_apply.click()
        assert pref_mgr.get_current_preference().browser_id == "firefox"

        # Clicking Reset selects system_default cleanly, Save commits & clears warning
        dlg3.btn_reset_default.click()
        assert dlg3.combo_browser.currentData() == SYSTEM_DEFAULT_BROWSER_ID
        dlg3.btn_save.click()
        assert pref_mgr.get_current_preference().browser_id == SYSTEM_DEFAULT_BROWSER_ID
    finally:
        dlg3.close()

    # Reopen confirms clean System Default state with warning hidden
    dlg4 = PreferencesDialog(preference_manager=pref_mgr, discovery_service=discovery)
    dlg4.show()
    QApplication.processEvents()
    try:
        assert dlg4.warning_banner.isVisible() is False
        assert dlg4.combo_browser.currentData() == SYSTEM_DEFAULT_BROWSER_ID
    finally:
        dlg4.close()


def test_preferences_dialog_save_failure_surfaces_warning_and_stays_open(tmp_path: Path):
    db = TrackingDatabase(db_path=tmp_path / "ui_save_fail.sqlite3")
    chrome_exe = _touch_fake_exe(tmp_path / "chrome", "chrome.exe")
    discovery = BrowserDiscoveryService(
        discover_fn=lambda: [BrowserInfo("chrome", "Google Chrome", chrome_exe, available=True, discovery_source="test")]
    )
    pref_mgr = BrowserPreferenceManager(db=db, discovery_service=discovery)
    dlg = PreferencesDialog(preference_manager=pref_mgr, discovery_service=discovery)
    dlg.combo_browser.setCurrentIndex(dlg.combo_browser.findData("chrome"))

    with (
        patch.object(db, "set_setting", side_effect=OSError("disk full")),
        patch.object(QMessageBox, "warning") as mock_warn,
    ):
        dlg.btn_save.click()

    assert mock_warn.called
    assert pref_mgr.get_current_preference().browser_id == SYSTEM_DEFAULT_BROWSER_ID


# -----------------------------------------------------------------------------
# 5. MainWindow, Batch Execution, Session History & Error State Isolation
# -----------------------------------------------------------------------------


def test_mainwindow_all_open_flows_respect_selected_browser_and_tracking_state(tmp_path: Path):
    db = TrackingDatabase(db_path=tmp_path / "e2e_browser.sqlite3")
    links_file = _make_links_file(tmp_path, count=3)
    db.set_setting("last_source_type", "custom")
    db.set_setting("last_custom_path", str(links_file))
    db.set_setting("last_delay_seconds", "0.1")

    chrome_exe = _touch_fake_exe(tmp_path / "chrome", "chrome.exe")
    firefox_exe = _touch_fake_exe(tmp_path / "firefox", "firefox.exe")
    discovery = BrowserDiscoveryService(
        discover_fn=lambda: [
            BrowserInfo("chrome", "Google Chrome", chrome_exe, available=True, discovery_source="test"),
            BrowserInfo("firefox", "Mozilla Firefox", firefox_exe, available=True, discovery_source="test"),
        ]
    )

    spawned_argv: List[List[str]] = []

    class FakeProc:
        pass

    def fake_popen(argv, **kwargs):
        assert kwargs.get("shell") is False
        spawned_argv.append(list(argv))
        return FakeProc()

    win = MainWindow(db=db, browser_discovery=discovery)
    try:
        assert hasattr(win, "btn_preferences")
        assert win.btn_preferences.parent() == win.status_bar
        assert win.action_preferences.shortcut().toString() == "Ctrl+,"
        assert isinstance(win.launcher, ConfiguredBrowserLauncher)
        assert "System Default Browser" in win.lbl_browser_preference.text()

        # Select Chrome via preference manager + notify UI
        ok, _ = win.preferences_manager.save_preference("chrome")
        assert ok is True
        win._on_browser_preference_changed(win.preferences_manager.get_current_preference())
        assert "Google Chrome" in win.lbl_browser_preference.text()

        with (
            patch("udemy_link_manager.services.browser_service.subprocess.Popen", side_effect=fake_popen),
            patch("udemy_link_manager.services.browser_service.webbrowser.open_new_tab") as mock_web,
        ):
            # A. Open Selected (displayed row 0 regardless of active sort order) via button workflow
            idx0 = win.proxy_model.index(0, 0)
            src_row0 = win.proxy_model.mapToSource(idx0).row()
            expected_selected_item = win.table_model.get_item(src_row0)
            assert expected_selected_item is not None

            win.table_view.selectionModel().select(
                idx0, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows
            )
            win.open_selected_links()
            assert _pump_until(lambda: not win.batch_manager.is_busy())
            mock_web.assert_not_called()
            assert len(spawned_argv) == 1
            assert spawned_argv[0] == [str(chrome_exe), expected_selected_item.original_url]

            # Switch to Firefox for Open Next Batch (remaining 2 rows)
            win.preferences_manager.save_preference("firefox")
            win._on_browser_preference_changed(win.preferences_manager.get_current_preference())
            assert "Mozilla Firefox" in win.lbl_browser_preference.text()

            win.combo_batch_size.setCurrentIndex(win.combo_batch_size.findData(10))
            win.open_next_batch()
            assert _pump_until(lambda: not win.batch_manager.is_busy())
            mock_web.assert_not_called()
            assert len(spawned_argv) == 3
            assert spawned_argv[1][0] == str(firefox_exe)
            assert spawned_argv[2][0] == str(firefox_exe)

            # B. Row action (_start_worker used by context menu Open/Retry) and History batch reopen respect Firefox
            first_item = win.table_model.get_item(0)
            win._on_history_reopen_requested([first_item], EventType.REOPEN_SESSION.value)
            assert _pump_until(lambda: not win.batch_manager.is_busy())
            assert len(spawned_argv) == 4
            assert spawned_argv[3] == [str(firefox_exe), first_item.original_url]

            # C. SessionHistoryDialog "Open in Browser" direct action uses Firefox
            sess_dlg = SessionHistoryDialog(
                db=db,
                batch_manager=win.batch_manager,
                launcher=win.launcher,
                parent=win,
            )
            try:
                assert sess_dlg.session_table.model().rowCount() >= 1
                sess_dlg.session_table.selectRow(0)
                QApplication.processEvents()
                sess_dlg.event_table.selectRow(0)
                QApplication.processEvents()
                sess_dlg._on_open_selected_in_browser()
                assert len(spawned_argv) == 5
                assert spawned_argv[4][0] == str(firefox_exe)
                mock_web.assert_not_called()
            finally:
                sess_dlg.close()

        # Verify tracking DB persisted all 3 links as opened
        items = win.table_model.get_items()
        assert all(item.status == LinkStatus.OPENED for item in items)
    finally:
        win.close()
        QApplication.processEvents()


def test_mainwindow_and_session_history_handle_missing_browser_without_corrupting_tracking(tmp_path: Path):
    db = TrackingDatabase(db_path=tmp_path / "missing_browser_guard.sqlite3")
    links_file = _make_links_file(tmp_path, count=2)
    db.set_setting("last_source_type", "custom")
    db.set_setting("last_custom_path", str(links_file))

    chrome_exe = _touch_fake_exe(tmp_path / "chrome", "chrome.exe")
    discovery = BrowserDiscoveryService(
        discover_fn=lambda: [
            BrowserInfo("chrome", "Google Chrome", chrome_exe, available=True, discovery_source="test")
        ]
    )

    win = MainWindow(db=db, browser_discovery=discovery)
    try:
        win.preferences_manager.save_preference("chrome")
        win._update_browser_preference_indicator()

        # Simulate Chrome disappearing after configuration
        chrome_exe.unlink()
        win._update_browser_preference_indicator()
        assert "Unavailable" in win.lbl_browser_preference.text()

        # Attempt open_next_batch: must warn clearly, NEVER open via system default, NEVER corrupt tracking state
        with (
            patch("udemy_link_manager.services.browser_service.webbrowser.open_new_tab") as mock_web,
            patch.object(QMessageBox, "warning") as mock_warn,
        ):
            win.open_next_batch()

        mock_web.assert_not_called()
        assert mock_warn.called
        assert win.batch_manager.is_busy() is False
        assert win._last_launch_error is not None and "Google Chrome" in win._last_launch_error
        # All links remain REMAINING (tracking untouched!) and saved preference preserved
        assert all(item.status == LinkStatus.REMAINING for item in win.table_model.get_items())
        assert win.preferences_manager.get_current_preference().browser_id == "chrome"

        # Also verify OpeningWorker/BatchManager direct failure path keeps tracking honest (FAILED, never OPENED)
        items = win.table_model.get_items()
        with patch("udemy_link_manager.services.browser_service.webbrowser.open_new_tab") as mock_web2:
            worker = win.batch_manager.start_batch(
                items=[items[0]],
                delay_seconds=0.1,
                event_type=EventType.INITIAL_BATCH,
                launcher=win.launcher,
            )
            assert _pump_until(lambda: not worker.isRunning())
            mock_web2.assert_not_called()

        # Link marked launch_failed in tracking DB with open_count == 0 (never opened!)
        record = db.get_opened_status(items[0].canonical_url)
        assert record is not None
        assert record["opening_status"] == "launch_failed"
        assert record["open_count"] == 0
        assert "Google Chrome" in (record["last_error"] or "")

        # SessionHistoryDialog direct single-open failure surfaces QMessageBox.warning cleanly without fallback
        sess_dlg = SessionHistoryDialog(
            db=db,
            batch_manager=win.batch_manager,
            launcher=win.launcher,
            parent=win,
        )
        try:
            sess_dlg.session_table.selectRow(0)
            QApplication.processEvents()
            sess_dlg.event_table.selectRow(0)
            QApplication.processEvents()
            with (
                patch("udemy_link_manager.services.browser_service.webbrowser.open_new_tab") as mock_web3,
                patch.object(QMessageBox, "warning") as mock_sess_warn,
            ):
                sess_dlg._on_open_selected_in_browser()
            mock_web3.assert_not_called()
            assert mock_sess_warn.called
        finally:
            sess_dlg.close()
    finally:
        win.close()
        QApplication.processEvents()


def test_mainwindow_explicit_mock_launcher_stays_isolated(tmp_path: Path):
    db = TrackingDatabase(db_path=tmp_path / "mock_iso.sqlite3")
    links_file = _make_links_file(tmp_path, count=1)
    db.set_setting("last_source_type", "custom")
    db.set_setting("last_custom_path", str(links_file))

    mock_launcher = MockBrowserLauncher()
    win = MainWindow(db=db, launcher=mock_launcher)
    try:
        win.preferences_manager.save_preference("chrome")
        assert win.launcher is mock_launcher
        win.open_next_batch()
        assert _pump_until(lambda: not win.batch_manager.is_busy())
        assert len(mock_launcher.launched_urls) == 1
    finally:
        win.close()
        QApplication.processEvents()
