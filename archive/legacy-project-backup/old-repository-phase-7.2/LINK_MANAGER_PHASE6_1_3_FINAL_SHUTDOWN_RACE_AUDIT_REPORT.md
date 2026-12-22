# LINK MANAGER — PHASE 6.1.3: FINAL SHUTDOWN RACE AUDIT & WORKER RESOURCE-LIFETIME VERIFICATION REPORT

**Project:** Udemy & Telegram — Link Manager  
**Milestone:** Phase 6.1.3 (including Post-Regression Evidence Reconciliation)  
**Operating Mode:** Controlled Audit, Minimal Correction & Evidence-Strict Acceptance  
**Development Environment:** Windows / Python 3.12.10 / PySide6 / pytest 9.2.0  
**Date:** December 1, 2026  
**Final Verdict:** **INCOMPLETE**  

---

## 1. Executive Summary & Strict Verdict Rationale

Phase 6.1.3 audited three core safety invariants for `udemy_link_manager`:
1. **Worker registration/start atomicity** relative to `AbandonedWorkerReaper` shutdown transitions.
2. **Database connection and transaction cleanup** before worker completion signals (`finished`) and `QThread.isFinished()`.
3. **Process preservation and kernel instance-lock retention** (`wait_for_all_workers()`, `InstanceLock`) after `app.exec()` returns.

Targeted production corrections were applied in [`src/udemy_link_manager/ui/analytics_models.py`](src/udemy_link_manager/ui/analytics_models.py) and [`src/udemy_link_manager/services/batch_manager.py`](src/udemy_link_manager/services/batch_manager.py) to introduce atomic `AbandonedWorkerReaper.register_and_start()` under `AbandonedWorkerReaper._LOCK`, and a new 10-test suite [`tests/test_link_manager/test_shutdown_race_and_resource_lifetime.py`](tests/test_link_manager/test_shutdown_race_and_resource_lifetime.py) was created and executed (`10 passed in 3.94s`, exit code `0`). All five protected production baselines match byte-for-byte.

However, under the Phase 6.1.3 acceptance rules ("Do not weaken the acceptance criteria to obtain PASS" and "If any scenario is missing or merely simulated without proving the invariant, mark it INCOMPLETE"), the milestone **cannot be awarded `PASS`** and is marked **`INCOMPLETE`** due to four concrete, observed gaps:
1. **Monolithic single-process full-suite execution did not complete:** `py -3.12 -m pytest -q` stalled in `test_runtime_hardening.py` after test #464 (`task-13158`) and #460 (`task-13217`, >93 minutes) before server restarts, caused by quadratic/exponential `QApplication.setStyleSheet(DARK_THEME_QSS)` re-polishing across unclosed `MainWindow` widgets. Full 637-test execution was completed only via three partitioned runs (`594 + 21 + 22 = 637`).
2. **Pre-existing test failure in partitioned full-suite coverage:** `tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_simultaneous_acquisition_race` failed (`1 failed, 20 passed`, exit code `1`) with 2 acquisitions (`[26432, 28044]`), diagnosed as a test-timing race (`0.2s` lock hold expired before slower child processes completed Python/PySide6 startup) rather than a kernel lock flaw.
3. **Missing scenario in `test_shutdown_race_and_resource_lifetime.py`:** **Cancellation with DB cleanup** is not covered in the new suite (Test 1 cancels a `FastWorker` without DB operations; Tests 5–6 cover commit and exception rollback without cancellation).
4. **Simulated scenario rather than direct proof:** **Instance lock remains held while a worker is active** (Test 9, `test_process_preservation_wait_retains_lock_while_worker_active`) simulates `if all_clean: lock.release()` via a local variable (`# Simulate run_app shutdown evaluation:`) rather than exercising `run_app()` end-to-end; Tests 5–6 use synthetic `QThread` subclasses rather than asserting handle closure inside `OpeningWorker` / `AnalyticsCoordinatorWorker`.

---

## 2. Protected Production Baselines & Earlier Baseline-Check Failure Analysis

### 2.1 Protected Production Baseline Verification (Opening, Mid-Audit & Closing)

All five protected production files were verified read-only using Python `hashlib.sha256` before Phase 6.1.3 edits (`2026-11-28T22:20:22+05:30`), prior to post-regression runs (`2026-12-01T18:13:40+05:30`), and after all test executions (`2026-12-01T20:18:53+05:30` – `20:19:16+05:30`):

