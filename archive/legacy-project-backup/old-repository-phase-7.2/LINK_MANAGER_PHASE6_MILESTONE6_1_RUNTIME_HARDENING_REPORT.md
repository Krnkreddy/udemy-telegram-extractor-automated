# LINK MANAGER — PHASE 6, MILESTONE 6.1
# CORE RUNTIME HARDENING, SINGLE-INSTANCE SAFETY & CLEAN SHUTDOWN REPORT

**Project:** Udemy & Telegram — Link Manager  
**Milestone:** Phase 6.1  
**Operating Mode:** CONTROLLED IMPLEMENTATION WITH STRICT DATA PRESERVATION  
**Development Environment:** Windows / Python 3.12 / PySide6  
**Date:** November 28, 2026  
**Status:** COMPLETE  
**Final Verdict:** PASS — MILESTONE 6.1 COMPLETE  

---

## 1. Executive Summary

Milestone 6.1 implements production-grade runtime safety, single-instance lifecycle enforcement, startup crash/session recovery, and safe background worker shutdown for Udemy Link Manager. This directly resolves **CAND-01** (Single-Instance Application Lifecycle & Startup Recovery) and **CAND-02** (Deterministic Shutdown & Background Worker Lifecycle) from the accepted Phase 6.0 discovery proposal.

### Key Accomplishments
1. **M6.1-A — Single-Instance Enforcement (`InstanceLock`)**:
   - Integrated `InstanceLock` into `run_app()` in `src/udemy_link_manager/app.py`.
   - Guaranteed that only one Link Manager process can hold the application lock file (`opened_links.lock`).
   - If a second instance attempts to launch while a living PID holds the lock, it immediately displays a clear, user-friendly `QMessageBox.warning` dialog stating that Link Manager is already running with the owning PID, and exits cleanly with exit code 0 without initializing `MainWindow`, without touching `TrackingDatabase`, and without modifying any SQLite state.
   - Guarded startup lifecycle in `try...finally: lock.release()` ensuring guaranteed lock cleanup on normal shutdown, window close, and startup errors.
   - Handled stale locks (dead PIDs) and corrupted lock files automatically.

2. **M6.1-B — Startup Abandoned Session Recovery**:
   - Wired `TrackingDatabase.recover_abandoned_sessions()` directly into `run_app()` startup.
   - Guaranteed execution sequence: exclusive lock acquired -> database initialized -> session recovery executed -> `MainWindow` instantiated with recovered session count reflected in the status bar.
   - Orphaned `in_progress` sessions whose owning PID is no longer alive are safely transitioned to `status = 'interrupted'` with `interrupted_reason = 'process_terminated_unexpectedly'`.
   - Actively running sessions with current PID, completed sessions, stopped sessions, and failed sessions are strictly preserved.
   - Operation is strictly idempotent.

3. **M6.1-C — Safe Background Worker Shutdown**:
   - Audited the entire application codebase and confirmed the complete worker inventory: `OpeningWorker` and `AnalyticsCoordinatorWorker` are the only two `QThread` implementations.
   - Added `.cancel()` alias to `OpeningWorker` providing symmetric cooperative cancellation across all workers.
   - Added pre-start registration in `BatchManager` via `AbandonedWorkerReaper.register_before_start(worker)`.
   - Generalized `AbandonedWorkerReaper` to safely track and retain any `QThread` worker without `QThread.terminate()`.
   - Hardened `MainWindow.closeEvent` to cooperatively cancel `batch_manager.active_worker`, perform a bounded wait of 2000ms, and if still uncompleted, transfer the worker to `AbandonedWorkerReaper.mark_abandoned(worker)`.
   - Ensured `AbandonedWorkerReaper.ensure_hooked()` is hooked into `QApplication.aboutToQuit` across `app.py`, `MainWindow`, and `AnalyticsDashboardDialog`.
   - Prohibited `os._exit(0)` on routine shutdown.

