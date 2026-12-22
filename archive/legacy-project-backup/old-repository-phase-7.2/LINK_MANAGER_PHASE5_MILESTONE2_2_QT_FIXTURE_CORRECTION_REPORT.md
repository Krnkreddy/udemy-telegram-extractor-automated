# Phase 5 — Milestone 2.2: Qt Test Fixture Correction & Full Regression Validation Report

- **Date:** November 26, 2026
- **Auditor / Engineer:** Antigravity AI Assistant
- **Task Scope:** Narrowly scoped test-infrastructure correction and full monolithic regression validation
- **Status:** Complete (154/154 Unique Tests Passing in a Single Invocation)
- **Authorized Scope:** Milestone 2.2 Test Fixture Correction ONLY (Milestones 3, 4, and 5 remain unauthorized)

---

## 1. Executive Summary & Objective

The objective of Milestone 2.2 was to resolve the Qt application lifecycle conflict that caused the full link-manager test suite to abort with `qFatal` during monolithic execution (`pytest tests/test_link_manager/`), and to demonstrate that all 154 unique tests pass cleanly with exit code `0` in a single Pytest invocation.

### Key Outcomes
1. **Root Cause Confirmed:** The failure was conclusively reproduced and traced to PySide6 singleton inheritance. `test_analytics_models.py` created a `QCoreApplication` instance. When subsequent UI tests queried `QApplication.instance()`, PySide6 returned the living `QCoreApplication` pointer. When a `QWidget`/`QDialog` was constructed, Qt C++ asserted `qApp->inherits("QApplication")`, failed, and aborted via `qFatal`.
2. **Minimal Safe Correction Implemented:** A centralized session-scoped fixture was created in `tests/test_link_manager/conftest.py` initializing a genuine offscreen `QApplication(["--platform", "offscreen"])`. Conflicting per-module `qapp` fixtures were removed from 6 test modules, and `test_launcher_isolation.py` was updated to depend directly on the central fixture.
3. **Monolithic Regression Success:** In a single, uninterrupted Pytest invocation:
   ```powershell
   py -3.12 -m pytest tests/test_link_manager/ -v
   ```
   **All 154 tests passed in 95.50s with exit code 0.**
4. **Smoke Tests Verified:**
   - Scraper self-test (`main.py --test`): **PASS** (25/25 self-tests passed, exit code `0`).
   - Offline launcher smoke test (`open_link_manager.py --test`): **PASS** (exit code `0`).
5. **Zero Production Code Changes:** Strictly zero production files were modified. All modifications were confined to test infrastructure under `tests/test_link_manager/`.
6. **Data Integrity:** All 5 protected production baseline files are **100% byte-for-byte and hash-for-hash identical**.
7. **Thread Safety & Zero Terminate:** Codebase audit confirmed zero calls to `QThread.terminate()`. Worker cancellation, reaper retention, and `deleteLater()` deferred destruction were re-verified.

---

## 2. Reproduced Root Cause & Technical Diagnosis

### 2.1 PySide6 Qt Application Singleton Lifecycle
In Qt's C++ architecture:
- `QCoreApplication` is the base class of `QGuiApplication`, which is the base class of `QApplication`.
- The global variable `qApp` points to the active `QCoreApplication` instance.
- In PySide6, `QApplication.instance()` and `QCoreApplication.instance()` both return this identical `qApp` pointer.
- Once a `QCoreApplication` instance is created, creating a `QApplication` instance in the same process raises:
  `libshiboken: Please destroy the QCoreApplication singleton before creating a new QApplication instance.`
- Furthermore, creating any `QWidget` or `QDialog` checks:
  ```cpp
  if (Q_UNLIKELY(!qApp || !qApp->inherits("QApplication"))) {
      qFatal("QWidget: Must construct a QApplication before a QWidget");
  }
  ```

### 2.2 Failure Sequence in Monolithic Pytest
When running `py -3.12 -m pytest tests/test_link_manager/`, Pytest processes test files in alphabetical order:
1. `tests/test_link_manager/test_analytics.py` (22 tests) executes first; it does not touch Qt.
2. `tests/test_link_manager/test_analytics_models.py` (22 tests) executes second. Its local fixture was defined as:
   ```python
   @pytest.fixture(scope="session")
   def qapp() -> QCoreApplication:
       app = QCoreApplication.instance()
       if app is None:
           app = QCoreApplication([])
       return app
   ```
   This instantiated a C++ singleton `qApp` of type `QCoreApplication`.