| File | Exists | Expected Size (B) | Actual Size (B) | Expected SHA-256 | Actual SHA-256 | Status |
|---|---|---:|---:|---|---|:---:|
| `data\urls\udemy_links.txt` | True | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH** |
| `data\urls\latest_run_links.txt` | True | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH** |
| `data\checkpoints\seen_messages.json` | True | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH** |
| `data\state\opened_links.sqlite3` | True | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **MATCH** |
| `dist\udemy_coupon_scraper_hardened.zip` | True | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH** |

### 2.2 Root Cause of Earlier Baseline Command Exit Code 1

During the opening baseline check on `2026-11-28T22:20:15+05:30`, the command:
```powershell
powershell -Command "
$files = @(...)
foreach ($f in $files) { ... $hash = ...; $len = ...; Write-Output ('{0} | Length: {1} | SHA256: {2}' -f $f, $len, $hash) ... }
"
```
exited with code `1`.

**Exact Cause:** `run_command` executes inside a Windows PowerShell shell. Wrapping the inline script in double quotes `"..."` for a nested `powershell -Command "..."` invocation caused the **outer PowerShell parser** to interpolate `$files`, `$f`, `$hash`, and `$len` in the outer scope—where none of them were defined—expanding every variable to `""` before passing the string to the child `powershell.exe`. Consequently, the child parser received `foreach ( in )` and `-f , ,`, failing with:
- `Missing variable name after foreach.`
- `Missing expression after unary operator ','.`
- `You must provide a value expression following the '-f' operator.`

This was purely a shell-quoting syntax error in the inspection command; zero files were read or modified by it, and the immediate read-only Python `hashlib.sha256` verification (`exit code 0`) confirmed all five files matched.

---

## 3. Production Changes & Architecture Audit

> **Note on VCS:** The workspace is not a Git repository (`git status --short` returned `fatal: not a git repository`). Modified-file identification was verified directly via filesystem timestamps and direct file inspection.

### 3.1 Exact Phase 6.1.3 Production & Test File Changes

| File | Timestamp (Local) | Change Summary |
|---|---|---|
| `src/udemy_link_manager/ui/analytics_models.py` | `2026-11-28 22:24:21` | Made `register_before_start` idempotent (`if worker in cls._ACTIVE_WORKERS: return`); added `unregister_worker(worker)` (`L865–869`) and atomic `register_and_start(worker)` (`L872–890`); added unstarted-worker discard check (`if hasattr(w, "isRunning") and not w.isRunning() and not w.isFinished()`) in `drain_workers()` (`L932–935`) and `wait_for_all_workers()` (`L1015–1018`); updated `AnalyticsCoordinator._dispatch_worker()` (`L1203`) to call `AbandonedWorkerReaper.register_and_start(worker)`. |
| `src/udemy_link_manager/services/batch_manager.py` | `2026-11-28 22:24:21` | Updated `BatchManager.start_batch()` (`L106`) to call `AbandonedWorkerReaper.register_and_start(worker)` atomically instead of separate `register_before_start(worker)` + `worker.start()`. |
| `tests/test_link_manager/test_shutdown_race_and_resource_lifetime.py` | `2026-11-28 22:26:55` | Created dedicated 10-test suite (428 lines) exercising registration/start atomicity, DB commit/rollback cleanup, reaper completion retention, and cross-process preservation. |
| `LINK_MANAGER_PHASE6_1_3_FINAL_SHUTDOWN_RACE_AUDIT_REPORT.md` | `2026-12-01` | Authoritative audit report (root copy + artifact mirror). |

### 3.2 Audit A — Registration / Start / Shutdown Race

1. **Synchronization (`analytics_models.py:803–890, 920–936`):**
   - `AbandonedWorkerReaper._LOCK = threading.RLock()` guards `_shutting_down`, `_ACTIVE_WORKERS`, `_ABANDONED_WORKERS`, `begin_shutdown()`, `register_before_start()`, `unregister_worker()`, `register_and_start()`, `mark_abandoned()`, `_on_worker_finished()`, `drain_workers()`, and `wait_for_all_workers()`.
   - In `register_and_start(worker)` (`L872–890`), `_LOCK` is held across both the `_shutting_down` check, `register_before_start(worker)` (`worker.finished` connection + `_ACTIVE_WORKERS.add(worker)`), and `worker.start()`. Thus `drain_workers()` or `begin_shutdown()` cannot interleave between registration and `worker.start()` for any caller using `register_and_start()`.
   - If `worker.start()` raises an exception, `except Exception:` discards `worker` from `_ACTIVE_WORKERS` and `_ABANDONED_WORKERS` before re-raising (`L887–890`).