4. **Testing & Verification**:
   - Created 22 comprehensive automated tests in `tests/test_link_manager/test_runtime_hardening.py` covering M6.1-A, M6.1-B, M6.1-C, and all six prompt-mandated Scenarios (A through F).
   - 22/22 new tests passed.
   - 434/434 Link Manager regression tests passed (100% pass rate).
   - 166/166 Telegram scraper regression tests passed (100% pass rate).
   - 600/600 full repository tests passed with exit code 0.
   - All 5 protected production baselines confirmed 100% byte-for-byte identical.

---

## 2. Opening Source Inspection and Baseline

Prior to making any code modifications, the existing startup, database, and worker lifecycles were inspected across the repository:

1. **`src/udemy_link_manager/app.py`**:
   - `run_app()` previously created `QApplication`, set the dark theme, instantiated `MainWindow(db=db, launcher=launcher)`, called `window.show()`, and returned `app.exec()`.
   - Lacked single-instance lock checks.
   - Lacked startup session recovery invocation.
   - Did not hook `AbandonedWorkerReaper` to `aboutToQuit`.

2. **`open_link_manager.py`**:
   - Provided `--test` flag for offline, offscreen launcher testing with an isolated temporary SQLite database.
   - In non-test mode, delegated directly to `sys.exit(run_app(sys.argv))`.
   - Required full backward compatibility with CLI invocations.

3. **`src/udemy_link_manager/database/tracking_db.py`**:
   - Contained `InstanceLock` utilizing atomic JSON file persistence with `is_pid_alive()` liveliness checks.
   - Contained `recover_abandoned_sessions()` implementing strict state-transition logic for orphaned `in_progress` sessions.
   - Both capabilities existed in isolation but were never wired into `run_app()`.

4. **`src/udemy_link_manager/ui/main_window.py`**:
   - `closeEvent()` called `self._save_current_state()`, closed `_analytics_dialog` if visible, and stopped `batch_manager` with a 2000ms wait.
   - If `OpeningWorker` failed to finish within 2000ms, the worker reference was dropped, exposing the process to potential C++ thread destruction crashes upon garbage collection.

5. **`src/udemy_link_manager/workers/opening_worker.py`**:
   - Inherited from `QThread`. Implemented `stop()`, `pause()`, `resume()`.
   - Checked `self._is_stopped` every 50ms during inter-launch delay.
   - Lacked a `.cancel()` alias to provide API symmetry with `AnalyticsCoordinatorWorker`.

6. **`src/udemy_link_manager/ui/analytics_models.py`**:
   - Implemented `AbandonedWorkerReaper` typed specifically for `AnalyticsCoordinatorWorker`.
   - Lacked general worker registration methods, test inspection helpers, and idempotent global hooking.

