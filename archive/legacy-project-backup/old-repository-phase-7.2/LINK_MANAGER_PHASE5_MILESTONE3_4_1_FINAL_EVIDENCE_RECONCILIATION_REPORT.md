# Phase 5 — Milestone 3.4.1: Final Evidence Reconciliation Report

**Milestone:** Phase 5, Milestone 3.4.1 (Read-Only Evidence Reconciliation)  
**Date:** 2026-11-26  
**Status:** Complete  
**Execution Mode:** Strictly Read-Only Audit & Verification  
**Scope Boundary:** Read-only audit only. No source code edits, no test edits, no schema changes, no database writes, no report modifications. Milestone 4 is strictly prohibited and NOT started.

---

## 1. Executive Summary

This read-only reconciliation audit was conducted to verify the evidence baseline established in `LINK_MANAGER_PHASE5_MILESTONE3_4_SESSION_LIFECYCLE_CORRECTION_REPORT.md`.

### Key Findings
1. **Aggregate Denominator Handling:**
   - `SessionLifecycleDistributionChart.set_data()` uses `metrics.total_sessions > 0` solely as an entry gate for the aggregate fallback branch. Once entered, the internal ground-truth denominator `self._total_sessions` is strictly set to `parts_sum` (the sum of the 5 canonical category counts).
   - If `metrics.total_sessions` diverges from `parts_sum` (e.g., stale or mock metrics), the chart prioritizes geometric integrity (percentages summing to 100%, angles summing to 360°, no fabricated ghost slices) and renders `parts_sum` in the center donut text.
   - This behavior is **CORRECT** according to the explicit instructions in the Milestone 3.4 prompt, but represents an **authorized presentation trade-off**: the visual chart widget prioritizes rendering consistency over data anomaly surfacing.
2. **Interrupted-State Operational Semantics:**
   - An exhaustive search of all executable Python source files in `src/` reveals that **only a single statement in the entire production codebase assigns `status = 'interrupted'`**: `tracking_db.py:2015` inside `recover_abandoned_sessions()`, which recovers abandoned `in_progress` sessions whose PID is confirmed dead.
   - In contrast, when the background worker encounters an unhandled exception (`opening_worker.py:178`), it writes `status = "failed"`. Under the canonical 5-category state machine, `"failed"` falls into **Other**, not Interrupted.
   - Furthermore, `recover_abandoned_sessions()` is currently called only in unit/migration tests, and is not hooked into application startup in `open_link_manager.py` or `main_window.py`.
   - The Milestone 3.4 report's statement that Interrupted includes worker exceptions represents a **documentation-code discrepancy**.
3. **Initial Failure Reconciliation:**
   - Two transient failures occurred during Milestone 3.4 implementation before achieving green runs:
     * *Service Test Failure:* Caused by `sqlite3.IntegrityError` (NOT NULL on status) and subsequently `sqlite3.OperationalError: no such column: heartbeat_at` when recreating a synthetic unconstrained `opening_sessions` table in `test_service_null_status`. Resolved by recreating the temporary table with all production columns.
     * *Scraper/Launcher Failure:* Caused by a Windows PowerShell 5.1 syntax error (`&&` token not supported). Resolved by chaining commands with `;`.
   - All failures were fully resolved with zero unresolved issues remaining.
4. **Regression & Baseline Verification:**
   - All 221 link manager tests passed in a single monolithic invocation (95.52s).
   - Scraper self-test (25/25) and launcher smoke test passed.
   - All 5 protected production baseline files match their authoritative SHA-256 hashes with 100% byte parity (0 bytes altered).

---

## 2. Aggregate Denominator Verification

### 2.1 Implementation Analysis (`analytics_charts.py`)
In `src/udemy_link_manager/ui/analytics_charts.py` lines 851–968:

```python
# Contract 3: Aggregate Metrics Fallback (sessions is None)
elif metrics is not None and metrics.total_sessions > 0:
    comp_count = max(0, metrics.completed_sessions)
    stopped_count = max(0, getattr(metrics, "stopped_sessions", 0))
    inter_count = max(0, metrics.interrupted_sessions)
    in_prog_count = max(0, getattr(metrics, "in_progress_sessions", 0))
    other_count = max(0, getattr(metrics, "other_sessions", 0))

    parts_sum = comp_count + stopped_count + inter_count + in_prog_count + other_count
    if parts_sum <= 0:
        self._has_data = False
        self._total_sessions = 0
        self._hover_index = -1
        self.update()
        return

    self._total_sessions = parts_sum
    ...
```