2. **Identified Residual Hazards / Observations:**
   - **Legacy `register_before_start()` + unstarted pruning (`L840, L932–935, L1015–1018`):** `register_before_start()` remains public (still called in `tests/test_link_manager/subprocess_lock_helper.py` and older test files). If any caller used `register_before_start(w)` separately from `w.start()`, and `drain_workers()` or `wait_for_all_workers()` ran in the gap before `w.start()`, the new pruning check (`not w.isRunning() and not w.isFinished()`) would discard `w` from tracking while `w.start()` was not prevented from running subsequently. All production dispatchers (`BatchManager.start_batch` and `AnalyticsCoordinator._dispatch_worker`) now use `register_and_start()`, closing this gap in production code, though the legacy public method remains an API footgun.
   - **Pre-assignment of `active_worker` before `register_and_start()`:** In `BatchManager.start_batch()` (`batch_manager.py:97–106`), `self.active_worker = worker` is assigned before `register_and_start(worker)` is called. Similarly, in `AnalyticsCoordinator._dispatch_worker()` (`analytics_models.py:1195–1203`), `self._active_worker = worker` is set before `register_and_start(worker)`. If `register_and_start` raises `RuntimeError` due to concurrent shutdown or start failure, `active_worker` retains the unstarted instance (though `is_busy()` returns `False` because `isRunning()` is `False`).
   - **Lock held across blocking `wait()` in `drain_workers()` (`L929–961`):** `drain_workers()` holds `_LOCK` across `w.wait(rem_ms)` for up to `timeout_ms` (default 2500 ms). Any concurrent thread calling `is_shutting_down()` or `register_and_start()` blocks for up to `timeout_ms`, and cleanup relies on `worker.finished` firing via queued main-thread delivery rather than synchronous worker-thread acquisition of `_LOCK`.

### 3.3 Audit B — Protected Resource & Database Connection Lifetime

1. **Closing before worker completion (`tracking_db.py`, `analytics_service.py`, `opening_worker.py`, `analytics_models.py`):**
   - **`OpeningWorker.run()` (`opening_worker.py:95–192`):** Every DB write/read (`create_session`, `heartbeat_session`, `record_launch_success`, `record_launch_failure`, and `finally: update_session`) enters `TrackingDatabase.transaction()` (`tracking_db.py:488–500`), which executes `yield conn; conn.commit()` or `except: conn.rollback(); raise` and unconditionally executes `conn.close()` inside `finally:` before releasing `self._lock`. `TrackingDatabase` holds zero persistent connection objects across calls.
   - **`AnalyticsCoordinatorWorker.run()` (`analytics_models.py:1099–1129`):** Executes `AnalyticsService.fetch_dashboard_snapshot()`, which enters `_execute_with_retry()` -> `with self.get_read_only_connection() as conn:` (`analytics_service.py:770–782`). That context manager connects read-only (`uri=True`, `PRAGMA query_only = ON`) and unconditionally runs `conn.close()` in `finally:`. Inside `_snapshot_transaction()` (`L2040–2210`), `try ... finally: conn.set_progress_handler(None, 0)` runs, with `COMMIT` on success and `ROLLBACK` on `sqlite3.OperationalError` (including `SQLITE_INTERRUPT` code `9` -> `OperationCancelledError`), `OperationCancelledError`, and `Exception` before exiting `get_read_only_connection()`.
   - Because all DB access executes strictly within `run()`, and PySide6 transitions `isFinished()` to `True` and emits `worker.finished` only after `run()` returns, all SQLite handles and transactions are closed/rolled back/committed prior to worker completion.
2. **Queued callbacks & deferred UI signal handlers:**
   - Audited `MainWindow` slots (`main_window.py:735–804`): `_on_worker_link_launched`, `_on_worker_progress`, `_on_worker_completed`, `_on_worker_paused`, `_on_worker_resumed`, `_on_worker_stopped`, `_on_worker_error` only mutate in-memory `LinkItem` / `DashboardStats` and Qt UI controls; **zero DB access**.
   - Audited `AnalyticsDashboardDialog` slots (`analytics_dialog.py:807–860+`): `_on_progress_changed`, `_on_data_loaded`, `_on_load_failed`, `_on_load_cancelled` only update in-memory models, KPI cards, and charts; **zero DB access**.
   - Audited `AnalyticsCoordinator._on_worker_finished()` (`analytics_models.py:1223–1230`): if `not self._is_shutting_down` and `_pending_context` exists, `_dispatch_worker()` checks `AbandonedWorkerReaper.is_shutting_down()` and `register_and_start()` enforces `_shutting_down`, preventing post-shutdown worker spawning.
3. **Reaper retention vs active work (`analytics_models.py:863–911, 920–1037`):**
   - Workers remain in `_ACTIVE_WORKERS` / `_ABANDONED_WORKERS` while running (`isFinished() == False`). Neither `_on_worker_finished`, `drain_workers`, nor `wait_for_all_workers` calls `deleteLater()` or drops a running worker until `isFinished()` is `True` (modulo the unused legacy `register_before_start` gap noted in §3.2).

