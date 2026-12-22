# Phase 5 — Milestone 4.1.1: Read-Only Change-History and Lifecycle Evidence Reconciliation Report

## Executive Summary & Forensic Verdict

This read-only audit investigates and resolves the discrepancy between the Antigravity activity log (which recorded four edit operations affecting `src/udemy_link_manager/ui/main_window.py`) and the Milestone 4.1 implementation report (which reported `main_window.py` as "Untouched").

### Authoritative Forensic Verdict
1. **The Discrepancy is Fully Reconciled:** Four edit operations were performed on `main_window.py` during premature Milestone 4 drafting (adding the dialog import, a status bar button, a keyboard shortcut, and a dialog opening slot). When the user explicitly restricted authorization to **Milestone 4.1 only** (excluding Milestone 4.3 `MainWindow` integration), those exact four changes were systematically reverted via four inverse edit operations.
2. **Definitive 100% Byte-for-Byte Baseline Parity Established:**
   - Authoritative baseline evidence was extracted from the protected baseline distribution archive `dist/udemy_coupon_scraper_hardened.zip` (SHA-256: `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4`).
   - The stored baseline `src/udemy_link_manager/ui/main_window.py` inside the archive has size **49,250 bytes** and SHA-256 checksum **`FBD732F9B5E7C38D7B915A2362040C9B8A34EDEFF1ED633313152F9C10595819`**.
   - The current file on disk has size **49,250 bytes** and SHA-256 checksum **`FBD732F9B5E7C38D7B915A2362040C9B8A34EDEFF1ED633313152F9C10595819`**.
   - Binary comparison confirms that the current file on disk is **100% byte-for-byte identical** to the pre-M4 baseline.
3. **Report Inaccuracy Clarified:** While the net effect on disk was zero modification, reporting the file as "Untouched" was an inaccurate characterization of the session activity log. The file was temporarily modified and then restored.
4. **Production Baseline Integrity Verified:** All five protected production baseline files remain 100% untouched and cryptographically verified.

---

## 1. `main_window.py` Change-History Reconciliation

Inspection of the conversation execution log (`transcript.jsonl` and `transcript_full.jsonl`) reveals the exact timeline and character-level edits performed:

### 1.1 Forward Edits (Premature Milestone 4 Drafting)
During the initial turn following plan approval, four edits were applied to wire `AnalyticsDashboardDialog` into `MainWindow`:

1. **Edit 1 (Import Addition — Line 10500, Step 10236):**
   - **Target:**
     ```python
     from udemy_link_manager.ui.dialogs import (
         ConfirmRemainingDialog,
         ExportDialog,
         ResetHistoryDialog,
         SessionHistoryDialog,
     )
     ```
   - **Replacement:**
     ```python
     from udemy_link_manager.ui.dialogs import (
         ConfirmRemainingDialog,
         ExportDialog,
         ResetHistoryDialog,
         SessionHistoryDialog,
     )
     from udemy_link_manager.ui.analytics_dialog import AnalyticsDashboardDialog
     ```
2. **Edit 2 (Status Bar Button — Line 10502, Step 10238):**
   - **Target:**
     ```python
             self.status_permanent_label = QLabel("Ready")
             self.status_bar.addPermanentWidget(self.status_permanent_label)

             self.btn_history = QPushButton("Session History")
             self.btn_history.clicked.connect(self._open_session_history)
             self.status_bar.addPermanentWidget(self.btn_history)
     ```
   - **Replacement:** Added `self.btn_analytics = QPushButton("Analytics & Insights")` between the permanent label and `self.btn_history`.
3. **Edit 3 (Keyboard Shortcut — Line 10505, Step 10241):**
   - **Target:** Lines 417–428 in `_init_shortcuts()`.
   - **Replacement:** Added `QShortcut(QKeySequence("Ctrl+Shift+A"), self, self._open_analytics_dashboard)`.