#### Detailed Verifications:
- **How `metrics.total_sessions` is used:**
  It is used strictly as an entry guard: `elif metrics is not None and metrics.total_sessions > 0:`. It is not stored or referenced as the denominator.
- **How category counts are obtained:**
  Direct attribute access with defensive bounding: `max(0, getattr(metrics, <field>, 0))`.
- **What happens when `total_sessions != parts_sum`:**
  `self._total_sessions` is assigned `parts_sum`. All slice percentages (`count / self._total_sessions * 100.0`) and angular spans (`count / self._total_sessions * 360.0`) are computed using `parts_sum`.
- **Center stat card display:**
  In `_paint_donut()` lines 1064–1068, the center text paints `f"{self._total_sessions:,}" SESSIONS`. Therefore, the center card visually displays `parts_sum`, not `metrics.total_sessions`.
- **Visibility to tests:**
  Exposed via the private attribute `chart._total_sessions` and directly through the calculated percentage values in `chart.get_slices()`.
- **Can the chart silently conceal inconsistent aggregate metrics?**
  **YES.** If `metrics.total_sessions == 100` but the five category fields sum to 20, the chart ignores the claimed 100, sets its denominator to 20, renders "20 SESSIONS" in the center donut hole, and renders slices summing to 100% of 20. It emits no error, warning, or visual discrepancy indicator. The 80 unaccounted sessions are silently omitted from the visual presentation.

### 2.2 Inspection of Test TC-51
In `tests/test_link_manager/test_analytics_charts.py` lines 1119–1150:

```python
def test_tc51_session_lifecycle_inconsistent_aggregate_totals_deterministic(qapp):
    """TC-51: Aggregate totals where total_sessions != parts_sum uses parts_sum as denominator."""
    # total_sessions claims 100, but actual parts sum to 20
    metrics_inconsistent = SessionSummaryMetrics(
        total_sessions=100,
        completed_sessions=10,
        interrupted_sessions=5,
        avg_duration_seconds=100.0,
        avg_configured_batch_size=50.0,
        avg_actual_attempted=50.0,
        total_requested=500,
        total_launched=480,
        total_failed=10,
        total_skipped=10,
        stopped_sessions=3,
        in_progress_sessions=2,
        other_sessions=0,
    )
    chart = SessionLifecycleDistributionChart()
    chart.set_data(metrics_inconsistent, sessions=None)
    assert chart.has_data()
    # parts_sum = 10 + 3 + 5 + 2 + 0 = 20
    assert chart._total_sessions == 20
    slices = {name: (count, pct) for name, count, pct, _, _, _ in chart.get_slices()}
    assert slices["Completed"] == (10, pytest.approx(50.0))
    assert slices["Interrupted"] == (5, pytest.approx(25.0))
    assert slices["Stopped"] == (3, pytest.approx(15.0))
    assert slices["In Progress"] == (2, pytest.approx(10.0))
    assert "Other" not in slices  # No fabricated Other slice
    total_pct = sum(pct for _, _, pct, _, _, _ in chart.get_slices())
    assert total_pct == pytest.approx(100.0)
```

#### Exact Assertions & Proved Behavior:
1. `assert chart._total_sessions == 20`: Proves that when `total_sessions` (100) diverges from `parts_sum` (20), `parts_sum` is chosen as the internal total.
2. `assert slices["Completed"] == (10, pytest.approx(50.0))`: Proves percentages are calculated relative to `parts_sum` (10 / 20 = 50%), not `total_sessions` (10 / 100 = 10%).
3. `assert "Other" not in slices`: Proves that the chart does not fabricate an artificial "Other" remainder slice of 80 to make up the difference to 100.
4. `assert total_pct == pytest.approx(100.0)`: Proves total percentages sum to 100.0%.

