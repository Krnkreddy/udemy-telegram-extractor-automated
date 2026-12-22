# Phase 5 — Milestone 4.0: Analytics Dashboard Dialog and UI Integration Plan

## Executive Summary & Authorization Scope

This document provides the authoritative, evidence-based implementation plan for **Phase 5, Milestone 4 (Analytics Dashboard Dialog and UI Integration)** of the Udemy Link Manager application.

### Authorization Boundary
- **Authorized Scope:** Milestone 4.0 architecture inspection, component layout design, lifecycle safety planning, and implementation roadmapping **ONLY**.
- **Prohibited Actions:** No source code or test modifications are authorized during Milestone 4.0. Milestone 4.1 implementation and subsequent milestones remain strictly unauthorized until this plan is formally reviewed and accepted.
- **Production Baseline Integrity:** All 5 protected production baseline files are verified and must remain 100% untouched.

---

## 1. Architectural Audit of Existing Subsystems & Components

The Phase 5 analytics infrastructure consists of four foundational layers completed and validated across Milestones 1 through 3:

```
+-----------------------------------------------------------------------------------+
|                            Phase 5 Architecture Stack                             |
+-----------------------------------------------------------------------------------+
| Layer 4 (M4 - Pending):  AnalyticsDashboardDialog & MainWindow Integration        |
|                          (analytics_dialog.py, main_window.py)                    |
+-----------------------------------------------------------------------------------+
| Layer 3 (M3 - Accepted): Pure Canvas Painter Chart Widgets                        |
|                          (DailyVelocity, DayOfWeek, SessionLifecycle, Collections)|
+-----------------------------------------------------------------------------------+
| Layer 2 (M2 - Accepted): Coordinator, Reaper & Virtualized Table Models           |
|                          (AnalyticsCoordinator, AbandonedWorkerReaper, DTO Models)|
+-----------------------------------------------------------------------------------+
| Layer 1 (M1 - Accepted): Authoritative Read-Only SQLite Analytics Query Service   |
|                          (AnalyticsService, Single Query Engine, 5-Tier Errors)   |
+-----------------------------------------------------------------------------------+
```

### 1.1 Layer 1: Query Engine (`AnalyticsService`)
Located at `src/udemy_link_manager/services/analytics_service.py`:
- **Single Query Engine Principle:** UI and presentation components never execute raw SQL. All query logic is encapsulated inside `AnalyticsService`.
- **Read-Only Safety:** Enforces URI `?mode=ro` and executes `PRAGMA query_only = ON;` upon connection creation.
- **5-Tier Error Classification:** Distinguishes transient lock contention (Tier 1, retryable raw codes: `5`, `261`, `517`, `773`) from persistent errors (Tiers 2–7: permissions, missing files, corrupted tables), which fail-closed with strictly 0 retries.
- **Comprehensive Snapshot Pipeline:** `fetch_dashboard_snapshot(context, cancel_check, progress_callback)` bundles all analytical metrics into an immutable, tear-free `AnalyticsDashboardSnapshot` in a single background execution.

### 1.2 Layer 2: Asynchronous Coordination & Virtualized Models (`analytics_models.py`)
Located at `src/udemy_link_manager/ui/analytics_models.py`:
- **`AnalyticsCoordinator`:** Main-thread `QObject` managing worker dispatching, monotonic generation tracking, and queue-of-1 request coalescing.
  * Signals:
    - `data_loaded(AnalyticsDashboardSnapshot)`: Emitted on main thread when snapshot computation succeeds.
    - `load_failed(error_msg, error_tier, raw_code)` / `error_occurred(...)`: Emitted when an unrecoverable database or processing error occurs.
    - `progress_changed(step, total_steps, description)`: Emitted during query execution stages for progress bar / spinner updates.
    - `load_cancelled()` / `cancelled()`: Emitted when active generation is cancelled by user or coordinator.
- **`AnalyticsCoordinatorWorker`:** Dedicated `QThread` instantiated with `parent=None` to prevent PySide6 parent-ownership race conditions upon coordinator destruction.
- **`AbandonedWorkerReaper`:** Thread-safe static registry holding uncompleted worker threads upon coordinator shutdown, awaiting native OS thread completion without calling dangerous `QThread.terminate()`. Integrated into `QCoreApplication.aboutToQuit`.
- **Virtualized Table Models (`QAbstractTableModel`):**
  * `SessionSummaryTableModel`: Virtualized model backing the Session Performance table with fast sorting and formatted cells.
  * `FailureHotspotsTableModel`: Virtualized model backing the Failure Hotspots table.
  * `CollectionDistributionTableModel`: Backing the collection course count table.
  * `AnomalyAuditTableModel`: Surfaces timestamp grammar violations and schema anomalies.