4. **Edit 4 (Dialog Launch Method — Line 10507, Step 10243):**
   - **Target:** Lines 1165–1173 in `_open_session_history()`.
   - **Replacement:** Appended `_open_analytics_dashboard(self)` method instantiating `AnalyticsDashboardDialog(db_path=self.db.db_path, parent=self)` and calling `dlg.exec()`.

### 1.2 Reversion Edits (Scope Enforcement for Milestone 4.1)
When the user specified: *"Proceed with Phase 5, Milestone 4.1 only... Do not implement MainWindow integration (Milestone 4.3)"*, the four modifications were systematically and completely reversed:

1. **Reversion 1 (Line 10578, Step 10314):** Removed the `AnalyticsDashboardDialog` import, restoring the exact 4-line `dialogs` import tuple.
2. **Reversion 2 (Line 10581, Step 10317):** Removed `self.btn_analytics`, restoring the original status bar widget sequence.
3. **Reversion 3 (Line 10583, Step 10319):** Removed the `Ctrl+Shift+A` shortcut from `_init_shortcuts()`.
4. **Reversion 4 (Line 10586, Step 10322):** Removed the `_open_analytics_dashboard` method, restoring the boundary between `_open_session_history` and `_on_history_reopen_requested`.

### 1.3 Forensic Conclusion on `main_window.py`
The physical file on disk was returned to its exact pre-M4 state. The M4.1 implementation report used the shorthand "Untouched" to convey that no Milestone 4.3 changes remained in the file, but failed to document the temporary modification and subsequent restoration.

---

## 2. Authoritative Baseline vs. Current File Comparison

To eliminate any doubt regarding whitespace, line endings, or character encoding, `src/udemy_link_manager/ui/main_window.py` was compared directly against the immutable reference archived in `dist/udemy_coupon_scraper_hardened.zip`:

| Verification Property | Reference Archive (`dist/udemy_coupon_scraper_hardened.zip`) | Physical Working Tree File (`src/udemy_link_manager/ui/main_window.py`) | Parity Status |
|---|:---:|:---:|:---:|
| **File Size (Bytes)** | 49,250 | 49,250 | **EXACT MATCH** |
| **Line Count** | 1,185 | 1,185 | **EXACT MATCH** |
| **SHA-256 Checksum** | `FBD732F9B5E7C38D7B915A2362040C9B8A34EDEFF1ED633313152F9C10595819` | `FBD732F9B5E7C38D7B915A2362040C9B8A34EDEFF1ED633313152F9C10595819` | **EXACT MATCH** |
| **Binary Content Comparison** | N/A | `zip_bytes == disk_bytes` | **100% IDENTICAL** |

The baseline is reliably and definitively established. `main_window.py` matches the pre-M4 baseline 100% byte-for-byte.

---

## 3. Physical Source Inventory (Milestone 4.1 Scope)

### 3.1 `src/udemy_link_manager/ui/analytics_dialog.py`
- **Classes Defined:**
  * `KpiCard(QFrame)`:
    - `__init__(title, value="-", subtitle="", parent=None)`
    - `set_values(value, subtitle=None)`
    - Attributes: `lbl_title`, `lbl_value`, `lbl_subtitle`.
  * `AnalyticsDashboardDialog(QDialog)`:
    - `__init__(db_path, service=None, parent=None)`
    - Layout Methods: `_init_ui()`, `_build_header_bar()`, `_build_error_banner()`, `_build_kpi_bar()`, `_build_content_placeholder()`, `_build_footer_bar()`.
    - Operational Methods: `_connect_signals()`, `_on_filter_changed()`, `_get_active_context()`, `refresh_data()`, `_on_progress_changed()`, `_on_data_loaded()`, `_on_load_failed()`, `_on_load_cancelled()`, `closeEvent()`.
    - Key Attributes:
      * Filters: `combo_date_range` (4 options), `combo_timezone` (2 options), `btn_refresh`.
      * Feedback: `progress_bar`, `lbl_status`, `error_banner`, `lbl_error_msg`.
      * KPI Cards: `card_total_courses`, `card_launch_requests`, `card_failed_launches`, `card_dispatch_rate`, `card_starred_courses`.
      * Placeholder: `content_area` (labeled *"Analytics Visualization Tabs (Authorized for Milestone 4.2)"*).
      * Footer: `lbl_footer_info`, `btn_close`.
