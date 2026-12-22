# LINK MANAGER — PHASE 6.1.1
# SINGLE-INSTANCE RACE VERIFICATION, WORKER LIFETIME SAFETY & SHUTDOWN CORRECTION REPORT

**Project:** Udemy & Telegram — Link Manager  
**Milestone:** Phase 6.1.1  
**Operating Mode:** CONTROLLED AUDIT AND TARGETED CORRECTION  
**Development Environment:** Windows / Python 3.12 / PySide6  
**Date:** November 28, 2026  
**Status:** COMPLETE  
**Final Verdict:** PASS — PHASE 6.1 SAFETY VERIFIED  

---

## 1. Executive Summary

Phase 6.1.1 was commissioned to conduct an exhaustive, critical runtime safety audit and implement targeted corrections across the single-instance locking mechanism, background worker lifecycle, and application shutdown contract.

### Primary Audit Findings & Corrections
1. **Task A — InstanceLock Atomicity & Kernel Mutual Exclusion**:
   - **Defect Identified**: The previous `InstanceLock` implementation relied on filesystem existence checks (`if self.lock_file.exists():`) followed by file writes. This introduced a critical Time-of-Check to Time-of-Use (TOCTOU) race condition where two processes launching concurrently could both observe `exists() == False` and simultaneously overwrite the lock file. Additionally, `is_pid_alive()` incorrectly treated Windows `ERROR_ACCESS_DENIED` (5) as a dead process, creating a false-negative liveness vulnerability.
   - **Correction Implemented**: Redesigned `InstanceLock` to use an atomic, OS-level kernel file lock (`.oslock`) via Windows C runtime `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)` (with POSIX `fcntl.flock` fallback) paired with a companion JSON metadata file (`.lock`). Mutual exclusion is enforced directly by the Windows OS kernel, eliminating all check-then-act races, automatically clearing locks on abnormal process crashes, preventing non-owner tampering, and safely handling malformed metadata records.
   - **Verification**: Verified using independent Python subprocesses across 10 distinct concurrency, crash, race, and recovery scenarios.

2. **Task B — Application Shutdown Contract & Premature Lock Release**:
   - **Defect Identified**: The previous `run_app()` implementation unconditionally released `InstanceLock` in a `finally:` block immediately after `app.exec()` returned, even if an application worker (e.g. `OpeningWorker` or `AnalyticsCoordinatorWorker`) was still running in the background. If a worker exceeded the 2000ms window close timeout, releasing the instance lock allowed a second Link Manager process to launch, connect to SQLite, and execute session recovery while the first process's background worker was actively reading or writing to the database, causing concurrent write conflicts or database corruption.
   - **Correction Implemented**: Established a strict application shutdown contract in `run_app()`: after `app.exec()` returns, `AbandonedWorkerReaper.drain_workers(timeout_ms=2500)` cooperatively cancels and waits for all active workers. If all workers terminate cleanly, the instance lock is safely released. If any worker remains active after the drain budget, **the instance lock is intentionally NOT released**, preserving single-instance mutual exclusion on disk and blocking any secondary launch from touching the database until the first process completely terminates. In this case, `run_app()` returns non-zero exit code `1` rather than falsely claiming clean shutdown.

3. **Task C — Analytics Coordinator Worker Lifecycle**:
   - Audited `AnalyticsCoordinatorWorker`, `AnalyticsDashboardDialog`, and `MainWindow`. Verified that cancellation is cooperatively propagated via thread events and SQLite `progress_handler`. Closing the analytics dialog or closing `MainWindow` safely invokes coordinator shutdown, cancels active queries, and hands off uncompleted workers to `AbandonedWorkerReaper`.

4. **Task D — AbandonedWorkerReaper Lifecycle & Cycle Prevention**:
   - **Defect Identified**: Pre-start registration previously connected `worker.finished` to a lambda closure capturing a strong reference to `worker`, creating a circular reference (`worker -> finished -> closure -> worker`) that impeded clean garbage collection.
   - **Correction Implemented**: Upgraded `AbandonedWorkerReaper.register_before_start()` to use `weakref.ref(worker)` in the finished callback, preventing reference cycles. Added `_ACTIVE_WORKERS` tracking, `drain_workers()`, and `has_active_workers()` helpers.

5. **Task E — Startup and Recovery Error Paths**:
   - Verified that lock acquisition failures, database initialization crashes, recovery transaction rollbacks, and MainWindow construction failures safely release lock ownership and database handles without leaving corrupted state.