### 3.4 Audit C — Process Preservation (`wait_for_all_workers()` and `run_app()`)

- In `src/udemy_link_manager/app.py:95–129`:
  - After `app.exec()` returns, `AbandonedWorkerReaper.drain_workers(timeout_ms=drain_timeout_ms)` runs (default `2500` ms).
  - If `all_clean` is `False`, `run_app()` prints a warning and calls `AbandonedWorkerReaper.wait_for_all_workers(poll_interval_ms=50, timeout_ms=max_shutdown_wait_ms)` where `max_shutdown_wait_ms` defaults to `None`.
  - `wait_for_all_workers()` (`analytics_models.py:992–1036`):
    - Loops until `[w for w in (cls._ACTIVE_WORKERS | cls._ABANDONED_WORKERS) if not w.isFinished()]` is empty (or `timeout_ms` expires if explicitly supplied).
    - Sleeps `poll_interval_ms / 1000.0` (50 ms) between iterations (**does not busy-spin**).
    - Queries C++ thread completion state via `w.isFinished()` directly without `QApplication.processEvents()`, so it **works after `app.exec()` returns** without a running Qt event loop.
    - Only calls `lock.release()` (`app.py:117`) when `all_clean` is `True`.
  - **Unresponsive Worker Behavior:** Because `QThread.terminate()` and `os._exit()` are never called, when `max_shutdown_wait_ms=None` (production default from `open_link_manager.py:124`), an unresponsive worker will keep the Link Manager process alive holding the kernel `.oslock` handle indefinitely until the worker finishes (or is externally killed by the OS/user). Note also that if an explicit finite `max_shutdown_wait_ms` is passed and expires, `run_app()` logs a warning and returns `1` without calling `lock.release()`, though subsequent OS process termination (`sys.exit(1)`) still causes Windows to close open file descriptors.

### 3.5 Audit D — Exhaustive Application-Wide Worker & Concurrency Inventory

Every source file under `src/` (`45` files), root entry points (`open_link_manager.py`, `main.py`), and `scripts/` was searched for `QThread`, `QRunnable`, `QThreadPool`, `QProcess`, `QTimer`, `threading`, `concurrent.futures`, `ThreadPoolExecutor`, `ProcessPoolExecutor`, `multiprocessing`, `asyncio`, `subprocess`, `Popen`, `webbrowser`, `os.startfile`, and `os._exit`.

| Mechanism / Symbol | Source Location | Protected Resource Interaction | Registered with Preservation (`AbandonedWorkerReaper`)? | Disposition / Rationale |
|---|---|---|---:|---|
| `OpeningWorker(QThread)` | `src/udemy_link_manager/workers/opening_worker.py:25`, dispatched in `BatchManager.start_batch()` (`batch_manager.py:89–107`) | **Yes** — writes/reads `opened_links.sqlite3` via `TrackingDatabase` & opens URLs | **Yes** (`register_and_start` at `batch_manager.py:106`; `mark_abandoned` in `main_window.py:511`) | Accounted for & protected |
| `AnalyticsCoordinatorWorker(QThread)` | `src/udemy_link_manager/ui/analytics_models.py:1064`, dispatched in `AnalyticsCoordinator._dispatch_worker()` (`analytics_models.py:1189–1203`) | **Yes** — read-only queries on `opened_links.sqlite3` via `AnalyticsService` | **Yes** (`register_and_start` at `analytics_models.py:1203`; `mark_abandoned` at `L1249`) | Accounted for & protected |
| `webbrowser.open_new_tab(url)` | `src/udemy_link_manager/services/browser_service.py:49` | No SQLite access; called synchronously inside `OpeningWorker.run()` | Covered inside `OpeningWorker` | OS hands off URL to browser |
| `os.startfile(folder)` / `subprocess.run(["xdg-open", str(folder)])` | `src/udemy_link_manager/ui/main_window.py:588, 590` | No SQLite access; opens local URL folder on explicit user action (`_open_source_folder`) | No (Excluded) | UI folder reveal only; no DB access |
| `QThread.currentThread()` affinity guards | `analytics_dialog.py:1036`, `analytics_pdf_export_service.py:162` | Main-thread guard for PDF export (`export_pdf` runs synchronously on GUI thread) | N/A | Defensive thread check, not a worker |
| `threading.RLock` / `threading.Event` | `analytics_models.py:803, 1087`, `tracking_db.py:316` | Synchronization primitives only | N/A | Not background workers |
| `asyncio` (`asyncio.run`, `await asyncio.sleep`) | `main.py:50`, `src/udemy_scraper/{cli,scanner,telegram_client,url_resolver}.py`, `scripts/diagnostics/inspect_telegram_buttons.py` | Separate Telegram CLI extractor touching `udemy_links.txt`, `seen_messages.json`; never opens `opened_links.sqlite3` or runs in `open_link_manager.py` | Excluded (Uses separate `udemy_scraper/file_lock.py` `.extractor.lock`) | Separate standalone CLI application |
| `QTimer`, `QRunnable`, `QThreadPool`, `QProcess`, `threading.Thread`, `threading.Timer`, `ThreadPoolExecutor`, `ProcessPoolExecutor`, `multiprocessing` | Search across all of `src/` | None (`0` occurrences) | N/A | Absent from codebase |