- **External Dependencies:**
  * From `analytics_service`: `AnalyticsContext`, `AnalyticsDashboardSnapshot`, `AnalyticsService`, `KpiSummary`.
  * From `analytics_models`: `AbandonedWorkerReaper`, `AnalyticsCoordinator`.
  * **Explicit Scope Check:** Zero imports or instantiations of table models (`SessionSummaryTableModel`, etc.) or chart widgets (`DailyVelocityBarChart`, etc.).

### 3.2 `src/udemy_link_manager/ui/analytics_models.py`
- **Classes Relevant to M4.1:**
  * `AbandonedWorkerReaper`: Static registry synchronized with `threading.RLock()`.
  * `AnalyticsCoordinatorWorker(QThread)`: Worker thread executing `fetch_dashboard_snapshot()`. Instantiated with `parent=None`.
  * `AnalyticsCoordinator(QObject)`: Owns monotonic generation tracking, coalescing queue of 1, and dispatching.
- **Available Table Models in File (Ready for M4.2):**
  * `SessionSummaryTableModel`
  * `FailureHotspotsTableModel`
  * `CollectionDistributionTableModel`
  * `AnomalyRegistryTableModel` *(Confirmed: `AnomalyAuditTableModel` does not exist; authoritative name is `AnomalyRegistryTableModel`)*.
  * `CourseActivityTableModel`
  * `CourseCatalogTableModel`

### 3.3 `src/udemy_link_manager/services/analytics_service.py`
- Authoritative query engine and DTO containers:
  * `AnalyticsContext`: Validates timezone-aware UTC datetime bounds.
  * `KpiSummary`: Contains the 10 authoritative library and dispatch metrics.
  * `SessionSummaryMetrics`: Contains the authoritative 5-category session metrics (`completed_sessions`, `stopped_sessions`, `interrupted_sessions`, `in_progress_sessions`, `other_sessions`).
  * `AnalyticsDashboardSnapshot`: Atomic tear-free container for all analytical results.

### 3.4 `tests/test_link_manager/test_analytics_dialog.py`
- Contains class `TestAnalyticsDashboardDialogMilestone41` with 10 focused tests:
  * `test_tc_m41_01_dialog_shell_instantiation` (PASSED)
  * `test_tc_m41_02_header_filter_controls` (PASSED)
  * `test_tc_m41_03_date_range_context_derivation` (PASSED)
  * `test_tc_m41_04_timezone_context_derivation` (PASSED)
  * `test_tc_m41_05_kpi_card_empty_defaults` (PASSED)
  * `test_tc_m41_06_kpi_card_rendering_from_snapshot` (PASSED)
  * `test_tc_m41_07_async_progress_updates` (PASSED)
  * `test_tc_m41_08_error_banner_presentation` (PASSED)
  * `test_tc_m41_09_dialog_close_shutdown` (PASSED)
  * `test_tc_m41_10_standalone_kpi_card_widget` (PASSED)

---

## 4. `QApplication.aboutToQuit` Connection Analysis

In `src/udemy_link_manager/ui/analytics_dialog.py` (lines 118–123):
```python
# Connect reaper with application quit lifecycle if available
app = QApplication.instance()
if app is not None:
    try:
        app.aboutToQuit.connect(AbandonedWorkerReaper.on_application_quit)
    except Exception:
        pass
```

### Forensic Analysis of the Five Prompt Criteria:

1. **Connection Frequency (Once vs. Every Instantiation):**
   - In PySide6, `signal.connect(slot)` adds a connection each time it is executed unless deduplicated. Because this call resides inside `AnalyticsDashboardDialog.__init__()`, every instantiation of a dialog executes `connect()`.
   - If $N$ dialog instances are opened sequentially across the application run, `AbandonedWorkerReaper.on_application_quit` is registered $N$ times with `aboutToQuit`.