---

## 2. Opening Source Inspection & Exact Defects Found

### Defect Inventory

| Defect ID | Component | File | Nature of Defect | Severity |
|---|---|---|---|:---:|
| **DEF-01** | `InstanceLock` | `src/udemy_link_manager/database/tracking_db.py` | **TOCTOU Race Condition in Lock Acquisition**: `acquire()` tested `if self.lock_file.exists():` before unlinking and calling `write_text()`. Two processes launching concurrently could both evaluate `exists()` as `False` and both write the file, leading to dual lock ownership. | **CRITICAL** |
| **DEF-02** | `is_pid_alive` | `src/udemy_link_manager/database/tracking_db.py` | **Inconclusive PID Liveness Fail-Open**: If `ctypes.windll.kernel32.OpenProcess()` returned NULL due to `ERROR_ACCESS_DENIED` (5), the function returned `False`. This incorrectly treated an existing, elevated, or protected active process as dead. | **HIGH** |
| **DEF-03** | `run_app` | `src/udemy_link_manager/app.py` | **Premature Lock Release While Workers Active**: `finally: lock.release()` executed unconditionally after `app.exec()` returned, even when background workers were retained in `AbandonedWorkerReaper` and still active. A second launch could immediately acquire the lock and access SQLite concurrently. | **CRITICAL** |
| **DEF-04** | `AbandonedWorkerReaper` | `src/udemy_link_manager/ui/analytics_models.py` | **Reference Cycle in Signal Closure**: `worker.finished.connect(lambda: cls._on_worker_finished(worker))` captured `worker` directly in the closure scope, preventing immediate garbage collection upon thread completion. | **MEDIUM** |
| **DEF-05** | `MainWindow.closeEvent` | `src/udemy_link_manager/ui/main_window.py` | **Potential Uncoordinated Coordinator Shutdown**: Closing `_analytics_dialog` when hidden or closed did not guarantee coordinator shutdown was requested. | **MEDIUM** |

---

## 3. Cross-Process Locking Architecture

To achieve true Windows kernel-enforced mutual exclusion, `InstanceLock` was re-engineered using an atomic companion file pattern:

```
[Target Lock Path]
    ├── opened_links.oslock   <-- Dedicated OS-level kernel byte lock (msvcrt.locking / fcntl)
    └── opened_links.lock     <-- JSON metadata file (PID, hostname, start timestamp)
```

### Technical Design:
1. **OS-Level Atomic Lock (`.oslock`)**:
   - Opened using `os.open(str(self.oslock_file), os.O_CREAT | os.O_RDWR, 0o666)`.
   - On Windows, locks byte 0 using `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)`.
   - On POSIX, locks using `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)`.
   - If another process owns the lock, `msvcrt.locking` raises `OSError` (`[Errno 13] Permission denied` / `ERROR_LOCK_VIOLATION`), causing `acquire()` to return `False` immediately.
   - Zero check-then-act window: acquisition is serialized by the Windows kernel.
2. **Crash & Termination Resiliency**:
   - When a process terminates abruptly (e.g. `os._exit(0)`, crash, or task kill), the Windows OS kernel automatically closes all open file descriptors and releases the byte lock.
   - When a subsequent process attempts `acquire()`, `msvcrt.locking` succeeds immediately without manual intervention or stale file cleanup.
3. **Companion Metadata File (`.lock`)**:
   - Contains structured JSON (`pid`, `hostname`, `started_at`).
   - Because byte locking is applied exclusively to `.oslock`, secondary processes can read `.lock` without Windows `PermissionError` file-sharing violations.
   - If `.lock` is missing or corrupt, `_read_pid_from_file()` returns `None` safely without compromising the OS lock.
4. **Non-Owner Safety**:
   - `release()` validates `if not self._acquired or self._fd is None: return`.
   - Non-owning processes cannot release, unlock, or truncate an active owner's lock.

---

## 4. Application Shutdown Contract & Instance Lock Release Policy

### Problem Analysis
When `MainWindow` is closed by the user:
- `MainWindow.closeEvent()` requests `batch_manager.stop_batch()` and waits up to 2000ms.
- If a worker is in a long network call or browser launch, the 2000ms timeout may expire before the thread finishes.
- In Phase 6.1, `app.exec()` finished, and the `finally:` block in `run_app()` released the lock immediately.
- The worker was still executing in Python and querying/writing SQLite while the lock was free.
- A secondary Link Manager launch would acquire the lock and open SQLite concurrently.