---

## 4. Audit of Final Deterministic Tests (`test_shutdown_race_and_resource_lifetime.py`)

Inspected all 10 tests in [`tests/test_link_manager/test_shutdown_race_and_resource_lifetime.py`](tests/test_link_manager/test_shutdown_race_and_resource_lifetime.py) (`L1–428`):

| # | Test Function | Exact Behavior Exercised | Sync Mechanism | Expected Invariant | Actual Assertion(s) | Determinism |
|---|---|---|---|---|---|---|
| 1 | `test_registration_immediately_before_shutdown_begins` (`L42–69`) | Registers & starts `FastWorker` via `register_and_start()`, then immediately calls `drain_workers(timeout_ms=1000)` | `RLock` + `worker.wait()` inside `drain_workers` | Worker cancels cooperatively, finishes, and clears active count | `clean is True`, `get_active_count() == 0`, `worker.isFinished() is True` | Synchronous flow; relies on `1000ms` > `50ms` worker exit |
| 2 | `test_shutdown_begins_between_registration_and_worker_start` (`L71–95`) | Calls legacy `register_before_start(worker)`, calls `begin_shutdown()`, then calls `register_and_start(worker)` and `drain_workers(500)` | Sequential calls | Shutdown rejects subsequent `register_and_start`; unstarted worker pruned cleanly | `pytest.raises(RuntimeError)`, `drain_workers(500) is True`, `get_active_count() == 0` | **Gap:** Tests `register_and_start` rejection after `register_before_start`, not preventing direct `worker.start()` if legacy `register_before_start` was used |
| 3 | `test_concurrent_registration_and_shutdown_attempts` (`L97–139`) | Races `reg_thread` calling `register_and_start(worker)` vs `shutdown_thread` calling `begin_shutdown()` | `threading.Barrier(2)` | Deterministic mutual exclusion: either rejected (`worker not in _ACTIVE_WORKERS`) or tracked & drained | Checks `is_shutting_down() is True` + outcome-specific assertions | Deterministic synchronization via `Barrier(2)` (exercises one winning interleaving per run) |
| 4 | `test_worker_start_failure_cleans_up_tracking` (`L141–160`) | Subclass overrides `start()` to raise `RuntimeError`, calls `register_and_start(worker)` | Exception unwind under `_LOCK` | Failed start unregisters worker cleanly so shutdown does not hang | `pytest.raises(RuntimeError)`, `worker not in _ACTIVE_WORKERS`, `get_active_count() == 0`, `drain_workers(200) is True` | Deterministic |
| 5 | `test_worker_completion_database_cleanup_before_finished_signal` (`L166–214`) | Synthetic `DbWorker` runs `with db.transaction() as conn: CREATE/INSERT`; `finished` slot executes main-thread `db.transaction()` | Qt signal + `threading.Event` + `qapp.processEvents()` loop | DB transaction commits & closes before `finished` runs | `isFinished() is True`, `row[0] == "persisted"`, main-thread `INSERT` succeeds | Partial: synthetic `QThread` (not `OpeningWorker`/`AnalyticsCoordinatorWorker`), infers cleanup via WAL `transaction()` rather than verifying zero open connections directly |
| 6 | `test_worker_exception_database_cleanup_and_rollback` (`L216–265`) | Synthetic `FailingDbWorker` inserts row and raises `ValueError` inside `db.transaction()`, catching inside `run()`; `finished` checks table | Qt signal + `threading.Event` + `qapp.processEvents()` loop | Failed transaction rolls back and closes handle before `finished` | `isFinished() is True`, `COUNT(*) == 0`, recovery `INSERT` succeeds | Partial: synthetic `QThread` (not real worker); tests `TrackingDatabase.transaction()` rollback |
| 7 | `test_reaper_removal_only_after_actual_worker_completion` (`L267–307`) | Blocks `ControlledWorker` on `proceed_event`, calls `mark_abandoned()`, releases event, waits & pumps events | `threading.Event` + `worker.wait(2000)` + `qapp.processEvents()` loop | Retained in `_ACTIVE_WORKERS`/`_ABANDONED_WORKERS` until `isFinished()` becomes `True` | `isFinished() is False` / `has_active_workers() is True` / `get_abandoned_count() == 1` while blocked; cleared after `wait()` + `processEvents()` | Uses `time.sleep(0.05)` after start; does not also test `drain_workers`/`wait_for_all_workers` premature-removal guard while active |
| 8 | `test_process_preservation_wait_exits_after_all_workers_finish` (`L313–333`) | Starts `ShortLivedWorker` sleeping `0.1s`; calls `wait_for_all_workers(poll_interval_ms=20, timeout_ms=3000)` | `time.sleep` poll loop inside `wait_for_all_workers` | Preservation wait exits cleanly once worker completes | `completed is True`, `elapsed < 2.0`, `get_active_count() == 0` | Timing-dependent (`sleep(0.1)` vs `elapsed < 2.0`) |
| 9 | `test_process_preservation_wait_retains_lock_while_worker_active` (`L335–379`) | Runs `SlowWorker` (`~1.0s`), waits `150ms` (`completed is False`), acquires fresh `InstanceLock` **afterward**, and manually writes `if all_clean: lock.release()` | `time.sleep` (`1.0s` vs `150ms` timeout) | Supposed to prove instance lock remains held while worker active | `completed is False`, local `lock.is_locked()[0] is True`, `second_lock.acquire() is False` | **SIMULATED:** Explicitly marked `# Simulate run_app shutdown evaluation:`; never runs `run_app()`! |
| 10 | `test_second_process_unable_to_acquire_lock_until_safe_release` (`L381–428`) | Spawns `subprocess_lock_helper.py run_worker_with_preservation` (`1.2s` worker); parent tests `lock_b.acquire() is False` during work, waits for exit 0, then tests `lock_b.acquire() is True` | File markers (`ready_file`, `running_file`, `finished_file`) + OS `InstanceLock` | Independent process blocked until worker finishes & lock released cleanly | `lock_b.acquire() is False` while running; `p_a.returncode == 0`; `finished_file.exists()`; `lock_b.acquire() is True` after exit | Timing-dependent (`1.2s` window vs `lock_b` probe); helper duplicates `run_app()` shutdown steps rather than calling `run_app()` |