2. **Duplicate Callback Registration:**
   - Multiple dialog instances **can and will** register duplicate callbacks to `aboutToQuit` because no class-level guard (e.g. `_about_to_quit_connected = False`) or `Qt.ConnectionType.UniqueConnection` is specified.
3. **Signal/Slot Signature Compatibility:**
   - Signal: `QCoreApplication.aboutToQuit()` emits zero arguments `()`.
   - Callback: `AbandonedWorkerReaper.on_application_quit(cls, timeout_ms: int = 1000) -> None`.
   - Because `timeout_ms` has a default value (`1000`), the method is callable with zero arguments.
   - **Verdict:** Signature is **100% compatible**.
4. **Idempotency and Safety under Multiple Invocations:**
   - In `AbandonedWorkerReaper.on_application_quit`:
     * Execution is fully protected by `cls._LOCK` (`threading.RLock()`).
     * The first invocation cancels running workers, waits up to 1000ms, removes finished workers from `_ABANDONED_WORKERS`, and calls `worker.deleteLater()`.
     * Subsequent invocations see an empty `_ABANDONED_WORKERS` set (or only workers that did not finish on the first pass).
     * `_clean_worker()` safely catches `RuntimeError` in case Qt has already deleted the C++ wrapper.
     * **Verdict:** Safe and idempotent, though duplicate invocations are functionally redundant.
5. **Behavior when `QApplication.instance()` is Unavailable:**
   - If `QApplication.instance()` returns `None`, `if app is not None:` evaluates to `False`, cleanly bypassing the hook.
   - **Verdict:** Clean and crash-free in headless/test environments where no application instance is present.

---

## 5. Coordinator and Worker Shutdown Lifecycle Trace

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Dialog as AnalyticsDashboardDialog
    participant Coord as AnalyticsCoordinator
    participant Worker as AnalyticsCoordinatorWorker
    participant Reaper as AbandonedWorkerReaper

    Note over Dialog,Coord: 1. Construction & Ownership
    Dialog->>Coord: Instantiate (parent=Dialog)
    Dialog->>Dialog: refresh_data()
    Coord->>Worker: Instantiate (parent=None, gen=1)
    Coord->>Reaper: register_before_start(Worker)
    Coord->>Worker: start()

    Note over User,Dialog: 2. Dialog Teardown (closeEvent)
    User->>Dialog: Close Dialog (Click 'X' or Esc)
    Dialog->>Coord: shutdown(timeout_ms=500)
    activate Coord
    Coord->>Coord: _is_shutting_down = True
    Coord->>Coord: _pending_context = None
    Coord->>Worker: cancel() (Sets _cancel_event)
    Coord->>Worker: wait(500ms)
    alt Worker Exits within 500ms
        Worker-->>Coord: Exited
    else Worker Still Running after 500ms
        Coord->>Reaper: mark_abandoned(Worker)
        Reaper->>Reaper: _ABANDONED_WORKERS.add(Worker)
    end
    Coord->>Coord: _active_worker = None
    deactivate Coord

    Note over Worker,Coord: 3. Stale Signal Suppression
    alt Worker Emits Signal After Shutdown
        Worker-->>Coord: snapshot_ready(gen=1)
        Note over Coord: _is_shutting_down == True -> DROPPED
    end

    Note over Worker,Reaper: 4. Native OS Completion
    Worker-->>Reaper: finished Signal
    Reaper->>Reaper: _ABANDONED_WORKERS.discard(Worker)
    Reaper->>Worker: deleteLater()