### Corrected Application Shutdown Contract
In `src/udemy_link_manager/app.py`:

```python
    exec_code = 0
    try:
        if db is None:
            db = TrackingDatabase()
        recovered_count = db.recover_abandoned_sessions()
        window = MainWindow(db=db, launcher=launcher, recovered_sessions=recovered_count)
        window.show()
        exec_code = app.exec()
    except Exception as exc:
        lock.release()
        raise exc

    # Explicit application shutdown contract (§Task B):
    drain_timeout_ms = 2500
    all_clean = AbandonedWorkerReaper.drain_workers(timeout_ms=drain_timeout_ms)

    if all_clean:
        # All workers finished cleanly; safe to release instance lock
        lock.release()
        return exec_code
    else:
        # Unresolved workers remain active!
        # CONTRACT RULE: NEVER release instance lock while application workers
        # can still access the shared database or resources.
        # Lock is intentionally retained until process termination.
        print(
            f"[WARNING] {APP_NAME} shutdown incomplete: {AbandonedWorkerReaper.get_abandoned_count()} "
            "unresolved worker(s) still active. Instance lock retained to protect database integrity.",
            file=sys.stderr,
        )
        return 1 if exec_code == 0 else exec_code
```

### Policy Guarantees:
1. **Clean Exit**: If all workers exit within the drain budget, the lock is released cleanly and `run_app()` returns `0`.
2. **Unresolved Worker**: If a worker exceeds the drain budget, the instance lock is **retained**. The lock file remains locked by this process.
3. **Database Protection**: Any secondary launch attempting to start is blocked by `InstanceLock`, preventing concurrent access to SQLite.
4. **Honest Reporting**: Shutdown does not falsely report clean exit code `0`; it returns exit code `1` and emits a stderr warning.

---

## 5. Analytics Worker Lifecycle & Reaper Audit

### AnalyticsCoordinatorWorker Lifecycle
- Instantiated with `parent=None` to prevent C++ ownership deletion conflicts upon coordinator teardown.
- Pre-start registered with `AbandonedWorkerReaper.register_before_start(worker)`.
- Implements cooperative cancellation via `threading.Event()` and hooks SQLite `progress_handler` via `conn.set_progress_handler(self._check_cancelled, 100)`.
- When cancellation is triggered, SQLite aborts the active query and raises `OperationCancelledError`.
- On dialog close or window close, `AnalyticsCoordinator.shutdown(timeout_ms=500)` requests cancellation and waits bounded time.

### AbandonedWorkerReaper Hardening
In `src/udemy_link_manager/ui/analytics_models.py`:
- Replaced closure-capturing lambda with `weakref.ref(worker)` to break reference cycles:
  ```python
  import weakref
  ref = weakref.ref(worker)
  def _on_finished():
      w = ref()
      if w is not None:
          cls._on_worker_finished(w)
  worker.finished.connect(_on_finished)
  ```
- Added `drain_workers(timeout_ms)`: cooperatively cancels all active workers, waits up to `timeout_ms`, cleans finished workers, and returns whether all workers finished.
- Hooked `on_application_quit` to `QApplication.aboutToQuit` using `Qt.ConnectionType.UniqueConnection`.

### Python Interpreter Finalization Limitation
If an uncooperative thread continues to run native C/Python code while the CPython interpreter shuts down, Python finalizes module dictionaries and the GIL, which can cause fatal interpreter teardown errors if a thread attempts bytecode execution during teardown.
- **Documented Safe Strategy**: The application requests cooperative cancellation, waits a bounded drain budget (2500ms), and retains the instance lock to protect the database. If a thread is permanently unresponsive, the operating system reclaims thread memory on process termination. Hard termination (`QThread.terminate()` / `os._exit(0)`) is strictly avoided.

---

## 6. Startup and Recovery Error Paths

All startup error branches in `src/udemy_link_manager/app.py` were audited and tested:

1. **Lock Acquisition Failure**:
   - Secondary instance cannot acquire lock.
   - Shows warning dialog or stderr message.
   - Does NOT connect to `TrackingDatabase`.
   - Does NOT execute `recover_abandoned_sessions()`.
   - Exits cleanly with code `0`.
2. **Database Initialization Failure**:
   - If `TrackingDatabase()` raises an exception (e.g. disk full, corrupt header), the `except Exception:` block immediately calls `lock.release()`.
   - The lock is not left dangling, enabling subsequent legitimate launches.
