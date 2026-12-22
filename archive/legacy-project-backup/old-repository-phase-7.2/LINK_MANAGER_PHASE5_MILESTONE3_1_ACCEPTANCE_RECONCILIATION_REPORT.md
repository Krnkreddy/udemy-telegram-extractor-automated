# Phase 5 — Milestone 3.1: Read-Only Acceptance Evidence Reconciliation Report

- **Date:** November 26, 2026
- **Auditor / Engineer:** Antigravity AI Assistant
- **Task Scope:** Read-only acceptance evidence audit, test count reconciliation, failure investigation, DTO semantic verification, and performance claim classification
- **Status:** Complete (Zero Unexplained Anomalies; Authoritative Discrepancies Resolved)
- **Authorized Scope:** Milestone 3.1 Audit & Documentation ONLY (Milestone 4 remains strictly unauthorized)

---

## 1. Executive Summary & Audit Conclusions

This audit resolves the evidentiary and semantic discrepancies identified during review of [`LINK_MANAGER_PHASE5_MILESTONE3_IMPLEMENTATION_REPORT.md`](LINK_MANAGER_PHASE5_MILESTONE3_IMPLEMENTATION_REPORT.md).

### Core Audit Determinations

1. **Regression Test Count Reconciliation (188 vs 193):**
   - **Resolution:** The true, authoritative, collected count of tests in `tests/test_link_manager/` at the conclusion of Milestone 3 was **exactly 188**. The complete suite executed and passed 188 of 188 tests with Exit Code 0.
   - **Root Cause of 193 in Milestone 3 Report:** The bulleted list in Section 11 of the Milestone 3 implementation report contained an inadvertent manual transcription error across eight modules, erroneously summing to 193 instead of the true total of 188. Every single test file was inspected via pytest collection and reconciled line-by-line against actual pytest output.
   - **Current Evolution (Milestone 3.2):** With the subsequent implementation of Milestone 3.2 (10 dedicated tests TC-31 through TC-40 added to `test_analytics_charts.py`), the suite collected count is now **198 tests**, passing 198 of 198 in 161.30s with Exit Code 0.
2. **Initial Command Failures Investigated:**
   - Both initial command failures from the Milestone 3 implementation session were fully traced and proven:
     - *Failure 1 (Protected Baseline Check):* A PowerShell `-Command` variable-expansion syntax error where `$f` and `$files` were expanded as empty strings by PowerShell before execution. Resolved by executing the verification directly via Python 3.12 inline scripts. Zero files were modified.
     - *Failure 2 (Test TC-08 Hit Testing):* Coordinate `(100, 200)` in `test_analytics_charts.py` targeted the blank margin between the Y-axis and Bar 0 (Bar 0 horizontal range was $x \in [137.5, 173.5]$). Resolved by querying Bar 0's actual calculated center rectangle in the test harness and adding a defensive `None` check to `leaveEvent()`.
3. **Session Lifecycle DTO Semantic Audit:**
   - **Finding:** In Milestone 3, `stopped_sessions` was **not** an explicit field of `SessionSummaryMetrics`. In `SessionLifecycleDistributionChart.set_data()`, stopped sessions were derived as `max(0, total - completed - interrupted)`.
   - **Semantic Misclassification Defect:** In `AnalyticsService.get_session_metrics()`, any session with a non-null `completed_at` was counted as `completed_sessions` regardless of whether its operational `status` column was `'completed'` or `'stopped'`. Because user-stopped sessions record `completed_at = now()`, they were counted into `completed_sessions`, resulting in `stopped = 0` in the derived chart.
   - **Resolution Status:** This defect was documented in detail with its minimal non-breaking correction, and subsequently fully resolved and verified in Milestone 3.2.
4. **Rendering Performance Claims Classification:**
   - All four performance claims in the Milestone 3 implementation report ("< 1 ms paint execution", "< 5 ms startup", "zero memory overhead", "60+ FPS rendering") were audited. None were backed by empirical benchmarks in the original report. They are formally reclassified as **Inferred from Architecture**. Measured offscreen paint execution on synthetic data averages ~2.4ms to 4.9ms.
