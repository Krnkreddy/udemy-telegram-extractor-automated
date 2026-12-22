# Phase 5 — Milestone 1.2: Launcher Smoke Test Isolation & Baseline Acceptance Report

**Document Version:** 1.0.0  
**Implementation Date:** 2026-11-25  
**Authorization:** Approved F-29 Baseline Acceptance & Offline Launcher Test Isolation Only  
**Scope:** `open_link_manager.py` `--test` isolation, `tests/test_link_manager/test_launcher_isolation.py`, and baseline verification  
**Milestone 2 Implementation Status:** **STRICTLY NOT STARTED — NOT AUTHORIZED**  
**Final Verdict:** **PASS (100% INTACT & VERIFIED)**

---

## 1. Executive Summary

Milestone 1.2 successfully resolves Finding F-29 by:
1. **Formally Accepting the Production Database Baseline:** Recorded `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` as the authoritative Schema V2 production tracking database hash.
2. **Isolating the Offline Launcher Smoke Test (`--test`):** Updated `open_link_manager.py` so that passing `--test` creates an isolated unique temporary directory and database (`isolated_test_opened_links.sqlite3`), explicitly injecting this `TrackingDatabase` instance into `MainWindow`.
3. **Safe Resource Teardown:** Ensured that on window shutdown, settings are written exclusively to the temporary database, and all temporary resources (directory, database, WAL, and SHM sidecars) are safely cleaned up in a `finally:` block.
4. **Comprehensive Regression Testing:** Authored 6 targeted regression tests in `tests/test_link_manager/test_launcher_isolation.py`. All 6 passed.
5. **Full Regression & Integrity Verification:**
   - 293 total tests passed in the full repository test suite (0 failed, 0 errors).
   - Scraper self-test (`py -3.12 main.py --test`) passed all 25 tests.
   - Offline launcher smoke test (`py -3.12 open_link_manager.py --test`) succeeded offline.
   - All 5 protected production files remained **100% byte-for-byte and hash-for-hash identical** before and after all test executions.

---

## 2. Accepted Authoritative Production Database Baseline

In accordance with user authorization, the following baseline is formally accepted:

| Attribute | Authoritative Post-F-29 Value | Verification Method |
|---|---|---|
| **Filesystem Path** | `data/state/opened_links.sqlite3` | Disk inspection |
| **File Size** | **106,496 bytes** (26 pages $\times$ 4,096 B) | `os.path.getsize()` |
| **SHA-256 Checksum** | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | SHA-256 on raw file bytes |
| **Schema Version** | **Version 2** (`PRAGMA user_version = 0`, `schema_meta.version = 2`) | Read-only SQLite query |
| **Integrity Status** | `PRAGMA integrity_check` = `[('ok',)]` | Read-only connection (`mode=ro`) |
| **Preserved Records** | `opened_links`: 10 rows, `url_opening_events`: 10 rows, `opening_sessions`: 1 row, `schema_meta`: 1 row, `app_settings`: 3 rows | Verified row-for-row identical |

> [!IMPORTANT]
> No backup was restored. All existing pre-Milestone 1 backups in `data/state/backups/` are Schema V1 (36,864 bytes). Attempting restoration would have caused permanent loss of Schema V2 tables (`url_opening_events`, `schema_meta`, `collections`, `collection_items`).

---

## 3. Root Cause & Code Correction

### 3.1 Root Cause
Prior to Milestone 1.2, line 44 of `open_link_manager.py` invoked `win = MainWindow()`. In `MainWindow.__init__` (`src/udemy_link_manager/ui/main_window.py:94`):
```python
self.db = db or TrackingDatabase()
```
Because `db` was `None`, `MainWindow` initialized `TrackingDatabase()` with its default parameter (`TRACKING_DB_FILE` = `data/state/opened_links.sqlite3`), opening the production database in read-write mode. Upon window closure, `MainWindow.closeEvent()` called `self._save_current_state()`, executing `UPDATE` statements on `app_settings`, bumping the change counter from 4 to 5.

### 3.2 Exact Code Correction in `open_link_manager.py`

#### Before:
```python
def main():
    if "--test" in sys.argv:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        from udemy_link_manager.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow()
        win.show()
        app.processEvents()
        title = win.windowTitle()
        win.close()
        print(f"[OK] {title} initialized successfully in offline test mode.")
        sys.exit(0)

    sys.exit(run_app(sys.argv))
```

#### After:
```python
def main():
    if "--test" in sys.argv:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        import shutil
        import tempfile
        from PySide6.QtWidgets import QApplication
        from udemy_link_manager.database.tracking_db import TrackingDatabase
        from udemy_link_manager.ui.main_window import MainWindow

        temp_dir = tempfile.mkdtemp(prefix="link_mgr_offline_test_")
        temp_db_path = Path(temp_dir) / "isolated_test_opened_links.sqlite3"
        try:
            isolated_db = TrackingDatabase(db_path=temp_db_path)
            app = QApplication.instance() or QApplication([])
            win = MainWindow(db=isolated_db)
            win.show()
            app.processEvents()
            title = win.windowTitle()
            win.close()
            app.processEvents()
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        print(f"[OK] {title} initialized successfully in offline test mode.")
        sys.exit(0)

    sys.exit(run_app(sys.argv))
```