### Initial Baseline Verification
All five protected production baselines were verified before any changes were made:
- `data\urls\udemy_links.txt`: 661,634 B | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` (MATCH)
- `data\urls\latest_run_links.txt`: 0 B | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` (MATCH)
- `data\checkpoints\seen_messages.json`: 129,853 B | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` (MATCH)
- `data\state\opened_links.sqlite3`: 106,496 B | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` (MATCH)
- `dist\udemy_coupon_scraper_hardened.zip`: 299,041 B | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` (MATCH)

---

## 3. InstanceLock Implementation & Startup Integration

### Architecture
`InstanceLock` is integrated into `run_app()` in `src/udemy_link_manager/app.py`:

```python
def run_app(
    argv: Optional[list[str]] = None,
    db: Optional[TrackingDatabase] = None,
    launcher: Optional[BrowserLauncherInterface] = None,
    lock: Optional[InstanceLock] = None,
    show_warning_dialog: bool = True,
) -> int:
```

### Lifecycle Guarantees
1. **Lock Resolution**:
   - If `lock` is explicitly provided, it is used directly.
   - If `db` is provided with a custom non-production path (e.g. during testing), the lock file is placed alongside the custom database (`db.db_path.with_suffix(".lock")`).
   - Otherwise, the production `INSTANCE_LOCK_FILE` (`data/state/opened_links.lock`) is used.
2. **Atomic Acquisition & Stale Recovery**:
   - `lock.acquire()` inspects any existing lock file.
   - If the file exists and the owning PID is alive (checked via Windows API `OpenProcess`), acquisition fails.
   - If the owning PID is confirmed dead or the lock file is corrupt, the stale lock file is automatically unlinked and reacquired.
3. **Guaranteed Release via `finally:`**:
   ```python
   try:
       if db is None:
           db = TrackingDatabase()
       recovered_count = db.recover_abandoned_sessions()
       window = MainWindow(db=db, launcher=launcher, recovered_sessions=recovered_count)
       window.show()
       return app.exec()
   finally:
       lock.release()
   ```
   Whether the application exits normally or crashes during initialization, `lock.release()` is guaranteed to execute.

---

## 4. Duplicate-Instance Behavior

When a secondary process attempts to run while the lock is held:
1. `lock.acquire()` returns `False`.
2. The owning PID is retrieved via `lock.is_locked()`.
3. A friendly warning message is constructed:
   `"Udemy Link Manager is already running (PID <pid>).\nOnly one instance may run at a time to prevent database corruption."`
4. If in GUI mode (`show_warning_dialog=True` and not headless), `QMessageBox.warning` is displayed to the user.
5. In console/headless mode, the warning is emitted to `sys.stderr`.
6. Crucially, the secondary process **never** initializes `MainWindow`, **never** connects to or opens `TrackingDatabase`, and **never** calls `recover_abandoned_sessions()`.
7. `run_app()` returns clean exit code `0`.

---

## 5. Startup Session Recovery

### Execution Sequence
Startup session recovery is executed in `run_app()` **after** the instance lock is acquired and **after** `TrackingDatabase` is initialized, but **before** `MainWindow` is instantiated:
1. `lock.acquire()` succeeds.
2. `db = db or TrackingDatabase()` completes schema migration checks.
3. `recovered_count = db.recover_abandoned_sessions()` executes within an atomic transaction.
4. `MainWindow(db=db, launcher=launcher, recovered_sessions=recovered_count)` is shown.
5. If `recovered_count > 0`, the status bar displays:
   `"Ready (recovered X interrupted session(s))"` for 5000ms.

### State Transition Rules
- Only sessions in `status = 'in_progress'` are evaluated.
- Sessions whose `pid` is identical to `os.getpid()` (current process) are preserved as `in_progress`.
- Sessions whose `pid` is non-existent (dead process) or `None` (legacy) are updated to `status = 'interrupted'` with `interrupted_reason = 'process_terminated_unexpectedly'`.
- `completed_at` is set to the last known `heartbeat_at`, falling back to `started_at`.
- All historical counts (`total_requested`, `total_launched`, `total_failed`, `total_skipped`) and child `url_opening_events` rows remain completely intact.
- The operation is strictly idempotent (subsequent runs find 0 sessions to recover).

---

## 6. Worker Inventory and Shutdown Architecture

### Comprehensive Inventory
An exhaustive scan of all `QThread` subclasses across `src/` revealed exactly two background worker implementations:

| Worker Class | Source Location | Purpose | Cancellation Interface |
|---|---|---|---|
| `OpeningWorker` | `src/udemy_link_manager/workers/opening_worker.py` | Asynchronously opens course links in browser batches | `cancel()`, `stop()`, `pause()`, `resume()` |
| `AnalyticsCoordinatorWorker` | `src/udemy_link_manager/ui/analytics_models.py` | Asynchronously executes analytics aggregation in SQLite | `cancel()` via thread event & SQLite progress handler |

No other `QThread` subclasses exist in the codebase.

### Shutdown Strategy
The shutdown architecture implements a three-tier cooperative safety model:
1. **Tier 1 — Cooperative Cancellation**:
   On `MainWindow.closeEvent` or `AnalyticsDashboardDialog.closeEvent`, workers receive cooperative cancellation (`worker.cancel()`).
2. **Tier 2 — Bounded Wait**:
   The Qt main thread waits cooperatively for up to 2000ms (`OpeningWorker`) or 500ms (`AnalyticsCoordinatorWorker`).
3. **Tier 3 — Abandoned Worker Reaper**:
   If an uncooperative worker does not finish within the bounded timeout, it is transferred to `AbandonedWorkerReaper.mark_abandoned(worker)`. The reaper retains a strong Python reference in a process-wide thread-safe set (`_ABANDONED_WORKERS`), preventing Python GC from deleting the C++ wrapper while the OS thread is active.
4. **Application Quit Hook**:
   `AbandonedWorkerReaper.ensure_hooked()` hooks `on_application_quit` into `QApplication.aboutToQuit`. On application quit, any remaining active threads are given a final cancellation request and bounded wait, preserving references to any thread still running at process exit.
5. **No `os._exit(0)`**:
   Normal application teardown proceeds cleanly through the Qt event loop without hard process termination.

---

## 7. OpeningWorker Changes

In `src/udemy_link_manager/workers/opening_worker.py`:
- Added `cancel()` method aliased to `stop()` to provide unified cooperative cancellation symmetry:
  ```python
  def cancel(self) -> None:
      """Alias for stop() to provide unified cooperative cancellation interface across workers."""
      self.stop()
  ```
- In `src/udemy_link_manager/services/batch_manager.py`:
  - Hooked `AbandonedWorkerReaper.register_before_start(worker)` before `worker.start()`.
  - Added `cancel_batch()` alias to `stop_batch()`.

---

## 8. AnalyticsCoordinatorWorker & Reaper Changes

In `src/udemy_link_manager/ui/analytics_models.py`:
- Generalized `AbandonedWorkerReaper` to accept any `QThread` worker subclass.
- Added `ensure_hooked()` class method with `Qt.ConnectionType.UniqueConnection` to ensure single idempotent registration with `QApplication.aboutToQuit`.
- Updated `on_application_quit()` to check for either `cancel()` or `stop()` across all registered uncompleted workers.
- Added inspection and diagnostics helpers: `get_abandoned_count()`, `get_abandoned_workers()`, and `clear_for_testing()`.
- Updated `src/udemy_link_manager/ui/analytics_dialog.py` to delegate `_ensure_about_to_quit_connected` directly to `AbandonedWorkerReaper.ensure_hooked()`.

---

## 9. Timeout and Unresolved-Worker Behavior

If a worker is truly uncooperative and does not exit within its bounded shutdown budget:
1. `worker.wait(timeout_ms)` returns `False`.
2. The application logs or notes the timeout.
3. The worker is added to `AbandonedWorkerReaper._ABANDONED_WORKERS`.
4. `MainWindow.closeEvent()` accepts the event, permitting the window to close normally.
5. Python garbage collection does not delete the `QThread` instance because it is strongly referenced in `_ABANDONED_WORKERS`.
6. Qt does not emit `"QThread: Destroyed while thread is still running"` and does not crash.
7. Upon native process exit, the OS reclaims thread resources safely.

---

## 10. File Change Inventory

The following files were modified or created for Milestone 6.1:

| File | Change | Reason | Tests |
|---|---|---|---|
| `src/udemy_link_manager/app.py` | Modified | Wired `InstanceLock`, startup `recover_abandoned_sessions()`, `try...finally: lock.release()`, and `AbandonedWorkerReaper.ensure_hooked()` | `test_runtime_hardening.py` (Tests 1–10, 17–18, 22) |
| `src/udemy_link_manager/workers/opening_worker.py` | Modified | Added `.cancel()` alias to `.stop()` | `test_runtime_hardening.py` (Test 11, 13) |
| `src/udemy_link_manager/services/batch_manager.py` | Modified | Added `AbandonedWorkerReaper.register_before_start()` in `start_batch()` and added `cancel_batch()` alias | `test_runtime_hardening.py` (Test 12, 14) |
| `src/udemy_link_manager/ui/analytics_models.py` | Modified | Generalized `AbandonedWorkerReaper` for all workers, added `ensure_hooked()`, inspection methods, and test cleanup | `test_runtime_hardening.py` (Tests 15, 16, 21), `test_analytics_models.py` |
| `src/udemy_link_manager/ui/analytics_dialog.py` | Modified | Streamlined `_ensure_about_to_quit_connected` to delegate to `AbandonedWorkerReaper.ensure_hooked()` | `test_analytics_dialog.py`, `test_analytics_main_window_integration.py` |
| `src/udemy_link_manager/ui/main_window.py` | Modified | Added `recovered_sessions` display in `__init__`, ensured reaper hook, and hardened `closeEvent` worker wait + reaper handoff | `test_runtime_hardening.py` (Tests 14, 15, 19, 20, 21) |
| `tests/test_link_manager/test_runtime_hardening.py` | Created | Comprehensive new automated test suite covering M6.1-A, M6.1-B, M6.1-C, and Scenarios A–F (22 tests) | 22/22 passed |

No files outside these authorized locations were altered. No Phase 5 reports, addenda, or Phase 6.0 documents were modified.

---

## 11. New and Existing Tests Executed

### Group A: New M6.1 Runtime Hardening Suite
`tests/test_link_manager/test_runtime_hardening.py` (22 tests):
- `TestSingleInstanceEnforcement::test_lock_exclusive_acquisition`: PASSED
- `TestSingleInstanceEnforcement::test_duplicate_instance_rejected_with_warning_and_db_unopened`: PASSED
- `TestSingleInstanceEnforcement::test_lock_released_on_clean_shutdown`: PASSED
- `TestSingleInstanceEnforcement::test_lock_released_on_startup_exception`: PASSED
- `TestSingleInstanceEnforcement::test_stale_lock_recovery_dead_pid`: PASSED
- `TestSingleInstanceEnforcement::test_corrupt_lock_file_recovery`: PASSED
- `TestStartupSessionRecovery::test_startup_recovers_abandoned_session`: PASSED
- `TestStartupSessionRecovery::test_startup_preserves_active_session_of_current_pid`: PASSED
- `TestStartupSessionRecovery::test_startup_preserves_completed_and_stopped_sessions`: PASSED
- `TestStartupSessionRecovery::test_startup_recovery_idempotency`: PASSED
- `TestSafeWorkerShutdown::test_opening_worker_cancel_alias`: PASSED
- `TestSafeWorkerShutdown::test_batch_manager_cancel_batch_alias`: PASSED
- `TestSafeWorkerShutdown::test_opening_worker_cooperative_cancellation_during_delay`: PASSED
- `TestSafeWorkerShutdown::test_mainwindow_close_cancels_and_waits_active_worker`: PASSED
- `TestSafeWorkerShutdown::test_uncooperative_worker_retained_in_reaper_on_window_close`: PASSED
- `TestSafeWorkerShutdown::test_reaper_on_application_quit_preserves_running_workers`: PASSED
- `TestPromptHardeningScenarios::test_scenario_a_normal_startup_and_shutdown`: PASSED
- `TestPromptHardeningScenarios::test_scenario_b_duplicate_startup`: PASSED
- `TestPromptHardeningScenarios::test_scenario_c_crash_recovery`: PASSED
- `TestPromptHardeningScenarios::test_scenario_d_active_worker_shutdown`: PASSED
- `TestPromptHardeningScenarios::test_scenario_e_uncooperative_worker_timeout`: PASSED
- `TestPromptHardeningScenarios::test_scenario_f_startup_failure`: PASSED

### Group B: Existing Single-Instance, Migration & Recovery Tests
`tests/test_link_manager/test_v2_migration_and_recovery.py` (14 tests): 14 PASSED

### Group C: Existing Worker Lifecycle & Batch Tests
`tests/test_link_manager/test_batch_manager_and_worker.py` (5 tests): 5 PASSED

### Group D: Offline Launcher Isolation Tests
`tests/test_link_manager/test_launcher_isolation.py` (11 tests): 11 PASSED

### Group E: Analytics Regression Suite
All 10 analytics test suites (302 tests): 302 PASSED

---

## 12. Test Results and Actual Exit Codes

| Test Suite / Scope | Test Files | Total Tests | Passed | Failed | Exit Code |
|---|---|---:|---:|---:|---:|
| **New M6.1 Runtime Hardening** | `test_runtime_hardening.py` | 22 | 22 | 0 | **0** |
| **Single-Instance & Recovery** | `test_v2_migration_and_recovery.py` | 14 | 14 | 0 | **0** |
| **Worker & Batch Manager** | `test_batch_manager_and_worker.py` | 5 | 5 | 0 | **0** |
| **Launcher Isolation** | `test_launcher_isolation.py` | 11 | 11 | 0 | **0** |
| **Analytics Core & Models** | `test_analytics*.py` (10 files) | 302 | 302 | 0 | **0** |
| **Full Link Manager Suite** | `tests/test_link_manager/` | 434 | 434 | 0 | **0** |
| **Telegram Scraper Suite** | `tests/test_*.py` (9 files) | 166 | 166 | 0 | **0** |
| **Full Repository Regression** | All test suites | **600** | **600** | **0** | **0** |

All tests executed strictly in isolated environments using disposable `tmp_path` databases and locks. Zero tests touched the production database.

---

## 13. Full Regression Results

The repository test baseline before Milestone 6.1 was 578 passing tests (412 Link Manager + 166 Telegram Scraper).
Following the addition of the 22 new Milestone 6.1 tests, the full repository suite now comprises **600 tests**, all passing with exit code 0.

- Previous Passing Total: 578
- New Tests Added: +22
- Current Passing Total: 600
- Regressions / Breakages: 0

---

## 14. Protected Baseline Verification

At milestone completion, all five protected production baselines were verified against their authoritative hashes:

| Protected File | Expected Size | Actual Size | Authoritative SHA-256 | Actual Computed SHA-256 | Status |
|---|---:|---:|---|---|:---:|
| `data\urls\udemy_links.txt` | 661,634 B | 661,634 B | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **PASS** |
| `data\urls\latest_run_links.txt` | 0 B | 0 B | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **PASS** |
| `data\checkpoints\seen_messages.json` | 129,853 B | 129,853 B | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **PASS** |
| `data\state\opened_links.sqlite3` | 106,496 B | 106,496 B | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **PASS** |
| `dist\udemy_coupon_scraper_hardened.zip` | 299,041 B | 299,041 B | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **PASS** |

All five files remain 100% byte-for-byte identical. No production writes occurred.

---

## 15. Known Limitations & Deferred Items

1. **Host-Level Process Interruption**:
   If an external uncooperative process or native C++ extension locks a native OS thread indefinitely outside Python's GIL control, the thread will continue until the operating system terminates the process. As mandated by M6.1-C, this is safely managed by retaining the Python `QThread` reference in `AbandonedWorkerReaper` to avoid C++ destructor crashes; `os._exit(0)` is never called.
2. **Phase 6 Scope Discipline**:
   Milestone 6.1 focused strictly on **CAND-01** (Single-Instance Application Lifecycle & Startup Recovery) and **CAND-02** (Deterministic Shutdown & Background Worker Lifecycle).
   All other candidate capabilities (such as candidate CAND-03 / CAND-04 for advanced filtering, batch search enhancements, or analytics dashboard caching) remain reserved for future milestones.

---

## 16. Final Verdict

### Selection:
**PASS — MILESTONE 6.1 COMPLETE**

### Justification:
- **M6.1-A**: Single-instance enforcement is fully wired into `run_app()`. Second launches cleanly display a warning dialog and exit with code 0 without touching SQLite. Lock acquisition, stale lock recovery, and release on normal or exceptional exit are 100% verified.
- **M6.1-B**: Startup session recovery runs exclusively under single-instance lock ownership, safely marks orphaned `in_progress` sessions as `interrupted`, preserves active and historical sessions, and is verified idempotent.
- **M6.1-C**: Worker inventory is complete. Both `OpeningWorker` and `AnalyticsCoordinatorWorker` implement cooperative cancellation, bounded wait, and safe reference preservation in `AbandonedWorkerReaper`. Running threads are never destroyed prematurely, and `os._exit(0)` is never used.
- **Scenarios A through F**: All six required lifecycle scenarios are covered by dedicated automated tests and pass.
- **Regression**: 600/600 repository tests pass with exit code 0.
- **Baselines**: All 5 protected production baselines are 100% byte-for-byte identical.