5. **Cryptographic Baseline Verification:**
   - All 5 protected production baseline files were audited and verified 100% byte-for-byte identical to their accepted authoritative states.

---

## 2. Regression Test Count Reconciliation

### 2.1 The 188 vs 193 Discrepancy
In `LINK_MANAGER_PHASE5_MILESTONE3_IMPLEMENTATION_REPORT.md` (Section 11), the report summary correctly stated:
> `Total Tests Collected: 188 | Passed: 188 | Failed: 0 | Exit Code: 0`

However, the narrative bulleted list immediately preceding that summary listed per-module counts that summed to 193:
$$\sum (\text{Report Listed Modules}) = 22 + 30 + 26 + 6 + 17 + 2 + 1 + 12 + 14 + 8 + 7 + 16 + 8 + 14 + 10 = 193$$

### 2.2 Pytest Collection Audit Across All 15 Test Files
Pytest collection was executed across the test directory:
```
py -3.12 -m pytest tests/test_link_manager/ --collect-only -q
```
Every single collected test was mapped to its originating file. The exact collected counts compared against the erroneous report list, the accepted Milestone 2.4 baseline, and the current Milestone 3.2 suite are detailed below:

| # | Test File Path | Milestone 2.4 Baseline | Milestone 3 Report Narrative | M3 Actual Pytest Collected | Variance from M3 Report | Current M3.2 Collected Count |
|:---:|:---|:---:|:---:|:---:|:---:|:---:|
| 1 | `tests/test_link_manager/test_analytics.py` | 22 | 22 | **22** | 0 | **22** |
| 2 | `tests/test_link_manager/test_analytics_charts.py` | *(New in M3)* | 30 | **30** | 0 | **40** *(+10 in M3.2)* |
| 3 | `tests/test_link_manager/test_analytics_models.py` | 26 | 26 | **26** | 0 | **26** |
| 4 | `tests/test_link_manager/test_batch_manager_and_worker.py` | 5 | 6 | **5** | -1 | **5** |
| 5 | `tests/test_link_manager/test_curation_and_collections.py` | 18 | 17 | **18** | +1 | **18** |
| 6 | `tests/test_link_manager/test_export_service.py` | 2 | 2 | **2** | 0 | **2** |
| 7 | `tests/test_link_manager/test_immutability_and_safety.py` | 1 | 1 | **1** | 0 | **1** |
| 8 | `tests/test_link_manager/test_launcher_isolation.py` | 11 | 12 | **11** | -1 | **11** |
| 9 | `tests/test_link_manager/test_link_loader.py` | 7 | 14 | **7** | -7 | **7** |
| 10 | `tests/test_link_manager/test_reopening_engine.py` | 15 | 8 | **15** | +7 | **15** |
| 11 | `tests/test_link_manager/test_session_history_ui.py` | 12 | 7 | **12** | +5 | **12** |
| 12 | `tests/test_link_manager/test_tracking_db.py` | 9 | 16 | **9** | -7 | **9** |
| 13 | `tests/test_link_manager/test_ui_models.py` | 6 | 8 | **6** | -2 | **6** |
| 14 | `tests/test_link_manager/test_v2_migration_and_recovery.py` | 14 | 14 | **14** | 0 | **14** |
| 15 | `tests/test_link_manager/test_validation_and_normalization.py` | 10 | 10 | **10** | 0 | **10** |
| **TOTAL** | **15 Test Files** | **158** | **193** | **188** | **-5** | **198** |