### 3.3 Key Architectural Properties Preserved
1. **Explicit Dependency Injection:** Uses the existing supported `MainWindow(db=...)` constructor parameter; no internal classes or private members were modified.
2. **Zero Production Contamination:** `isolated_db` points strictly to `isolated_test_opened_links.sqlite3` in a freshly created temp directory.
3. **Safe Teardown:** The `finally:` block guarantees that even if an exception occurs during UI event processing, `shutil.rmtree(temp_dir, ignore_errors=True)` removes the temporary directory and all SQLite sidecars.
4. **Preserved Production Flow:** When `--test` is not passed, `sys.exit(run_app(sys.argv))` executes unchanged.

---

## 4. Files Created or Modified

| File Path | Operation | Description |
|---|:---:|---|
| `open_link_manager.py` | Modified | Added temporary directory creation, isolated `TrackingDatabase` injection, and safe cleanup in `--test` mode. |
| `tests/test_link_manager/test_launcher_isolation.py` | Created | Added 6 focused unit and integration regression tests covering launcher isolation, injection, teardown, and production DB hash invariance. |

---

## 5. Regression Tests & Verification Results

### 5.1 Targeted Launcher Isolation Suite (`tests/test_link_manager/test_launcher_isolation.py`)
Command: `py -3.12 -m pytest tests/test_link_manager/test_launcher_isolation.py -v`  
Exit Code: `0` (Execution time: 20.93s)

| Test Function | Verification Scope | Result |
|---|---|:---:|
| `test_mainwindow_uses_injected_database` | Confirms `MainWindow(db=...)` binds `win.db`, `win.loader.db`, and `win.batch_manager.db` to injected DB instance | **PASSED** |
| `test_closing_test_window_does_not_touch_production_database` | Verifies `closeEvent()` / `_save_current_state()` writes settings to injected DB and leaves production DB untouched | **PASSED** |
| `test_offline_launcher_uses_isolated_db_path` | Spies on `TrackingDatabase.__init__` during `open_link_manager.main()` to prove `TRACKING_DB_FILE` is never used | **PASSED** |
| `test_offline_launcher_cleans_up_temporary_resources` | Asserts `mkdtemp` directory is cleanly deleted by `finally:` block upon `--test` exit | **PASSED** |
| `test_normal_launcher_behavior_remains_unchanged` | Asserts non-test invocation routes directly to `run_app(sys.argv)` | **PASSED** |
| `test_production_database_hash_invariance_under_launcher_subprocess` | Runs `py -3.12 open_link_manager.py --test` in real subprocess and verifies production DB hash invariance | **PASSED** |

### 5.2 Complete Repository Test Suite
Command: `py -3.12 -m pytest tests/`  
Exit Code: `0` (Execution time: 51.61s)  
Result: **293 passed in 51.61s (0 failed, 0 errors)**

### 5.3 Scraper & Application Smoke Tests
1. **Scraper Self-Test:** `py -3.12 main.py --test`  
   - Exit Code: `0`  
   - Output: `All 25 self-tests passed.`
2. **Offline Launcher Smoke Test:** `py -3.12 open_link_manager.py --test`  
   - Exit Code: `0`  
   - Output: `[OK] Udemy Link Manager v1.0.0 initialized successfully in offline test mode.`
3. **Syntax & Import Compilation Checks:**  
   - Command: `py -3.12 -m py_compile open_link_manager.py tests/test_link_manager/test_launcher_isolation.py`  
   - Exit Code: `0` (`[PASS] Syntax compilation successful.`)

---

## 6. Protected Production Baseline Hashes (Before vs. After)

Calculated immediately before making any changes and re-verified immediately after completing all test executions, subprocess launcher runs, and smoke tests:

| Protected File Path | Baseline Size | Pre-Run SHA-256 | Post-Run SHA-256 | Verification Status |
|---|:---:|---|---|:---:|
| `data/state/opened_links.sqlite3` | 106,496 B | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **100% INTACT** |
| `data/urls/udemy_links.txt` | 661,634 B | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **100% INTACT** |
| `data/urls/latest_run_links.txt` | 0 B | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **100% INTACT** |
| `data/checkpoints/seen_messages.json` | 129,853 B | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **100% INTACT** |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 B | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **100% INTACT** |

---

## 7. Remaining Findings & Status

- **Finding F-29:** Fully resolved and closed. The baseline change has been explained, accepted, and the trigger mechanism in `open_link_manager.py --test` has been permanently isolated.
- **Open Findings:** Zero open findings.

---

## 8. Final Verdict & Stop Condition

### Final Milestone 1.2 Verdict:
# **PASS (100% INTACT & VERIFIED)**

*(Basis: Baseline `24B028ED...` accepted; offline launcher smoke test successfully isolated using unique temporary databases; temporary resources cleanly unlinked on teardown; 6 new focused tests pass; all 293 repository tests pass; all 5 protected production baselines remain 100% untouched).*

### Stop Condition:
# **MILESTONE 1.2 COMPLETE — EXECUTION HALTED**
# **MILESTONE 2 IS STRICTLY NOT STARTED AND NOT AUTHORIZED**

In accordance with strict project governance, implementation is halted immediately. Awaiting explicit user review and approval before beginning Milestone 2.