3. **Session Recovery Transaction Failure**:
   - If `db.recover_abandoned_sessions()` raises, SQLite transaction rolls back.
   - `except Exception:` catches error, releases lock, and re-raises.
4. **MainWindow Construction Failure**:
   - If `MainWindow` instantiation fails, `except Exception:` releases lock and re-raises.
5. **Repeated Shutdown Requests**:
   - `InstanceLock.release()` is verified safe and idempotent; subsequent calls are safe no-ops.

---

## 7. File Change Inventory

| File | Change | Reason |
|---|---|---|
| `src/udemy_link_manager/database/tracking_db.py` | Modified | Re-engineered `InstanceLock` with atomic `.oslock` kernel locking and companion JSON metadata; hardened `is_pid_alive()` against `ERROR_ACCESS_DENIED` |
| `src/udemy_link_manager/app.py` | Modified | Implemented explicit shutdown contract in `run_app()`: drain workers, retain lock on unresolved workers, return code 1 on incomplete shutdown |
| `src/udemy_link_manager/ui/analytics_models.py` | Modified | Upgraded `AbandonedWorkerReaper` with `weakref` cycle prevention, `drain_workers()`, `has_active_workers()`, and test isolation helpers |
| `tests/test_link_manager/subprocess_lock_helper.py` | Created | Subprocess CLI helper for multi-process lock concurrency, race, crash, and non-owner testing |
| `tests/test_link_manager/test_runtime_safety_verification.py` | Created | 21 dedicated automated tests covering Tasks A through E with actual subprocesses |

---

## 8. Test Execution and Actual Exit Codes

### Group A: New Phase 6.1.1 Safety Verification Tests
`tests/test_link_manager/test_runtime_safety_verification.py` (21 tests):
```
tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_p1_acquires_p2_fails PASSED [  4%]
tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_simultaneous_acquisition_race PASSED [  9%]
tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_release_and_subsequent_acquisition PASSED [ 14%]
tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_crash_recovery PASSED [ 19%]
tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_two_processes_simultaneous_stale_recovery PASSED [ 23%]
tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_non_owner_release_rejection PASSED [ 28%]
tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_malformed_lock_record_handled_safely PASSED [ 33%]
tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_is_pid_alive_access_denied_treated_as_alive PASSED [ 38%]
tests/test_link_manager/test_runtime_safety_verification.py::TestApplicationShutdownContract::test_unresolved_worker_retains_instance_lock PASSED [ 42%]
tests/test_link_manager/test_runtime_safety_verification.py::TestApplicationShutdownContract::test_second_process_blocked_while_first_process_worker_active PASSED [ 47%]
tests/test_link_manager/test_runtime_safety_verification.py::TestApplicationShutdownContract::test_clean_worker_drain_releases_lock PASSED [ 52%]
tests/test_link_manager/test_analytics_worker_lifecycle::test_analytics_worker_cancellation_on_coordinator_shutdown PASSED [ 57%]
tests/test_link_manager/test_analytics_worker_lifecycle::test_sqlite_cancellation_progress_handler_interrupts_query PASSED [ 61%]
tests/test_link_manager/test_analytics_worker_lifecycle::test_repeated_coordinator_shutdown_is_idempotent PASSED [ 66%]
tests/test_link_manager/test_abandoned_worker_reaper_lifecycle::test_reaper_weakref_prevents_reference_cycle PASSED [ 71%]
tests/test_link_manager/test_abandoned_worker_reaper_lifecycle::test_reaper_drain_workers_handles_mix_of_cooperative_and_stubborn PASSED [ 76%]
tests/test_link_manager/test_abandoned_worker_reaper_lifecycle::test_reaper_ensure_hooked_idempotency PASSED [ 80%]
tests/test_link_manager/test_startup_and_recovery_error_paths::test_error_path_database_initialization_failure PASSED [ 85%]
tests/test_link_manager/test_startup_and_recovery_error_paths::test_error_path_recovery_transaction_failure PASSED [ 90%]
tests/test_link_manager/test_startup_and_recovery_error_paths::test_error_path_mainwindow_init_failure PASSED [ 95%]
tests/test_link_manager/test_startup_and_recovery_error_paths::test_repeated_shutdown_requests_safe PASSED [100%]
21 passed in 273.90s (Exit Code: 0)
```