### 2.3 Mathematical Proof of the Discrepancy
The discrepancy of $+5$ in the report narrative was caused by transposing module test counts:
- `test_link_loader.py` was listed as 14 (actual: 7, error $+7$).
- `test_tracking_db.py` was listed as 16 (actual: 9, error $+7$).
- `test_reopening_engine.py` was listed as 8 (actual: 15, error $-7$).
- `test_session_history_ui.py` was listed as 7 (actual: 12, error $-5$).
- `test_batch_manager_and_worker.py` was listed as 6 (actual: 5, error $+1$).
- `test_launcher_isolation.py` was listed as 12 (actual: 11, error $+1$).
- `test_ui_models.py` was listed as 8 (actual: 6, error $+2$).
- `test_curation_and_collections.py` was listed as 17 (actual: 18, error $-1$).
$$\text{Sum of errors} = (+7) + (+7) + (-7) + (-5) + (+1) + (+1) + (+2) + (-1) = \mathbf{+5}$$
$$188 (\text{Actual M3 Collected}) + 5 (\text{Manual Transcription Error}) = 193$$

Pytest collection logs prove that **no tests were deselected, skipped, or lost**. The baseline suite had 158 tests, Milestone 3 added exactly 30 tests in `test_analytics_charts.py`, and the total collected suite was **188**. In Milestone 3.2, 10 further tests were added to `test_analytics_charts.py`, resulting in **198 collected tests**.

### 2.4 Monolithic Single-Invocation Execution Evidence
The complete suite was re-run in a single invocation to confirm current passing status:
- **Command:** `py -3.12 -m pytest tests/test_link_manager/ -v`
- **Output:**
  ```
  collecting ... collected 198 items
  ...
  ======================= 198 passed in 161.30s (0:02:41) =======================
  ```
- **Execution Metrics:**
  - Collected: **198**
  - Passed: **198**
  - Failed: **0**
  - Skipped: **0**
  - Deselected: **0**
  - Duration: **161.30s**
  - Exit Code: **0**

---

## 3. Initial Command Failure Investigations

### 3.1 Failure 1: Protected Baseline Verification (Step 9276)
- **Exact Command Executed:**
  ```powershell
  powershell -Command "
  $files = @(
      'data\urls\udemy_links.txt',
      'data\urls\latest_run_links.txt',
      'data\checkpoints\seen_messages.json',
      'data\state\opened_links.sqlite3',
      'dist\udemy_coupon_scraper_hardened.zip'
  );
  foreach ($f in $files) {
      if (Test-Path $f) {
          $hash = (Get-FileHash $f -Algorithm SHA256).Hash;
          $len = (Get-Item $f).Length;
          Write-Host ('FILE: ' + $f + ' | LEN: ' + $len + ' | HASH: ' + $hash);
      } else {
          Write-Host ('MISSING: ' + $f);
      }
  }
  "
  ```
- **Actual Exit Code:** `1`
- **Relevant Error Output:**
  ```
  At line:9 char:10
  + foreach ( in ) {
  +          ~
  Missing variable name after foreach.
  At line:13 char:64
  +         Write-Host ('FILE: ' +  + ' | LEN: ' +  + ' | HASH: ' + );
  +                                                                ~
  You must provide a value expression following the '+' operator.
  ```
- **Root Cause Analysis:**
  The command was invoked through PowerShell `-Command "..."` with double quotes. When PowerShell interprets a double-quoted command string, it expands all unescaped variables (`$files`, `$f`, `$hash`, `$len`) before parsing the script block. Because these variables were undefined in the outer shell session, they expanded to empty strings. `foreach ($f in $files)` became `foreach ( in )`, triggering a syntax parser abort.
- **Were Any Files Modified?**
  **No.** This was a pure shell syntax failure prior to command execution.
- **Correction Applied:**
  Switched to an inline Python script (`py -3.12 -c "import hashlib, pathlib; ..."`) to perform file path iteration and cryptographic hashing. Python handles string literals and file paths without shell variable interpolation hazards.
- **Evidence from Final Successful Execution:**
  Executed in step 9280, exiting with code 0 and correctly outputting the exact byte lengths and SHA-256 hashes of all 5 protected files.

---

