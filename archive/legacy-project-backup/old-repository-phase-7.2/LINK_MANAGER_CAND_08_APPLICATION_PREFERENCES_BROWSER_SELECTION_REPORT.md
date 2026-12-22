# LINK MANAGER — CAND-08: APPLICATION PREFERENCES & BROWSER SELECTION REPORT

**Project:** Udemy & Telegram — Link Manager  
**Repository:** `<REPO_ROOT>`  
**Environment:** Windows 11 / Python 3.12.10 / PySide6 / pytest 9.2.0  
**Predecessor:** CAND-07 (Phase 6.4) — PASS  
**Milestone:** CAND-08 — Application Preferences & Browser Selection  
**Result:** COMPLETE — All CAND-08 requirements verified; Link Manager (`543/543`), non-Link-Manager (`166/166`), and offline test mode passed; single-process full run observed `708/709` passed with 1 pre-existing Phase 6.1.1 timing-skew flake (`test_subprocess_two_processes_simultaneous_stale_recovery`, verified passing in `543/543` Link Manager run); all 5 protected production baselines preserved byte-for-byte.

---

## 1. Opening & Closing Protected Production Baselines

Verified via Python SHA-256 (read-only) before implementation and after all edits and test runs:

| File | Expected Size (B) | Observed Size (B) | SHA-256 (Opening & Closing Identical) | Status |
|---|---:|---:|---|---|
| `data\urls\udemy_links.txt` | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | MATCH |
| `data\urls\latest_run_links.txt` | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | MATCH |
| `data\checkpoints\seen_messages.json` | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | MATCH |
| `data\state\opened_links.sqlite3` | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | MATCH |
| `dist\udemy_coupon_scraper_hardened.zip` | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | MATCH |

---

## 2. Pre-Implementation Audit Summary

All URL-launching and settings paths across `src/udemy_link_manager/` were audited before editing:

- **URL opening paths verified:**
  1. `MainWindow.open_next_batch()` -> `_start_worker()` -> `BatchManager.start_batch()` -> `OpeningWorker.run()` -> `self.launcher.launch(item.original_url)`
  2. `MainWindow.open_selected_links()` -> `_start_worker()` -> `BatchManager.start_batch()` -> `OpeningWorker.run()` -> `self.launcher.launch(...)`
  3. `MainWindow._on_table_context_menu()` (`Open Course in Browser`, `Open N Courses in Browser`, `Retry Failed Link`) -> `_start_worker()`
  4. `MainWindow._on_history_reopen_requested()` (triggered by `SessionHistoryDialog` session/failed/selected batch reopen) -> `_start_worker()`
  5. `SessionHistoryDialog._on_open_selected_in_browser()` -> `self.launcher.launch(ev.original_url)`
  6. `MainWindow._open_source_folder()` uses `os.startfile(folder)` strictly for the local filesystem folder containing source URL files (not web URLs) and was left untouched.
  7. `CourseDetailsDialog` has no URL launch action and was left untouched.
- **Settings persistence audit:** `MainWindow._restore_saved_state()` and `_save_current_state()` already persist `last_source_type`, `last_custom_path`, `last_batch_size`, and `last_delay_seconds` via `TrackingDatabase.get_setting()` / `set_setting()` on the existing `app_settings` table. Reusing `app_settings` under key `"browser_preferences"` provides ACID SQLite persistence, zero schema changes, automatic per-test/offline DB isolation, and full preservation of unrelated settings.

---

## 3. Architecture & Changes Implemented

### 3.1 Read-Only Browser Discovery & Centralized Launcher (`src/udemy_link_manager/services/browser_service.py`)
- Preserved `BrowserLauncherInterface`, `DefaultBrowserLauncher`, and `MockBrowserLauncher` without breaking existing tests or injected mocks.
- Added `BrowserSpec`, `BrowserInfo`, `SUPPORTED_BROWSER_SPECS`, `SUPPORTED_BROWSER_IDS`, `SYSTEM_DEFAULT_BROWSER_ID = "system_default"`, and `SYSTEM_DEFAULT_DISPLAY_NAME = "System Default Browser"`:
  - First-class discovery for **Google Chrome** (`chrome.exe`), **Microsoft Edge** (`msedge.exe`), and **Mozilla Firefox** (`firefox.exe`), plus **Brave** (`brave.exe`) only when reliably detected.
- Implemented `BrowserDiscoveryService`:
  - Strictly read-only discovery via Windows Registry `App Paths` (`HKCU`/`HKLM`, `winreg.KEY_READ`) and `StartMenuInternet\...\shell\open\command`, standard `%LOCALAPPDATA%` / `%PROGRAMFILES%` / `%PROGRAMFILES(X86)%` locations, and `shutil.which`.
  - Pure path parsing (`extract_executable_from_command`) and strict file/filename verification (`is_valid_browser_executable`) — never launches browsers, never modifies OS default-app settings, requires no elevated privileges, and rejects control characters or mismatched binaries.
- Implemented `ConfiguredBrowserLauncher` and `create_configured_launcher()`:
  - Validates Udemy URLs first via `validate_udemy_url()`.
  - Routes `"system_default"` through `DefaultBrowserLauncher` (`webbrowser.open_new_tab`).
  - Routes explicit browser selections through live discovery verification and spawns `[str(executable_path), url]` via `_spawn_browser_process` (`subprocess.Popen(..., shell=False, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL, close_fds=True)`).
  - **Refuses silent fallback:** If a selected browser is missing on disk or spawning raises `FileNotFoundError`/`PermissionError`/`OSError`, returns `(False, descriptive_error)` without invoking `webbrowser` and without mutating the saved preference.