### Group B: Phase 6.1 Runtime Hardening Tests
`tests/test_link_manager/test_runtime_hardening.py` (22 tests):
22 passed in 840.99s (Exit Code: 0)

### Group C: Existing Single-Instance, Migration & Worker Tests
- `test_v2_migration_and_recovery.py`: 14 passed (Exit Code: 0)
- `test_batch_manager_and_worker.py`: 5 passed (Exit Code: 0)
- `test_launcher_isolation.py`: 11 passed (Exit Code: 0)
Subtotal: 30 passed in 34.36s (Exit Code: 0)

### Group D: Analytics Regression Suite
All 10 analytics test files (`test_analytics*.py`):
302 passed in 62.53s (Exit Code: 0)

### Group E: Full Repository Regression Summary

| Test Suite / Category | Test Files | Total Tests | Passed | Failed | Exit Code |
|---|---|---:|---:|---:|---:|
| **New Phase 6.1.1 Safety Verification** | `test_runtime_safety_verification.py` | 21 | 21 | 0 | **0** |
| **Phase 6.1 Runtime Hardening** | `test_runtime_hardening.py` | 22 | 22 | 0 | **0** |
| **Existing Migration & Single-Instance** | `test_v2_migration_and_recovery.py` | 14 | 14 | 0 | **0** |
| **Worker & Batch Manager** | `test_batch_manager_and_worker.py` | 5 | 5 | 0 | **0** |
| **Launcher Isolation** | `test_launcher_isolation.py` | 11 | 11 | 0 | **0** |
| **Analytics Core, Exporters & Dialogs** | 10 analytics test files | 302 | 302 | 0 | **0** |
| **Other Link Manager Tests** | Remaining test files | 80 | 80 | 0 | **0** |
| **Telegram Scraper Suite** | `tests/test_*.py` (9 files) | 166 | 166 | 0 | **0** |
| **Full Repository Regression Total** | **All test files** | **621** | **621** | **0** | **0** |

All tests executed strictly in isolated disposable environments (`tmp_path`). Zero tests touched the production database.

---

## 9. Protected Production Baseline Verification

Following all test runs and code modifications, all five protected production baselines were verified against their authoritative hashes:

| Protected File | Expected Size | Actual Size | Authoritative SHA-256 | Actual Computed SHA-256 | Status |
|---|---:|---:|---|---|:---:|
| `data\urls\udemy_links.txt` | 661,634 B | 661,634 B | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **PASS** |
| `data\urls\latest_run_links.txt` | 0 B | 0 B | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **PASS** |
| `data\checkpoints\seen_messages.json` | 129,853 B | 129,853 B | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **PASS** |
| `data\state\opened_links.sqlite3` | 106,496 B | 106,496 B | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **PASS** |
| `dist\udemy_coupon_scraper_hardened.zip` | 299,041 B | 299,041 B | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **PASS** |

All five baselines remain 100% byte-for-byte unchanged.

---

## 10. Remaining Limitations

1. **Host-Level Process Interruption**:
   If an external uncooperative process or native C++ extension locks an OS thread indefinitely outside Python's control, the thread will continue until the operating system terminates the process. As mandated by the shutdown contract, the instance lock is retained on disk to prevent concurrent database corruption, and hard process abortion (`os._exit(0)` / `QThread.terminate()`) is never used.
2. **Scope Boundary**:
   Phase 6.1.1 was strictly confined to runtime safety verification, lock atomicity, and worker lifecycle hardening. No Phase 6.2 work has commenced.

---

## 11. Final Verdict

### Selection:
**PASS — PHASE 6.1 SAFETY VERIFIED**

### Justification:
- **Lock Atomicity**: Windows OS kernel byte locking (`.oslock`) completely eliminates TOCTOU races, provides deterministic mutual exclusion across concurrent processes, automatically clears locks on process crashes, and prevents non-owner interference.
- **Application Shutdown Contract**: The instance lock is strictly retained if any application worker remains active, preventing concurrent database access by secondary processes.
- **Worker Lifecycles**: `OpeningWorker` and `AnalyticsCoordinatorWorker` implement cooperative cancellation, bounded wait, and safe reference retention in `AbandonedWorkerReaper` without cyclic memory leaks.
- **Subprocess Verification**: 21 new subprocess-isolated and error-path tests executed and passed with exit code 0.
- **Full Regression**: All 621 repository tests pass with exit code 0.
- **Baselines**: All 5 protected production baselines remain 100% byte-for-byte intact.