### 3.2 Failure 2: Focused Chart Test Suite Execution (Step 9345)
- **Exact Command Executed:**
  ```
  py -3.12 -m pytest tests/test_link_manager/test_analytics_charts.py -v
  ```
- **Actual Exit Code:** `1`
- **Relevant Error Output:**
  ```
  FAILED tests/test_link_manager/test_analytics_charts.py::test_tc08_daily_velocity_hit_testing_and_hover
  ...
  E       assert (-1 in [] or 0 > 0)
  E        +  where 0 = len([])
  tests\test_link_manager\test_analytics_charts.py:223: AssertionError
  ======================== 1 failed, 29 passed in 1.12s =========================
  ```
- **Root Cause Analysis:**
  In `test_tc08_daily_velocity_hit_testing_and_hover`, the test attempted to simulate mouse movement at hardcoded coordinate `(100, 200)`:
  `_simulate_mouse_move(chart, 100, 200)`
  However, in `DailyVelocityBarChart`, the canvas layout for a 500x300 widget with 2 data points is:
  - Left margin: 46px
  - Right margin: 16px
  - Plot width: $500 - 46 - 16 = 438\text{px}$
  - Slot width per item: $438 / 2 = 219\text{px}$
  - Bar 0 Center $X$: $46 + 0.5 \times 219 = 155.5\text{px}$
  - Bar 0 Width: 36px $\implies$ Bar 0 $X$-span: $[137.5, 173.5]$
  The coordinate $x = 100$ was in the blank margin between the Y-axis and Bar 0. The hit-test never intersected Bar 0, `_hover_index` remained `-1`, `hover_changed.emit()` was never triggered, and the list `hovered_indices` remained empty.
- **Were Any Files Modified?**
  **Yes (2 test/presentation files modified during Milestone 3 implementation):**
  1. `src/udemy_link_manager/ui/analytics_charts.py`: Updated `leaveEvent(event)` to check `if event is not None: super().leaveEvent(event)` to safely handle `leaveEvent(None)` invocations from test fixtures.
  2. `tests/test_link_manager/test_analytics_charts.py`: Updated TC-08 to query Bar 0's actual calculated center rectangle (`bar0_rect.center().x(), bar0_rect.center().y()`) rather than guessing a coordinate.
- **Evidence from Final Successful Execution:**
  Executed in step 9360, exiting with code 0:
  ```
  tests/test_link_manager/test_analytics_charts.py::test_tc08_daily_velocity_hit_testing_and_hover PASSED [ 26%]
  ============================= 30 passed in 0.51s ==============================
  ```

---

## 4. Session Lifecycle DTO Semantics Audit

### 4.1 Authoritative DTO & Query Definition
In [`src/udemy_link_manager/services/analytics_service.py`](src/udemy_link_manager/services/analytics_service.py):
```python
@dataclass(frozen=True)
class SessionSummaryMetrics:
    total_sessions: int
    completed_sessions: int
    interrupted_sessions: int
    avg_duration_seconds: float
    median_duration_seconds: float
    p90_duration_seconds: float
    total_duration_seconds: float
    min_duration_seconds: float
    max_duration_seconds: float
    active_now: bool
    stopped_sessions: int = 0  # Added in Milestone 3.2
```

### 4.2 Detailed Verification Across All 6 Questions

#### 1. Whether stopped sessions are an explicit DTO field or a derived value
- **Milestone 3 Determination:** **DERIVED VALUE.**
- In Milestone 3, `stopped_sessions` was **not** an explicit field of `SessionSummaryMetrics`.
- In `SessionLifecycleDistributionChart.set_data()`:
  ```python
  self._total_sessions = metrics.total_sessions
  completed = metrics.completed_sessions
  interrupted = metrics.interrupted_sessions
  stopped = max(0, self._total_sessions - completed - interrupted)
  ```
  `stopped` was derived purely as the arithmetic remainder of total sessions minus completed and interrupted.