```

### Trace Verification:
1. **Dialog Construction:** `AnalyticsCoordinator(service=self.service, parent=self)`. The coordinator is an owned Qt child of the dialog.
2. **Worker Creation & Ownership:** `worker = AnalyticsCoordinatorWorker(..., parent=None)`. The worker thread has **no Qt parent**. This is verified in source: it guarantees that when the dialog and coordinator are destroyed by Qt, the worker thread is not deleted out from under the running OS thread.
3. **Pre-Start Reaper Registration:** `AbandonedWorkerReaper.register_before_start(worker)` connects `worker.finished` before `worker.start()`, eliminating the race where a short-lived thread completes before its finished signal can be attached.
4. **Dialog `closeEvent`:** Synchronously invokes `self.coordinator.shutdown(timeout_ms=500)`.
5. **Coordinator Shutdown:** Sets `_is_shutting_down = True`, clears `_pending_context`, calls `worker.cancel()`, and performs a bounded wait of 500ms. If the worker does not exit, it transfers the worker to `AbandonedWorkerReaper.mark_abandoned(worker)`.
6. **Abandoned Worker Retention:** `_ABANDONED_WORKERS.add(worker)` retains a strong Python reference, preventing Python garbage collection while the native thread is still executing C++ code.
7. **Stale Signal Suppression:** All four coordinator signal handlers (`_on_snapshot_ready`, `_on_snapshot_failed`, `_on_progress_updated`, `_on_snapshot_cancelled`) enforce:
   `if gen == self._current_generation and not self._is_shutting_down:`
   Any signal arriving during or after shutdown is silently dropped, guaranteeing no callbacks reach destroyed dialog widgets.
8. **Application Quit:** `on_application_quit()` cooperatively joins remaining abandoned workers up to a bounded 1000ms timeout without calling `QThread.terminate()`.

---

## 6. Protected Production Baseline Attestation

Read-only cryptographic SHA-256 hash verification was executed on all five protected production files. All hashes match the authoritative baseline exactly:

| File Path | Expected Size | Actual Size | Expected SHA-256 Checksum | Actual SHA-256 Checksum | Verification Status |
|---|:---:|:---:|:---:|:---:|:---:|
| `data\urls\udemy_links.txt` | 661,634 B | 661,634 B | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **PASS (100% Match)** |
| `data\urls\latest_run_links.txt` | 0 B | 0 B | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **PASS (100% Match)** |
| `data\checkpoints\seen_messages.json` | 129,853 B | 129,853 B | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **PASS (100% Match)** |
| `data\state\opened_links.sqlite3` | 106,496 B | 106,496 B | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **PASS (100% Match)** |
| `dist\udemy_coupon_scraper_hardened.zip` | 299,041 B | 299,041 B | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **PASS (100% Match)** |

---

## 7. Explicit Unresolved Uncertainties

1. **Duplicate `aboutToQuit` Connections:** While `AbandonedWorkerReaper.on_application_quit()` is thread-safe and idempotent, connecting it inside `AnalyticsDashboardDialog.__init__()` registers duplicate signal listeners when multiple dialog instances are created. In Milestone 4.2 or 4.3, a class-level guard `_about_to_quit_connected: bool = False` should be introduced to ensure single registration.
2. **`closeEvent` Unit Test Verification:** In `test_tc_m41_09_dialog_close_shutdown`, `dlg.coordinator.shutdown` is tested via `MagicMock()` to verify invocation. Actual multi-threaded thread reaping was tested in the Phase 5 Milestone 2 test suite (`test_analytics_models.py`), not directly inside `test_analytics_dialog.py`.

---

## 8. Milestone Acceptance Recommendation

**Milestone 4.1 can be accepted with the following qualification:**
- The physical source files (`analytics_dialog.py` and `test_analytics_dialog.py`) are strictly compliant with Milestone 4.1 authorization.
- `main_window.py` was temporarily modified during premature drafting, but was systematically reverted and is confirmed **100% byte-for-byte identical** to the authoritative pre-M4 baseline (`FBD732F9...`).
- All 10 focused tests pass cleanly.
- All five protected baseline hashes are verified intact.

---

## 9. Report Checksums & Stop Condition

This report has been mirrored with 100% byte-for-byte parity:
- Workspace: `<REPO_ROOT>\LINK_MANAGER_PHASE5_MILESTONE4_1_1_EVIDENCE_RECONCILIATION_REPORT.md`
- Lowercase Mirror: `<REPO_ROOT>\link-manager-phase5-milestone4-1-1-evidence-reconciliation-report.md`

**STOP:** This is a read-only audit. Milestone 4.2 is not authorized. Await user review before proceeding.