### 3.2 Persistent Preference Store (`src/udemy_link_manager/services/preferences_service.py`)
- Added `BrowserPreference` and `BrowserPreferenceManager` backed safely by `TrackingDatabase.app_settings` key `"browser_preferences"` using thread-safe `threading.RLock` in-memory caching.
- Stores only minimal metadata (`{"version": 1, "browser_id": ..., "display_name": ...}`) — zero cookies, credentials, passwords, profiles, or browsing history.
- Defaults cleanly to `System Default Browser` when unset.
- Safely recovers to `System Default Browser` with `last_load_warning` on corrupt, truncated, wrong-type, or disallowed `browser_id` values, and handles SQLite/OS read/write errors without unhandled exceptions or overwriting unrelated `app_settings` keys.
- Preserves valid configured browser selections (e.g., `chrome`, `edge`, `firefox`, `brave`) even when temporarily unavailable on disk.

### 3.3 Preferences UI & Centralized Wiring
- **`src/udemy_link_manager/ui/preferences_dialog.py` (`PreferencesDialog`)**:
  - Displays saved browser selection, availability status (`Available` / `Unavailable`), resolved executable path or OS handler description, read-only `Refresh` button, privacy notice, warning banner (for missing browser or malformed-setting recovery), `Use System Default Browser` button, `Cancel`, `Apply`, and `Save`.
  - Surfaces `QMessageBox.warning` cleanly and stays open if persistence fails.
- **`src/udemy_link_manager/ui/main_window.py` (`MainWindow`)**:
  - Wired `BrowserDiscoveryService`, `BrowserPreferenceManager`, and `ConfiguredBrowserLauncher` whenever `launcher` is not explicitly overridden (keeping `MockBrowserLauncher` and custom test launchers isolated).
  - Added status bar indicator (`lbl_browser_preference`), `Preferences...` button (`btn_preferences`), and `Ctrl+,` shortcut (`action_preferences`).
  - Added pre-batch readiness check (`check_ready()`) in `_start_worker()` to surface a clear warning without opening fallback tabs or corrupting tracking state when a configured browser is unavailable.
  - Reloads preference state cleanly during `_restore_saved_state()` without overwriting `"browser_preferences"` in `_save_current_state()`.
- **`src/udemy_link_manager/ui/session_history_dialog.py`, `src/udemy_link_manager/workers/opening_worker.py`, `src/udemy_link_manager/ui/dialogs.py`**:
  - Defaulted `launcher=None` paths cleanly to `create_configured_launcher(db=self.db)`.
  - Updated `ConfirmRemainingDialog` with optional `browser_name` so batch confirmation copy reflects the selected browser accurately (with HTML escaping).

---

## 4. Verification Summary

All automated tests used monkeypatching, temporary SQLite databases, and fake `tmp_path` executables ONLY — no real browsers or the production scraper were ever launched, and no host browser installations were required.

| Check / Command | Outcome | Observed Counts & Timing | Exit Code |
|---|---|---|---|
| `py -3.12 -m py_compile` on all 7 modified/new modules | PASS | Clean compile | `0` |
| `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest tests/test_link_manager/test_cand08_browser_preferences.py -v` | PASS | `22 passed in 6.38s` | `0` |
| `py -3.12 open_link_manager.py --test` | PASS | Isolated UI startup/shutdown clean | `0` |
| `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest` (9 targeted Link Manager files) | PASS | `112 passed in 253.05s (0:04:13)` | `0` |
| `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest tests/test_link_manager/ -q` | PASS | `543 passed in 631.61s (0:10:31)` | `0` |
| `py -3.12 -m pytest --ignore=tests/test_link_manager -q` | PASS | `166 passed in 10.27s` (includes `test_security.py`) | `0` |
| `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest -q` (single-process 40 files, 709 tests) | `708 passed, 1 failed` | `708 passed, 1 failed in 685.53s (0:11:25)` (note below) | `1` |

### Full-Suite Single Failure Investigation Note (`task-14174`)
During the single-process full repository run (`709` collected tests across `40` files), `708` tests passed and 1 pre-existing Phase 6.1.1 lock-race test failed:
- `tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_two_processes_simultaneous_stale_recovery` (`AssertionError: Exactly one must succeed and one must fail; codes: [0, 0]`).
- This exact suite (`543/543`, including `test_runtime_safety_verification.py`) passed completely in `tests/test_link_manager/` (`task-14165`).
- Read-only diagnostic measurement confirmed root cause in the frozen Phase 6.1.1 helper `tests/test_link_manager/subprocess_lock_helper.py` (`sync_race`, unmodified): `subprocess_lock_helper.py` imports `PySide6` (via `AbandonedWorkerReaper`) without a readiness barrier and holds the lock for only `0.2s` (`time.sleep(0.2)`), while two cold child launches took `2.812s` combined (`ob: ACQUIRED ... oc: ACQUIRED ...`, `[0, 0]`), allowing the first child to release cleanly and exit before the second reached `lock.acquire()`. No Phase 6.1 worker, lock, or test code was modified per scope rules.

---

## 5. Stop Scope

CAND-08 implementation, verification, and reporting are complete. Execution stops cleanly after CAND-08 without beginning CAND-09.