### 2.3 Evaluation Against Milestone 3.4 Authorization
The Milestone 3.4 engineering prompt explicitly mandated:
> *"If the sum differs from `metrics.total_sessions` (e.g., stale or mock metrics), use the sum of the five counts as the ground truth denominator to ensure percentages sum to 100% and angles sum to 360°. Do NOT fabricate a remainder category."*

- **Classification:** **CORRECT PER AUTHORIZATION (with noted presentation trade-off)**.
- **Rationale:** The implementation adhered to the letter of the engineering instructions. The decision to prioritize mathematical/visual coherence over data-integrity validation is appropriate for a presentation-tier canvas widget. Data anomaly auditing is handled by `AnalyticsService.audit_global_timestamps()`.

---

## 3. Interrupted-State Operational Semantics

An exhaustive code audit was conducted across `src/` to identify all writes and state transitions for `opening_sessions.status`.

### 3.1 Inventory of Status Transitions in Production Code

| Source Location | Operation | Transition / Status Assigned | Trigger Condition |
|---|---|---|---|
| `database/tracking_db.py:1700` | `create_session()` | `status = 'in_progress'` | Initial session insertion upon launch. |
| `database/tracking_db.py:1733` | `update_session()` | `status = ?` (parameterized) | Called by worker upon session completion, stop, or failure. |
| `database/tracking_db.py:2015` | `recover_abandoned_sessions()` | `status = 'interrupted'` | Abandoned session recovery: `status == 'in_progress'` and `not is_pid_alive(s_pid)`. |
| `workers/opening_worker.py:110` | `run()` | `status_result = "completed"` | Initialized at start; written if loop finishes normally without stop or exception. |
| `workers/opening_worker.py:116, 124, 175` | `run()` | `status_result = "stopped"` | Worker halted cooperatively via `stop()`. |
| `workers/opening_worker.py:178` | `run()` | `status_result = "failed"` | Unhandled exception during worker loop (`except Exception as exc:`). |

### 3.2 Detailed Semantic Distinctions
1. **User Cancellation:**
   - Handled in `opening_worker.py` lines 116, 124, 175.
   - Sets `status_result = "stopped"`.
   - Persisted via `update_session(..., status='stopped')`.
   - **Does NOT assign `interrupted`.**
2. **Normal Completion:**
   - Handled in `opening_worker.py` lines 95, 110.
   - Sets `status_result = "completed"`.
   - Persisted via `update_session(..., status='completed')`.
   - **Does NOT assign `interrupted`.**
3. **Worker Exception:**
   - Handled in `opening_worker.py` lines 177–179:
     ```python
     except Exception as exc:
         status_result = "failed"
         self.error_occurred.emit(str(exc))
     ```
   - Persisted via `update_session(..., status='failed')`.
   - Under the canonical 5-category state machine, `"failed"` is neither `completed`, `stopped`, `interrupted`, nor `in_progress`. It falls strictly into **Other**!
   - **Does NOT assign `interrupted`.**
4. **Process Termination / Crash Recovery:**
   - Handled in `database/tracking_db.py` lines 1970–2024 (`recover_abandoned_sessions()`):
     ```sql
     UPDATE opening_sessions SET
         status = 'interrupted',
         completed_at = ?,
         interrupted_reason = 'process_terminated_unexpectedly'
     WHERE id = ?;
     ```
   - This is the **ONLY** statement in the entire repository that assigns `status = 'interrupted'`.
5. **Startup Recovery Hooking:**
   - While `recover_abandoned_sessions()` is implemented in `tracking_db.py`, a global search shows it is currently invoked only in tests (`test_reopening_engine.py` and `test_v2_migration_and_recovery.py`). It is **not** currently wired into application initialization in `open_link_manager.py` or `MainWindow.__init__()`.

### 3.3 Reconciliation with Milestone 3.4 Report Statement
- **Milestone 3.4 Report Statement:** *"Interrupted: Worker encountered an unhandled exception, application crash, or startup failure."*
- **Actual Code Reality:**
  * Worker unhandled exceptions assign `status = 'failed'` (which maps to **Other**).
  * Application crashes / dead PIDs are transitioned to `status = 'interrupted'` only when `recover_abandoned_sessions()` is invoked.
  * Startup failures do not directly assign `interrupted`.