### Coverage Matrix Against Required Prompt Scenarios

| Required Scenario (Prompt §4) | Status in `test_shutdown_race_and_resource_lifetime.py` | Assessment |
|---|---|---|
| Registration immediately before shutdown | Covered (Test 1) | Passes (`register_and_start` -> `drain_workers`) |
| Shutdown between registration and worker start | Partial (Test 2) | Tests legacy `register_before_start` + `register_and_start` rejection; `register_and_start` eliminates gap in production |
| Concurrent registration and shutdown | Covered (Test 3) | Uses `threading.Barrier(2)` |
| Worker start failure after registration | Covered (Test 4) | Deterministic exception-cleanup proof |
| Normal completion with DB cleanup | Partial (Test 5) | Uses synthetic `QThread` + WAL `transaction()` rather than proving handle count or real production worker |
| Exception with DB cleanup | Partial (Test 6) | Uses synthetic `QThread` + rollback assertion |
| **Cancellation with DB cleanup** | **MISSING** | No test in this file cancels a worker mid-DB-work (`OpeningWorker` or `AnalyticsCoordinatorWorker`); only `test_analytics_models.py` (`T-17/T-18`) covers `AnalyticsService` cancellation cleanup |
| Reaper removal only after true completion | Covered (Test 7) | Proves retention via `proceed_event` until `isFinished()` |
| Preservation wait exits after workers finish | Covered (Test 8) | Proves `wait_for_all_workers()` returns promptly after finish |
| **Instance lock remains held while a worker is active** | **MERELY SIMULATED** | Test 9 manually branches `if all_clean: lock.release()` instead of testing `run_app()` |
| Independent second process remains blocked until safe release | Covered (Test 10) | Cross-process OS `.oslock` test via `subprocess_lock_helper.py` |

---

## 5. Complete Regression Evidence & Reconciliation

### 5.1 Test Inventory Reconciliation (`637` Tests Across `35` Files)