### 1.3 Layer 3: Canvas Chart Widgets (`analytics_charts.py`)
Located at `src/udemy_link_manager/ui/analytics_charts.py`:
- **Pure Presentation Widgets:** Derived from `QWidget`, rendering high-DPI resolution-independent vector graphics via `QPainter`.
- **Widgets Available:**
  1. `DailyVelocityBarChart`: Dual-series stacked/side-by-side launch activity (Dispatched vs. Failed) with interactive tooltip hovering and auto-scaled Y-axis.
  2. `DayOfWeekDistributionChart`: 7-day radar/bar distribution of launch volume with percentage labels.
  3. `SessionLifecycleDistributionChart`: 5-category donut visualization (Completed, Stopped, Interrupted, In Progress, Failed) with verified aggregate denominator and center summary text.
  4. `CollectionDistributionChart`: Horizontal bar chart illustrating course enrollment across collections.
  5. `ChartCard`: Container card styling charts with dark-theme borders, headers, subheaders, and action buttons.

---

## 2. Analytics Data Flow & Snapshot Ingestion Lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant MW as MainWindow
    participant Dialog as AnalyticsDashboardDialog
    participant Coord as AnalyticsCoordinator
    participant Worker as AnalyticsCoordinatorWorker
    participant Svc as AnalyticsService
    participant DB as opened_links.sqlite3 (mode=ro)

    User->>MW: Click "Analytics & Insights" (or Ctrl+Shift+A)
    MW->>Dialog: Instantiate & exec()
    Dialog->>Coord: refresh(AnalyticsContext)
    Coord->>Worker: Instantiate (parent=None, gen=1)
    Coord->>Worker: start()
    Worker->>Svc: fetch_dashboard_snapshot()
    Svc->>DB: Read-only Queries (WAL mode=ro)
    DB-->>Svc: Candidate Records
    Svc-->>Worker: AnalyticsDashboardSnapshot
    Worker-->>Coord: snapshot_ready(gen=1, snapshot)
    Coord-->>Dialog: data_loaded(snapshot)
    Dialog->>Dialog: _populate_kpis(snapshot.kpi)
    Dialog->>Dialog: _populate_charts(snapshot)
    Dialog->>Dialog: _populate_tables(snapshot)
    Dialog-->>User: Render Interactive Visualizations
```

### Stale-Result Suppression & Queue Coalescing Invariants
1. **Monotonic Generation Counter:** Every request increments `_current_generation`.
2. **Queue-of-1 Coalescing:** If a query is in progress when the user modifies a filter (e.g., changes date range or timezone), the active worker is cooperatively cancelled via `cancel_event.set()`, and the latest context is stored in `_pending_context`.
3. **Stale Signal Rejection:** If a cancelled worker completes, `Coord._on_snapshot_ready()` discards the payload because `worker.generation != self._current_generation`.
4. **Immediate Successor Dispatch:** When the active worker thread exits, `_on_worker_finished()` immediately dispatches `_pending_context` if non-null.

---

## 3. Proposed `AnalyticsDashboardDialog` Layout & Component Hierarchy

The dialog will be implemented in `src/udemy_link_manager/ui/analytics_dialog.py` as a subclass of `QDialog`.

### 3.1 Window Dimensions & Theming
- **Target Dimensions:** $1180 \times 760$ pixels.
- **Minimum Dimensions:** $960 \times 600$ pixels.
- **Window Title:** `Udemy Link Manager — Analytics & Insights Dashboard`
- **Styling:** Coordinated with existing dark theme (`#0f172a` window background, `#1e293b` card surfaces, `#334155` borders, `#f8fafc` text, `#38bdf8` cyan accents, `#4ade80` green success, `#f87171` red failure).

### 3.2 Visual Component Wireframe