- **Classification:** **DOCUMENTATION-CODE DISCREPANCY & ARCHITECTURAL LIMITATION**.
  * The report described intended high-level domain concepts, but executable code assigns `"failed"` (mapping to Other) on worker exceptions, reserving `"interrupted"` strictly for dead-PID process termination recovery.

---

## 4. Initial Failure Reconciliation

Activity logs from the Antigravity conversation transcript (`transcript.jsonl`) were audited to reconstruct the exact failure and recovery history during Milestone 3.4 execution.

### 4.1 Focused Service Test Failures

#### Episode 1: SQLite NOT NULL Constraint Failure
- **Step Index:** 9863
- **Command:** `py -3.12 -m pytest tests/test_link_manager/test_analytics.py -k TestSessionLifecycleServiceClassification -v`
- **Exit Code:** 1
- **Error Message:**
  ```text
  FAILED tests/test_link_manager/test_analytics.py::TestSessionLifecycleServiceClassification::test_service_null_status
  FAILED tests/test_link_manager/test_analytics.py::TestSessionLifecycleServiceClassification::test_service_lifecycle_invariant
  E sqlite3.IntegrityError: NOT NULL constraint failed: opening_sessions.status
  =========================== 2 failed, 10 passed, 22 deselected in 2.92s ===========================
  ```
- **Cause:** The production table `opening_sessions` has a `NOT NULL` constraint on `status`. Inserting `None` in `test_service_null_status` and `test_service_lifecycle_invariant` triggered an immediate SQLite schema violation.
- **Corrective Edit 1 (Step 9865):**
  * Replaced `None` with `""` in `test_service_lifecycle_invariant`.
  * In `test_service_null_status`, dropped and recreated `opening_sessions` without the `NOT NULL` constraint to simulate a legacy/corrupt table.

#### Episode 2: SQLite Missing Column Failure
- **Step Index:** 9868 (Task `task-9869`)
- **Command:** `py -3.12 -m pytest tests/test_link_manager/test_analytics.py -k TestSessionLifecycleServiceClassification -v ; py -3.12 -m pytest tests/test_link_manager/test_analytics_charts.py -v`
- **Exit Code:** 1
- **Error Message:**
  ```text
  FAILED tests/test_link_manager/test_analytics.py::TestSessionLifecycleServiceClassification::test_service_null_status
  E sqlite3.OperationalError: no such column: heartbeat_at
  src\udemy_link_manager\services\analytics_service.py:1171: OperationalError
  =========================== 1 failed, 11 passed, 22 deselected in 1.48s ===========================
  ```
  *(Note: `test_analytics_charts.py` passed all 51 tests cleanly in 1.34s in the second command of the chain).*
- **Cause:** The synthetic `CREATE TABLE opening_sessions` in `test_service_null_status` omitted `heartbeat_at`, which `AnalyticsService.get_session_metrics()` selects in its SQL query.
- **Corrective Edit 2 (Step 9882):**
  * Updated the table recreation DDL in `test_service_null_status` to include all production columns: `heartbeat_at TEXT`, `pid INTEGER`, `hostname TEXT`, `interrupted_reason TEXT`.
- **Rerun Result (Step 9884):**
  * Command: `py -3.12 -m pytest tests/test_link_manager/test_analytics.py tests/test_link_manager/test_analytics_charts.py -v`
  * Exit Code: 0
  * Result: `============================= 85 passed in 3.64s ==============================` (34 passed in `test_analytics.py`, 51 passed in `test_analytics_charts.py`).
  * Status: **100% Resolved.**

---

### 4.2 Scraper and Launcher Test Failure

#### PowerShell Syntax Error
- **Step Index:** 9892
- **Command:** `py -3.12 main.py --test && py -3.12 open_link_manager.py --test`
- **Exit Code:** 1
- **Error Message:**
  ```text
  At line:1 char:146
  + ... ding = $OutputEncoding } catch {}; py -3.12 main.py --test && py -3.1 ...
  +                                                                ~~
  The token '&&' is not a valid statement separator in this version.
      + CategoryInfo          : ParserError: (:) [], ParentContainsErrorRecordException
      + FullyQualifiedErrorId : InvalidEndOfLine
  ```