- Collection command: `py -3.12 -m pytest --collect-only -q` -> **`637 tests collected in 1.62s`**.
- Breakdown by file groups:
  - Root `tests/test_*.py` (**9 files**, **166 tests**): Telegram scraper & backup/checkpoint/storage/security/URL-extraction tests.
  - `tests/test_link_manager/test_*.py` (**26 files**, **471 tests**): Link Manager suites (**461** existing tests + **10** new Phase 6.1.3 tests in `test_shutdown_race_and_resource_lifetime.py`).
  - **Total:** `166 + 461 + 10 = 637` tests across `9 + 26 = 35` test files (`5` non-test helper/config files under `tests/`: `__init__.py` x2, `conftest.py` x2, `subprocess_lock_helper.py`).

### 5.2 Monolithic Full-Suite Execution Attempts (Incomplete)

| Task ID | Command | Start (IST) | Last Log Progress (IST) | Stop Event (IST) | Result |
|---|---|---|---|---|---|
| `task-13074` | `py -3.12 -m pytest -q` | `2026-11-28T22:27` | `[ 67%]` (~489 dots) | Server restart | **Incomplete** |
| `task-13158` | `py -3.12 -m pytest -q` | `2026-12-01T12:50:40` | `2026-12-01T13:16:40` (464 dots: `[ 67%]` + 32) | `18:03:09` server restart | **Incomplete** |
| `task-13217` | `py -3.12 -m pytest -q` | `2026-12-01T18:14:04` | `2026-12-01T18:36:32` (460 dots: `[ 67%]` + 28) | `19:47:11` server restart | **Incomplete** |