```
+-----------------------------------------------------------------------------------------------------------------------+
|  UDEMY LINK MANAGER — ANALYTICS, INSIGHTS & ACTIVITY DASHBOARD                                           [_] [X]     |
+-----------------------------------------------------------------------------------------------------------------------+
|  Date Range: [Last 30 Days        v]  Timezone: [System: Asia/Kolkata v]  [Refresh] [===== Progress =====] [Ready]   |
+-----------------------------------------------------------------------------------------------------------------------+
|  KPI SUMMARY CARDS                                                                                                    |
|  +------------------+ +------------------+ +------------------+ +------------------+ +------------------+             |
|  |  TOTAL COURSES   | | LAUNCH REQUESTS  | | FAILED LAUNCHES  | |  DISPATCH RATE   | | STARRED COURSES  |             |
|  |      10,482      | |      2,450       | |        12        | |      99.5%       | |       142        |             |
|  +------------------+ +------------------+ +------------------+ +------------------+ +------------------+             |
+-----------------------------------------------------------------------------------------------------------------------+
|  TABS: [1. Activity & Trends] [2. Session Performance] [3. Failure Hotspots] [4. Collections & Audit]                |
+-----------------------------------------------------------------------------------------------------------------------+
|  TAB 1: ACTIVITY & TRENDS                                                                                             |
|  +-------------------------------------------------------+  +------------------------------------------------------+  |
|  | ChartCard: Daily Launch Velocity                      |  | ChartCard: Day-of-Week Distribution                  |  |
|  | [ DailyVelocityBarChart (Dispatched vs Failed Bars) ] |  | [ DayOfWeekDistributionChart (Radar/Bars)          ] |  |
|  +-------------------------------------------------------+  +------------------------------------------------------+  |
+-----------------------------------------------------------------------------------------------------------------------+
|  FOOTER:  Status: Loaded snapshot in 42.1ms (Generation 3)                                              [Close]       |
+-----------------------------------------------------------------------------------------------------------------------+
```

### 3.3 Detailed Tab Structure

#### Tab 1: Activity & Trends
- **Left Panel (60% width):** `ChartCard` enclosing `DailyVelocityBarChart`. Displays daily launch volume partitioned by dispatched requests vs. launch failures.
- **Right Panel (40% width):** `ChartCard` enclosing `DayOfWeekDistributionChart`. Displays weekday launch activity profile.

#### Tab 2: Session Performance
- **Left Panel (60% width):** `QTableView` backed by `SessionSummaryTableModel` (showing Session ID, Type, Status, Start Time, Duration, Requested, Launched, Failed, Skipped).
  * Includes search/filter bar for sessions.
  * Double-clicking or selecting a session highlights details.
- **Right Panel (40% width):** `ChartCard` enclosing `SessionLifecycleDistributionChart` (5-category Donut: Completed, Stopped, Interrupted, In Progress, Failed).

#### Tab 3: Failure Hotspots & Quality
- **Main Area (100% width):** `QTableView` backed by `FailureHotspotsTableModel`.
  * Columns: Course Canonical URL, Original URL, Failure Count, Latest Failure Timestamp, Latest Error Message.
  * Quick filter line edit to search error messages or course slugs.
  * Context menu: "Copy Course URL", "Copy Error Message".

#### Tab 4: Collections & Audit
- **Left Panel (50% width):** `ChartCard` enclosing `CollectionDistributionChart` + `CollectionDistributionTableModel`.
- **Right Panel (50% width):** `QTableView` backed by `AnomalyAuditTableModel`.
  * Surfaces timestamp grammar violations, non-canonical offsets, and schema anomalies across all 11 Schema V2 timestamp columns.
  * Shows total rows scanned and diagnostic message.

---

## 4. `MainWindow` Integration Architecture

### 4.1 Entry Points
1. **Status Bar Widget (Primary):**
   - Add `btn_analytics = QPushButton("Analytics & Insights")` directly to `MainWindow.status_bar` adjacent to `self.btn_history`.
   - Styling: `#1e293b` surface, `#38bdf8` accent border, icon or graph glyph.
2. **Keyboard Shortcut (Convenience):**
   - Register `QKeySequence("Ctrl+Shift+A")` (or `Ctrl+I`) triggering `_open_analytics_dashboard`.
3. **Filter/Tools Bar Action:**
   - Add "Analytics..." button next to "Session History" and "Export" for high visibility.

### 4.2 Integration Slot Implementation
```python
def _open_analytics_dashboard(self) -> None:
    """Open the comprehensive Phase 5 Analytics & Insights Dashboard."""
    dlg = AnalyticsDashboardDialog(
        db_path=self.db.db_path,
        parent=self,
    )
    dlg.exec()
```

---

## 5. Worker, Coordinator, and Reaper Shutdown Lifecycle

### 5.1 Non-Blocking Dialog Teardown (`closeEvent`)
To prevent PySide6 application hangs or crashes when the user closes the dialog during active query computation:

```python
def closeEvent(self, event: QCloseEvent) -> None:
    """Safely shut down the coordinator without blocking or terminating threads."""
    if hasattr(self, "coordinator") and self.coordinator is not None:
        self.coordinator.shutdown(timeout_ms=500)
    event.accept()
```

### 5.2 Thread Safety Contracts
1. **Zero `QThread.terminate()`:** Under no circumstance will `terminate()` or `os._exit()` be invoked.
2. **Cooperative Cancellation:** Workers periodically check `self.is_cancelled()` between query phases.
3. **Orphan Transfer to Reaper:** If a worker cannot complete within `timeout_ms=500`, `AnalyticsCoordinator.shutdown()` immediately transfers ownership to `AbandonedWorkerReaper.mark_abandoned(worker)`.
4. **Application Quit Hook:** `AbandonedWorkerReaper.on_application_quit()` is connected to `QCoreApplication.aboutToQuit`, cleanly joining remaining threads up to a bounded 1000ms timeout before process termination.

---

## 6. Read-Only Production Database Safety

### 6.1 Safety Invariants
1. **Zero Production Mutation:** `AnalyticsService` accesses `opened_links.sqlite3` strictly via `mode=ro` and `PRAGMA query_only = ON;`. No write locks, temp tables, or journal modifications are performed on the production database.
2. **Baseline Hash Preservation:** The 5 protected production baseline files must remain byte-identical before, during, and after Milestone 4 execution:
   - `data\urls\udemy_links.txt`: `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B`
   - `data\urls\latest_run_links.txt`: `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855`
   - `data\checkpoints\seen_messages.json`: `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE`
   - `data\state\opened_links.sqlite3`: `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C`
   - `dist\udemy_coupon_scraper_hardened.zip`: `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4`
3. **Disposable Test Databases:** All automated tests must strictly use `tmp_path` fixtures for database creation and teardown.

---

## 7. Source Files to Create / Modify

| File Path | Action | Description |
|---|:---:|---|
| `src/udemy_link_manager/ui/analytics_dialog.py` | **Create** | Implements `AnalyticsDashboardDialog`, KPI cards, filter header, tab management, and signal wiring. |
| `src/udemy_link_manager/ui/main_window.py` | **Modify** | Adds status bar button `btn_analytics`, shortcut `Ctrl+Shift+A`, and launch slot `_open_analytics_dashboard`. |
| `tests/test_link_manager/test_analytics_dialog.py` | **Create** | Dedicated test suite covering dialog construction, snapshot rendering, tab switching, async loading, error display, and shutdown lifecycle. |

---

## 8. Detailed Milestone 4.x Implementation Roadmap

```
+-----------------------------------------------------------------------------------+
|                           Milestone 4 Delivery Stages                             |
+-----------------------------------------------------------------------------------+
| Stage 4.1: Dialog Shell, Filter Header & KPI Summary Cards                        |
|            - Create analytics_dialog.py                                           |
|            - Build header controls (date range, timezone, refresh, progress)      |
|            - Build 5 KPI cards widget                                             |
+-----------------------------------------------------------------------------------+
| Stage 4.2: Tab Integration (Charts & Table Models Wire-up)                        |
|            - Wire Tab 1: DailyVelocityBarChart & DayOfWeekDistributionChart       |
|            - Wire Tab 2: SessionSummaryTableModel & SessionLifecycleChart         |
|            - Wire Tab 3: FailureHotspotsTableModel & context menus                |
|            - Wire Tab 4: CollectionDistribution & AnomalyAuditTableModel          |
+-----------------------------------------------------------------------------------+
| Stage 4.3: MainWindow Integration & Entry Points                                  |
|            - Add status bar button and shortcut in main_window.py                 |
|            - Wire up slot _open_analytics_dashboard                               |
+-----------------------------------------------------------------------------------+
| Stage 4.4: Lifecycle Safety & Comprehensive Verification Suite                    |
|            - Author test_analytics_dialog.py (Unit, UI, async, shutdown tests)    |
|            - Run full 16-module test suite ensuring zero regressions              |
|            - Verify 100% baseline file hash parity                                |
+-----------------------------------------------------------------------------------+
```

---

## 9. Comprehensive Test Strategy & Test Matrix

A dedicated test suite `tests/test_link_manager/test_analytics_dialog.py` will be created using pytest and the centralized `qapp` fixture:

| Test ID | Test Name | Target Behavior | Expected Verification |
|---|---|---|---|
| **TC-D01** | `test_dialog_instantiation` | Initialize dialog with valid temporary database | Window title, default dimensions ($1180 \times 760$), and UI components created successfully. |
| **TC-D02** | `test_kpi_card_rendering` | Ingest populated `KpiSummary` | All 5 KPI cards display exact formatted values and percent strings. |
| **TC-D03** | `test_tab_chart_binding` | Bind snapshot to Tab 1 & Tab 2 charts | `DailyVelocityBarChart`, `DayOfWeekDistributionChart`, and `SessionLifecycleDistributionChart` receive data without exception. |
| **TC-D04** | `test_tab_table_model_binding` | Bind snapshot to virtualized table views | `SessionSummaryTableModel` and `FailureHotspotsTableModel` row counts and contents match snapshot. |
| **TC-D05** | `test_filter_date_range_change` | User changes date range dropdown | Coordinator receives new `AnalyticsContext` with matching UTC bounds; monotonic generation increments. |
| **TC-D06** | `test_filter_timezone_change` | User changes timezone dropdown | Coordinator refreshes; charts update timezone label in header. |
| **TC-D07** | `test_async_progress_updates` | Emitted `progress_changed` signals | Mini progress bar and status text update responsively during computation. |
| **TC-D08** | `test_error_handling_banner` | Coordinator emits `load_failed` | Non-blocking error banner surfaces tier message; dialog remains interactive. |
| **TC-D09** | `test_dialog_close_shutdown` | User closes dialog while worker is active | `closeEvent` calls `coordinator.shutdown(500)`; worker cancelled and moved to reaper; zero thread crashes. |
| **TC-D10** | `test_main_window_entry_point` | Click `btn_analytics` in `MainWindow` | Launches `AnalyticsDashboardDialog` modally/non-modally with correct database path. |

---

## 10. Technical Risks, Trade-offs & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| **Heavy UI redraw during window resize** | Canvas redraw lag or stutter | All charts use cached `QPainterPath` and layout bounding boxes; redraws only trigger on explicit resize events. |
| **Stale query delivery on rapid filter toggling** | Dashboard displays metrics from an older filter selection | Monotonic `_current_generation` tracking in `AnalyticsCoordinator` silently drops out-of-order snapshots. |
| **Worker hang on locked database** | Dialog unresponsive on close | `AnalyticsCoordinator.shutdown(timeout_ms=500)` unblocks UI thread immediately; uncompleted workers transferred to `AbandonedWorkerReaper`. |
| **Memory growth on large failure catalogs** | High heap consumption | Table views use virtualized `QAbstractTableModel` fetching data on demand; failure queries capped with `LIMIT/OFFSET`. |

---

## 11. Explicit Out-of-Scope Items

To prevent scope creep, the following items are strictly out-of-scope for Milestone 4 and reserved for Milestone 5:
1. **CSV & JSON Export Pipeline:** Milestone 5 (`services/analytics_export.py`) will implement file dialogs, background export threads, and telemetry disclaimers.
2. **Database Schema Alterations:** No new columns or tables will be added to `opened_links.sqlite3`.
3. **External Network Requests:** No analytics data will be transmitted externally; all metrics remain local.

---

## 12. Formal Acceptance Criteria for Milestone 4

Milestone 4 will be deemed complete and accepted when:
1. `AnalyticsDashboardDialog` is fully implemented and accessible from `MainWindow`.
2. All 5 KPI cards, 4 canvas charts, and 4 virtualized table models render accurate data from `AnalyticsDashboardSnapshot`.
3. Date range and timezone filters trigger asynchronous background refreshes with zero UI thread blocking.
4. Dialog teardown safely shuts down or reaps background workers with zero crashes.
5. All tests in `test_analytics_dialog.py` pass cleanly.
6. Full regression suite across all test modules passes 100%.
7. All 5 protected production baseline file hashes remain identical to authoritative values.

---

## 13. Cryptographic Baseline Hash Attestation

The following production files were verified prior to drafting this plan and must remain completely untouched:

| File Path | Size (Bytes) | SHA-256 Checksum | Verification Status |
|---|:---:|:---:|:---:|
| `data\urls\udemy_links.txt` | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | Verified Intact |
| `data\urls\latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | Verified Intact |
| `data\checkpoints\seen_messages.json` | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | Verified Intact |
| `data\state\opened_links.sqlite3` | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | Verified Intact |
| `dist\udemy_coupon_scraper_hardened.zip` | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | Verified Intact |

---

## 14. Stop Condition & Authorization Gate

**STOP:** Milestone 4.0 planning is complete. No implementation of Milestone 4.1 or code editing may proceed until the user has formally reviewed and authorized this implementation plan.