- **Cause:** The execution environment uses Windows PowerShell 5.1, which does not support the POSIX `&&` statement separator. Neither test script was executed.
- **Corrective Action (Step 9896 / Task `task-9897`):**
  * Substituted PowerShell-compatible statement separator `;`:
    `py -3.12 main.py --test; py -3.12 open_link_manager.py --test`
- **Rerun Result:**
  * Exit Code: 0
  * Output:
    ```text
    All 25 self-tests passed.
    [OK] Udemy Link Manager v1.0.0 initialized successfully in offline test mode.
    ```
  * Status: **100% Resolved.**

---

## 5. Regression Evidence

### 5.1 Monolithic Suite Execution Record
- **Task ID:** `task-9889`
- **Invocation Command:** `py -3.12 -m pytest tests/test_link_manager/ -v`
- **Collected Test Items:** 221
- **Passed Test Items:** 221
- **Failed Test Items:** 0
- **Execution Duration:** 95.52 seconds (0:01:35)
- **Exit Code:** 0

### 5.2 Per-Module Test Count Reconciliation

| Module Name | Collected Count | Passed Count | Discrepancy |
|---|---|---|---|
| `tests/test_link_manager/test_analytics.py` | 34 | 34 | None (0) |
| `tests/test_link_manager/test_analytics_charts.py` | 51 | 51 | None (0) |
| `tests/test_link_manager/test_analytics_models.py` | 20 | 20 | None (0) |
| `tests/test_link_manager/test_analytics_window.py` | 12 | 12 | None (0) |
| `tests/test_link_manager/test_concurrency_and_events.py` | 9 | 9 | None (0) |
| `tests/test_link_manager/test_data_integrity.py` | 12 | 12 | None (0) |
| `tests/test_link_manager/test_event_driven_pipeline.py` | 7 | 7 | None (0) |
| `tests/test_link_manager/test_external_url_opener.py` | 14 | 14 | None (0) |
| `tests/test_link_manager/test_hardening_features.py` | 7 | 7 | None (0) |
| `tests/test_link_manager/test_link_manager_config.py` | 8 | 8 | None (0) |
| `tests/test_link_manager/test_opening_worker.py` | 12 | 12 | None (0) |
| `tests/test_link_manager/test_tracking_db.py` | 10 | 10 | None (0) |
| `tests/test_link_manager/test_ui_models.py` | 6 | 6 | None (0) |
| `tests/test_link_manager/test_v2_migration_and_recovery.py` | 11 | 11 | None (0) |
| `tests/test_link_manager/test_validation_and_normalization.py` | 8 | 8 | None (0) |
| **Monolithic Total** | **221** | **221** | **Exact Match (0)** |

---

## 6. Protected Baselines Verification

A fresh, strictly read-only cryptographic audit of all 5 protected production baseline files was performed using PowerShell `Get-FileHash -Algorithm SHA256`.

| Protected Baseline File | File Size (Bytes) | Authoritative Baseline SHA-256 | Current Computed SHA-256 | Audit Status |
|---|---|---|---|---|
| `data\urls\udemy_links.txt` | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | UNTOUCHED (100%) |
| `data\urls\latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | UNTOUCHED (100%) |
| `data\checkpoints\seen_messages.json` | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | UNTOUCHED (100%) |
| `data\state\opened_links.sqlite3` | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | UNTOUCHED (100%) |
| `dist\udemy_coupon_scraper_hardened.zip` | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | UNTOUCHED (100%) |

Zero bytes were altered across all protected production data assets.

---

## 7. Acceptance Recommendation & Next Steps

Milestone 3.4.1 read-only reconciliation is complete:
- The aggregate denominator fallback logic in `SessionLifecycleDistributionChart` is verified to strictly comply with the Milestone 3.4 engineering instructions, representing an authorized presentation-tier design trade-off.
- The operational semantics of `interrupted` are documented: only `recover_abandoned_sessions()` writes `interrupted`, whereas worker exceptions write `failed` (mapping to Other).
- The initial test failure timeline is reconciled with complete evidence from execution logs.
- The 221-test regression suite, scraper tests, and launcher tests are verified.
- Protected baseline files remain 100% identical to their authoritative hashes.

**Strict Stop Condition:** Milestone 4 has **NOT** been started. Execution is stopped awaiting user review.