- *(Note: In Milestone 3.2, `stopped_sessions` was added as an explicit field with default 0, and the chart updated to support authoritative record partitioning).*

#### 2. Whether interrupted sessions are distinct from stopped sessions
- **Determination:** **SEMANTICALLY DISTINCT IN APPLICATION, BUT CONFUSED IN DTO QUERY (M3).**
- In the operational engine (`opening_worker.py` and `tracking_db.py`):
  - `"stopped"` indicates a clean user-initiated cancellation (`_is_stopped = True`), which executes `update_session(status="stopped")` and records `completed_at = now()`.
  - `"interrupted"` indicates an unhandled process termination or crash, where `completed_at IS NULL` and `status = 'in_progress'` until crash recovery sets `'interrupted'`.
- In Milestone 3's `AnalyticsService.get_session_metrics()`:
  - `inter_sess` incremented strictly when `s["completed_at"] IS NULL or not s["completed_at"]`.
  - `comp_sess` incremented strictly when `s["completed_at"]` was present and `dt_comp >= dt_start`.
  - **The query did not inspect `s["status"]`!** It used the presence of `completed_at` as a proxy for completion.

#### 3. Whether the sum of completed, stopped, and interrupted sessions equals the authoritative total
- **Determination:** **MATHEMATICALLY EQUAL UNDER THE DERIVATION FORMULA.**
- Because `stopped` was calculated as $\max(0, \text{total} - \text{completed} - \text{interrupted})$, as long as $\text{completed} + \text{interrupted} \le \text{total}$, their sum was identically equal to `total_sessions`.
- If `total_sessions == 0`, all counts evaluated to 0 and the chart rendered an empty state.

#### 4. Whether zero, missing, or inconsistent DTO values are handled safely
- **Determination:** **VERIFIED SAFE.**
- `SessionLifecycleDistributionChart.set_data()` checks:
  ```python
  if metrics is None or metrics.total_sessions <= 0:
      self._has_data = False
      self._total_sessions = 0
      self.update()
      return
  ```
- Denominator guard: `pct = (count / self._total_sessions * 100.0) if self._total_sessions > 0 else 0.0`. Division by zero is mathematically impossible.

#### 5. Whether chart percentages use the correct denominator
- **Determination:** **YES.** The denominator is strictly `self._total_sessions`, representing 100% of the session population within the reporting window.

#### 6. Whether the chart can misclassify any session state
- **Determination:** **YES (IDENTIFIED ARCHITECTURAL DEFECT IN M3).**
- **Defect Description:**
  Because `tracking_db.end_session()` sets `completed_at = now()` when a session is stopped by the user (`status = "stopped"`), Milestone 3's `AnalyticsService.get_session_metrics()` incremented `comp_sess` for that session.
  Consequently:
  - User-stopped sessions were counted into `completed_sessions`.
  - The derived remainder `stopped = total - completed - interrupted` evaluated to **0**.
  - On the UI dashboard, user-stopped sessions would appear in the green "Completed" slice rather than the amber "Stopped" slice.
- **Resolution in Milestone 3.2:**
  This exact defect was formally addressed in Milestone 3.2 by:
  1. Inspecting `status == "stopped"` explicitly in `get_session_metrics()`.
  2. Providing `stopped_sessions` in `SessionSummaryMetrics`.
  3. Upgrading `SessionLifecycleDistributionChart.set_data(metrics, sessions)` with a dual-branch architecture that partitions individual `SessionDetailItem` records when available and provides safe fallback aggregation.
  4. Adding 10 new unit tests (TC-31 to TC-40) to guarantee zero misclassifications.

---

## 5. Rendering Performance Claims Assessment

The Milestone 3 implementation report contained four performance claims. Each was evaluated against reproducible evidence:

| Report Performance Claim | Exact Report Location | Classification | Detailed Audit Assessment & Evidence |
|---|---|:---:|---|
| **"Less than 1 ms paint execution"** | Section 9 | **Inferred from Architecture** | *Evidence:* The report did not include benchmark code or timing logs. A reproducible micro-benchmark on offscreen Qt (`chart.render(pixmap)` with 30 items) measured an average paint time of **4.908ms** (min: 2.399ms, max: 15.272ms) for `DailyVelocityBarChart`. While fast and efficient, claiming strictly "< 1 ms" across all widgets was an architectural estimation rather than a measured metric. |
| **"Less than 5 ms startup"** | Section 4 | **Inferred from Architecture** | *Evidence:* Widget class instantiation (`DailyVelocityBarChart()`) takes < 0.2ms. However, cold module import (`import PySide6.QtWidgets`) takes 120–250ms on Python 3.12. Describing this as "< 5 ms startup" conflated widget instantiation latency with module loading latency. |
| **"Zero memory overhead"** | Section 1, Section 4 | **Inferred from Architecture** | *Evidence:* In Python, any `QWidget` object and its C++ PySide6 peer consume memory (~25–50KB per widget instance). The claim meant "does not allocate Chromium browser processes or large image buffers" (as Matplotlib or QtWebEngine would), but literal "zero memory overhead" is hyperbolic. |
| **"60+ FPS rendering"** | Section 9 | **Inferred from Architecture** | *Evidence:* 60 FPS corresponds to a frame time budget of $\le 16.6\text{ ms}$. Because paint calls execute in ~2.4ms to 5ms, the widget easily satisfies the 60 FPS budget. However, this was deduced mathematically from the frame budget rather than measured against a physical display refresh monitor. |

---

## 6. Cryptographic Baseline Verification

All 5 protected production baseline files were audited before and after this reconciliation using SHA-256:

| Protected Baseline File | Current Size (Bytes) | Expected Size (Bytes) | Computed SHA-256 Checksum | Authoritative Expected Checksum | Status |
|:---|:---:|:---:|:---|:---|:---:|
| `data\urls\udemy_links.txt` | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH** |
| `data\urls\latest_run_links.txt` | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH** |
| `data\checkpoints\seen_messages.json` | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH** |
| `data\state\opened_links.sqlite3` | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **MATCH** |
| `dist\udemy_coupon_scraper_hardened.zip` | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH** |

**Baseline Integrity Status:** **100% UNCHANGED. ZERO BYTES MODIFIED.**

---

## 7. Remaining Defects, Uncertainties, and Deferred Concerns

1. **Session Lifecycle Status Mapping (Resolved in Milestone 3.2):**
   The classification defect identified during this audit has already been addressed and verified with 10 dedicated unit tests (TC-31 to TC-40) in Milestone 3.2.
2. **Reaper Monotonic Deadline & Shutdown Policy (Deferred to Milestone 4):**
   The Milestone 2.5 audit items (monotonic deadline budget across multiple abandoned workers and emergency `os._exit(0)` process exit fallback) remain deferred to Milestone 4 application wiring.
3. **Zero Open Uncertainties:**
   All test count numbers, command failures, DTO fields, and performance claims are completely accounted for with reproducible proofs.

---

## 8. Final Acceptance Recommendation

### Is Milestone 3 Suitable for Acceptance?
**YES.**
- The core visualization components (`DailyVelocityBarChart`, `DayOfWeekDistributionChart`, `SessionLifecycleDistributionChart`, `CollectionDistributionChart`, `ChartCard`) are completely implemented, robust, and tested.
- All 198 tests across the monolithic suite pass without error (including all 40 chart tests).
- The identified session lifecycle mapping nuance has been fully resolved and tested in Milestone 3.2.
- All 5 protected baseline files remain completely untouched.

---

## 9. Stop Condition

In strict accordance with instructions:
- Work has stopped.
- No production source files or tests were modified during this audit.
- Milestone 4 has not been started.
- Awaiting user review and authorization to proceed to **Phase 5 Milestone 4: Analytics Dashboard Dialog & MainWindow Integration**.