3. `tests/test_link_manager/test_batch_manager_and_worker.py` (5 tests) executed third.
4. `tests/test_link_manager/test_curation_and_collections.py` executed fourth. Its local fixture was defined as:
   ```python
   @pytest.fixture(scope="session")
   def qapp():
       app = QApplication.instance()
       if not app:
           app = QApplication([])
       return app
   ```
5. When `test_curation_and_collections.py` executed its fixture, `app = QApplication.instance()` called Qt's `QCoreApplication::instance()`, returning the existing `QCoreApplication` instance from step 2.
6. The guard `if not app:` evaluated to `False` because the `QCoreApplication` instance is truthy.
7. Consequently, `QApplication([])` was never created, and `qapp` was returned as a `QCoreApplication`.
8. At test 16 (`test_collection_manager_dialog_headless`), the test instantiated `CollectionManagerDialog(test_db)`, which inherits from `QDialog` (`QWidget`).
9. Qt's C++ constructor evaluated `!qApp->inherits("QApplication")`, which was `true` (since `qApp` was only a `QCoreApplication`).
10. Qt immediately invoked `qFatal()`, calling C++ `abort()` and terminating the entire test runner process with exit code `1`.

### 2.3 Diagnostic Proof
Empirical testing confirmed that if a `QApplication` instance is created initially:
- `isinstance(app, QCoreApplication)` is `True`.
- `isinstance(app, QApplication)` is `True`.
- Non-GUI tests (threads, signals, models, timers) operate identically.
- GUI widget/dialog tests operate without assertion failure.
- A single offscreen `QApplication` satisfies the entire test suite.

---

## 3. Exact Fixture Changes & Files Modified

### 3.1 New File Created: `tests/test_link_manager/conftest.py`
A centralized session-scoped fixture was established:
```python
"""
tests/test_link_manager/conftest.py
===================================
Pytest session configuration and shared fixtures for Link Manager tests.
Provides a single session-wide offscreen QApplication instance.
"""

from __future__ import annotations

import os
import pytest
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
```

### 3.2 Per-Module Fixture Updates & Removals
To prevent local per-module fixtures from shadowing `conftest.py` or re-instantiating `QCoreApplication`, redundant/conflicting local `qapp` definitions were removed from the following 6 modules:

1. `tests/test_link_manager/test_analytics_models.py`:
   - **Removed:** Local `qapp() -> QCoreApplication` fixture (Lines 85-91).
   - **Replaced with:** `# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py`.
   - **Effect:** Tests in this module now receive the session `QApplication` from `conftest.py`. Type annotations (`qapp: QCoreApplication`) remain fully valid because `QApplication` is a subclass of `QCoreApplication`.
2. `tests/test_link_manager/test_reopening_engine.py`:
   - **Removed:** Local `qapp()` fixture (Lines 49-55).
   - **Replaced with:** `# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py`.
3. `tests/test_link_manager/test_batch_manager_and_worker.py`:
   - **Removed:** Redundant local `qapp()` fixture (Lines 21-27).
   - **Replaced with:** `# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py`.
4. `tests/test_link_manager/test_curation_and_collections.py`:
   - **Removed:** Redundant local `qapp()` fixture (Lines 56-61).
   - **Replaced with:** `# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py`.
5. `tests/test_link_manager/test_session_history_ui.py`:
   - **Removed:** Redundant local `qapp()` fixture (Lines 43-48).
   - **Replaced with:** `# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py`.
6. `tests/test_link_manager/test_ui_models.py`:
   - **Removed:** Redundant local `qapp()` fixture (Lines 20-25).
   - **Replaced with:** `# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py`.
7. `tests/test_link_manager/test_launcher_isolation.py`:
   - **Updated:** `ensure_qapp` fixture was updated to explicitly depend on the session `qapp`:
     ```python
     @pytest.fixture(autouse=True)
     def ensure_qapp(qapp):
         """Ensure offscreen QApplication exists for all Qt tests."""
         yield qapp
     ```

### 3.3 Production Code Invariance
- Zero production files under `src/udemy_link_manager/`, `src/udemy_scraper/`, `main.py`, or `open_link_manager.py` were modified.
- Zero database schemas or migrations were touched.

---

## 4. Full Regression Validation & Single-Invocation Test Results

### 4.1 Monolithic Pytest Command and Output Summary
The complete link-manager test suite was executed in a single invocation from the project root:

```powershell
py -3.12 -m pytest tests/test_link_manager/ -v
```

#### Final Execution Summary
```text
============================= test session starts =============================
platform win32 -- Python 3.12.10, pytest-9.2.0, pluggy-1.7.0 -- <PYTHON_3_12_EXE>
cachedir: .pytest_cache
rootdir: <REPO_ROOT>
configfile: pyproject.toml
plugins: anyio-4.15.1
collecting ... collected 154 items

[... 154 test cases executed across 14 modules ...]

======================= 154 passed in 95.50s (0:01:35) ========================
```

- **Exit Code:** `0`
- **Total Collected:** `154`
- **Passed:** `154`
- **Failed:** `0`
- **Skipped:** `0`
- **Deselected:** `0`
- **Errors:** `0`
- **Total Runtime:** `95.50s`

---

### 4.2 Before vs After Comparison

| Metric | Before Milestone 2.2 Correction | After Milestone 2.2 Correction |
|:---|:---:|:---:|
| **Single Invocation Command** | `py -3.12 -m pytest tests/test_link_manager/` | `py -3.12 -m pytest tests/test_link_manager/ -v` |
| **Execution Outcome** | Aborted at test 64 (`test_curation_and_collections.py`) | **154 / 154 Passed** |
| **Exit Code** | `1` (`qFatal` process abort) | **`0`** |
| **Failure Point** | `test_collection_manager_dialog_headless` | None (Passed) |
| **Duration** | Process aborted at ~20s | 95.50s (Full execution) |
| **Fixture Architecture** | Fragmented per-module `qapp` (Core vs Gui conflict) | Centralized offscreen `qapp` in `conftest.py` |

---

## 5. Reconciled Test Inventory Accounting

### 5.1 Authoritative 14-File Test Inventory

| # | Test File Path | Test Count | Scope / Functional Area |
|:---:|:---|:---:|:---|
| 1 | `tests/test_link_manager/test_analytics.py` | 22 | Analytics SQL, aggregations, retries, M_0 read-mark pinning |
| 2 | `tests/test_link_manager/test_analytics_models.py` | 22 | Milestone 2 DTOs, 6 table models, coordinator, reaper |
| 3 | `tests/test_link_manager/test_batch_manager_and_worker.py` | 5 | Batch queue management, opening worker signals |
| 4 | `tests/test_link_manager/test_curation_and_collections.py` | 18 | Collections, tags, notes, curation dialogs |
| 5 | `tests/test_link_manager/test_export_service.py` | 2 | CSV and TXT link export generation |
| 6 | `tests/test_link_manager/test_immutability_and_safety.py` | 1 | Production database immutability invariant |
| 7 | `tests/test_link_manager/test_launcher_isolation.py` | 11 | Offline launcher `--test` isolation & cleanup |
| 8 | `tests/test_link_manager/test_link_loader.py` | 7 | Link file parsing, loading, validation |
| 9 | `tests/test_link_manager/test_reopening_engine.py` | 15 | Reopening logic, retry tracking, session history |
| 10 | `tests/test_link_manager/test_session_history_ui.py` | 12 | Session history table models and dialog UI |
| 11 | `tests/test_link_manager/test_tracking_db.py` | 9 | TrackingDatabase CRUD, schema V2, transactions |
| 12 | `tests/test_link_manager/test_ui_models.py` | 6 | LinkTableModel, LinkFilterProxyModel, offline MainWindow |
| 13 | `tests/test_link_manager/test_v2_migration_and_recovery.py` | 14 | Schema V1 to V2 migration, WAL recovery, backups |
| 14 | `tests/test_link_manager/test_validation_and_normalization.py` | 10 | URL canonicalization, coupon parsing, domain validation |
| | **TOTAL UNIQUE TESTS** | **154** | **100% Passing in Single Invocation** |

---

### 5.2 Reconciliation of 155 Batch Executions vs 154 Unique Tests
In Milestone 2.1, disjoint batches were executed to avoid the `qFatal` abort:
- Batch 3 command: `test_launcher_isolation.py` (11) + `test_immutability_and_safety.py` (1) + `test_ui_models.py` (6) + `test_batch_manager_and_worker.py` (5) + `test_tracking_db.py` (9) = **32 tests**.
- Batch 5 command: `test_export_service.py` (2) + `test_link_loader.py` (7) + `test_validation_and_normalization.py` (10) + `test_immutability_and_safety.py` (1) = **20 tests**.