**Root Cause Proven (`task-13240` & `task-13205`):** Tests in `test_runtime_hardening.py` (tests #458–#479) and preceding GUI suites construct repeated `MainWindow` widgets inside the single session-wide `QApplication` (`tests/test_link_manager/conftest.py`) and call `window.show()` on `QTableView` models populated with the ~661 KB URL archive without calling `window.close()`. Each subsequent `app.setStyleSheet(DARK_THEME_QSS)` inside `run_app()` forces Qt to re-polish every unclosed top-level window cumulatively. Verified directly in `task-13240`: `MainWindow` init escalated from `0.98s` (Iter 0) -> `38.55s` (Iter 1) -> `>60s` (Iter 2); in `task-13205`, just 10 tests in `test_runtime_hardening.py` took `538.32s` (`8.50s -> 60.74s -> 72.88s -> 168.95s -> 223.69s`), rendering single-process full runs past test #460 prohibitively slow (>90+ min).

*(Diagnostic Finding: `test_lock_released_on_startup_exception` and `test_scenario_f_startup_failure` in `test_runtime_hardening.py` invoke `run_app(argv=["test"], lock=lock)` without `db=...`, causing `TrackingDatabase()` to open `data/state/opened_links.sqlite3` to verify schema/abandoned sessions; all 5 baselines remained byte-identical afterward.)*

### 5.3 Completed Suite & Partitioned Full-Coverage Runs (Dec 1, 2026)

| Run Scope | Exact Command | Start -> End (IST) | Pytest Duration | Collected / Executed | Passed | Failed | Skipped / Errored | Exit Code |
|---|---|---|---|---:|---:|---:|---:|---:|
| **Focused Phase 6.1.3** | `py -3.12 -m pytest tests/test_link_manager/test_shutdown_race_and_resource_lifetime.py -v` | `20:18:49 -> 20:19:05` | `3.94s` | `10 / 10` | `10` | `0` | `0 / 0` | **`0`** |
| **Partition 1 (33 files)** (`task-13251`) | `py -3.12 -m pytest tests/ --ignore=tests/test_link_manager/test_runtime_hardening.py --ignore=tests/test_link_manager/test_runtime_safety_verification.py -q` | `19:53:27 -> 19:56:00` | `143.81s (0:02:23)` | `594 / 594` | `594` | `0` | `0 / 0` | **`0`** |
| **Partition 2 (`test_runtime_safety_verification.py`)** (`task-13256`) | `py -3.12 -m pytest tests/test_link_manager/test_runtime_safety_verification.py -q` | `19:56:13 -> 20:01:06` | `285.50s (0:04:45)` | `21 / 21` | `20` | **`1`** | `0 / 0` | **`1`** |
| **Partition 3 (`test_runtime_hardening.py`)** (`task-13261`) | `py -3.12 -m pytest tests/test_link_manager/test_runtime_hardening.py -q` | `20:01:19 -> 20:18:35` | `1028.66s (0:17:08)` | `22 / 22` | `22` | `0` | `0 / 0` | **`0`** |
| **Partitioned Total (All 35 Files)** | Sum of Partitions 1 + 2 + 3 | `19:53:27 -> 20:18:35` | `1457.97s` active test time | **`637 / 637`** | **`636`** | **`1`** | **`0 / 0`** | `N/A` (Partition 2 exited `1`) |

### 5.4 Complete Failure Traceback & Root Cause (`task-13256`)

```text
================================== FAILURES ===================================
__ TestSubprocessLockAtomicity.test_subprocess_simultaneous_acquisition_race __

self = <tests.test_link_manager.test_runtime_safety_verification.TestSubprocessLockAtomicity object at 0x000001AB9F459670>
tmp_path = WindowsPath('%TEMP%/pytest-of-<USER>/pytest-34/test_subprocess_simultaneous_a0')

    def test_subprocess_simultaneous_acquisition_race(self, tmp_path: Path):
        lock_file = tmp_path / "race.lock"
        sync_file = tmp_path / "start_race.trigger"

        # Spawn 4 concurrent subprocesses waiting on sync_file
        procs = []
        for _ in range(4):
            p = subprocess.Popen(
                [sys.executable, str(HELPER_SCRIPT), "sync_race", str(lock_file), str(sync_file)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            procs.append(p)

        # Release all 4 processes at the exact same moment
        sync_file.write_text("GO", encoding="utf-8")

        results = []
        for p in procs:
            out, _ = p.communicate(timeout=10)
            results.append((p.returncode, out.strip()))

        success_count = sum(1 for code, _ in results if code == 0)
        failure_count = sum(1 for code, _ in results if code == 1)

>       assert success_count == 1, f"Exactly one process must acquire lock; got {success_count} successes: {results}"
E       AssertionError: Exactly one process must acquire lock; got 2 successes: [(0, 'ACQUIRED 26432'), (0, 'ACQUIRED 28044'), (1, 'FAILED'), (1, 'FAILED')]
E       assert 2 == 1

tests\test_link_manager\test_runtime_safety_verification.py:162: AssertionError
```

**Root Cause Verified:** In `tests/test_link_manager/subprocess_lock_helper.py:84–98`, the `sync_race` command sleeps only **`0.2` seconds** after acquiring the lock and then immediately calls `lock.release()` and exits. The parent test (`test_runtime_safety_verification.py:152`) writes `start_race.trigger` immediately after `Popen` without waiting for all 4 subprocesses to complete Python/module initialization (`subprocess_lock_helper.py` imports `analytics_models` and `PySide6`). Independent timestamped reproduction against `subprocess_lock_helper.py` showed:
- `Spawned 4 procs at +0.743s`
- `Proc 0 exited at +0.800s code=1 out='FAILED'`
- `Proc 1 exited at +1.159s code=0 out='ACQUIRED 9320'`
- `Proc 2 exited at +1.160s code=1 out='FAILED'`
- `Proc 3 exited at +1.535s code=0 out='ACQUIRED 15516'`

`Proc 1` released the lock and exited completely (`+1.159s`) **before** `Proc 3` acquired it (`~+1.335s`) and exited (`+1.535s`). Thus two processes never held the lock simultaneously; the test's `0.2s` hold window is simply shorter than the variance in cold Python/PySide6 subprocess startup times.

---

## 6. Final Verdict & Required Remediation to Reach `PASS`

**Verdict:** **`INCOMPLETE`**

All five protected production baselines are 100% intact (`MATCH`), all relevant production workers (`OpeningWorker`, `AnalyticsCoordinatorWorker`) are registered atomically via `AbandonedWorkerReaper.register_and_start()`, all SQLite connections close inside `finally:` blocks prior to `run()` returning, and process preservation (`wait_for_all_workers()`) holds the kernel lock until completion without busy-spinning or forced thread termination.

Phase 6.1.3 remains **INCOMPLETE** until the following evidence gaps are resolved:
1. Add a real test in `test_shutdown_race_and_resource_lifetime.py` covering **cancellation with DB cleanup** (proving rollback and connection closure during cooperative cancellation of an active DB worker).
2. Replace the simulated lock check in `test_process_preservation_wait_retains_lock_while_worker_active` with a real `run_app()` execution proving lock retention while a worker remains active, and strengthen Tests 5–6 to verify `OpeningWorker` / `AnalyticsCoordinatorWorker` connection closure directly.
3. Fix the cold-start `0.2s` hold-window timing bug in `test_subprocess_simultaneous_acquisition_race` (Phase 6.1.1 test helper) and ensure `test_runtime_hardening.py` tests close `MainWindow` widgets / isolate `db` paths cleanly so the monolithic `py -3.12 -m pytest -q` full suite runs to completion with exit code `0`.
4. Re-verify `BatchManager.start_batch` / `AnalyticsCoordinator._dispatch_worker` pre-assignment ordering and consider deprecating/privatizing legacy `register_before_start()` so no unstarted-worker discard hazard can arise.