Because `test_immutability_and_safety.py` (1 test) was included in the argument list of both Batch 3 and Batch 5, it was executed twice ($154 + 1 = 155$ total test runs). The single monolithic run eliminates duplicate executions and confirms exactly **154 unique tests**.

---

## 6. Smoke Test Verification

### 6.1 Scraper Self-Test
Command executed:
```powershell
py -3.12 main.py --test
```
**Output:**
```text
All 25 self-tests passed.
```
- **Exit Code:** `0`
- **Result:** **PASS**

---

### 6.2 Isolated Offline Launcher Smoke Test
Command executed:
```powershell
py -3.12 open_link_manager.py --test
```
**Output:**
```text
[OK] Udemy Link Manager v1.0.0 initialized successfully in offline test mode.
```
- **Exit Code:** `0`
- **Result:** **PASS**
- **Lifecycle Assessment:** Temporary database created, schema populated, `MainWindow` initialized and rendered offscreen, event loop pumped, window closed cleanly, and temporary directory deleted with zero resource leaks or file lock violations.

---

## 7. Worker Shutdown & Thread Safety Recheck

A focused read-only audit of `src/udemy_link_manager/ui/analytics_models.py` confirmed:

1. **Active Worker Cancellation During Coordinator Shutdown:**
   - `AnalyticsCoordinator.shutdown(timeout_ms=5000)` sets `_is_shutting_down = True`, unsets `_active_worker`, requests cooperative cancellation (`worker.cancel()`), and waits up to `timeout_ms`.
2. **Abandoned Worker Retention:**
   - If a worker does not finish within `timeout_ms`, it is NOT terminated. Instead, a strong reference is maintained in `AbandonedWorkerReaper._ABANDONED_WORKERS` (guarded by `threading.RLock()`), preventing Python garbage collection of the `QThread` while the OS thread is active.
3. **Application `aboutToQuit` Handling:**
   - `AbandonedWorkerReaper.on_application_quit()` cooperatively cancels all abandoned workers and waits bounded time without terminating.
4. **Callback Safety After Coordinator/Widget Destruction:**
   - Signal handlers `_on_worker_data_ready`, `_on_worker_error`, and `_on_worker_cancelled` check `if self._is_shutting_down or gen != self._current_generation: return`.
   - Outdated worker signals are discarded silently without accessing destroyed UI widgets.
5. **Zero `QThread.terminate()` Calls:**
   - Exhaustive codebase search confirmed **zero occurrences of `.terminate()`** across `src/` and `tests/`. All 12 textual matches are comments emphasizing zero-terminate or mock assertions (`assert worker.terminate.call_count == 0`).
6. **No Premature Destruction of Running QThread Objects:**
   - Workers are constructed with `parent=None` (avoiding C++ QObject tree deletion hazards across threads).
   - Destruction is exclusively deferred via `worker.deleteLater()` after thread execution finishes.

---

## 8. Protected Production Data Verification

All five protected production baseline files were recalculated using SHA-256 and verified:

| Baseline File | Current Size (Bytes) | Expected Size (Bytes) | Computed SHA-256 Hash | Authoritative Expected Hash | Integrity Status |
|:---|:---:|:---:|:---|:---|:---:|
| `data/state/opened_links.sqlite3` | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **VERIFIED IDENTICAL** |
| `data/urls/udemy_links.txt` | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **VERIFIED IDENTICAL** |
| `data/urls/latest_run_links.txt` | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **VERIFIED IDENTICAL** |
| `data/checkpoints/seen_messages.json` | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **VERIFIED IDENTICAL** |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **VERIFIED IDENTICAL** |

**Baseline Integrity Status:** **100% UNCHANGED. ZERO BYTES MODIFIED.**

---

## 9. Conclusion & Readiness for Milestone 3

### 9.1 Summary Assessment
- The Qt test fixture lifecycle issue has been completely and permanently resolved.
- All 154 tests pass in a single, uninterrupted command (`py -3.12 -m pytest tests/test_link_manager/ -v`) with exit code `0`.
- Scraper and Link Manager smoke tests pass with exit code `0`.
- All production data files remain uncompromised.
- Phase 5 Milestone 2 is fully implemented, verified, regression-tested, and ready for acceptance.

### 9.2 Stop Condition
Work is stopped per instructions. Milestone 3 has not been started. Awaiting user review and authorization to proceed to Phase 5 Milestone 3 (UI Tab Integration & Analytics Dashboard View).
