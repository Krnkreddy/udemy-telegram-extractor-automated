# Phase 5 — Milestone 2: Implementation Plan
## Immutable DTOs, Virtualized Qt Table Models & Asynchronous Coordinator

**Document Version:** 1.0.0  
**Target Module:** `src/udemy_link_manager/ui/analytics_models.py`  
**Test Module:** `tests/test_link_manager/test_analytics_models.py`  
**Authoritative Design Reference:** [`LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`](LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md) (v1.11.7)  
**Milestone 1 Baseline:** [`src/udemy_link_manager/services/analytics_service.py`](src/udemy_link_manager/services/analytics_service.py) & [`tests/test_link_manager/test_analytics.py`](tests/test_link_manager/test_analytics.py)  
**Execution Status:** **PLANNING ONLY — AWAITING EXPLICIT USER APPROVAL BEFORE IMPLEMENTATION**  

---

## 1. Executive Summary & Architectural Scope

Milestone 2 bridges the completed, hardened Milestone 1 analytics query engine ([`AnalyticsService`](src/udemy_link_manager/services/analytics_service.py)) with the upcoming presentation layers (Milestone 3 QPainter canvas visualizations and Milestone 4 dashboard dialog).

```
+---------------------------------------------------------------------------------------------------+
|                                  MILESTONE 1 (COMPLETED)                                          |
|  - Read-Only SQLite Engine (services/analytics_service.py)                                        |
|  - 6-Step Pagination, Microsecond UTC Normalization, 7-Tier SQLite Error Classifier               |
+---------------------------------------------------------------------------------------------------+
                                                  │
                                                  ▼
+---------------------------------------------------------------------------------------------------+
|                                  MILESTONE 2 (THIS PLAN)                                          |
|  - Immutable Analytics DTOs (frozen dataclasses, tuple collections, partition invariant)         |
|  - Virtualized Qt Table Models (QAbstractTableModel for Sessions, Courses, Hotspots, Anomalies)   |
|  - Asynchronous Background Worker (AnalyticsCoordinatorWorker on dedicated QThread)              |
|  - Coordinator & Staleness Controller (AnalyticsCoordinator with monotonic generation tracking)   |
+---------------------------------------------------------------------------------------------------+
                                                  │
                                                  ▼
+---------------------------------------------------------------------------------------------------+
|                                  MILESTONES 3 & 4 (FUTURE)                                        |
|  - Native QPainter Canvas Charts (ui/analytics_charts.py)                                         |
|  - Main Analytics Dashboard Dialog & MainWindow Integration (ui/analytics_dialog.py)              |
+---------------------------------------------------------------------------------------------------+
```

### Core Architecture Principles:
1. **Single Read Transaction Across All Tabs (§4.4.1 line 1107):**
   A dashboard refresh executes as a single coordinated background task. It opens **one dedicated read-only SQLite connection** and maintains **one active read transaction** (`BEGIN DEFERRED ... COMMIT`) across all queries. This guarantees that KPI cards, velocity charts, session tables, course catalogs, failure hotspots, collection distributions, and the anomaly audit reflect the **exact same frozen point-in-time snapshot ($M_0$)** without snapshot tearing.
2. **Strict Thread Isolation & Zero Database Access from UI Threads:**
   SQLite connection objects are created, queried, and closed strictly within the background worker thread. UI table models hold 100% in-memory data structures (immutable DTO tuples) and never execute SQL inside `data()` or `rowCount()`.
3. **Monotonic Generation Tracking & Stale-Result Suppression:**
   Every refresh request increments a generation counter. In-flight worker threads pass their generation ID through all signals. If the user changes filters while a slow query is executing, the UI immediately marks the older generation stale and silently discards its results upon completion.
4. **Cooperative Cancellation & Rapid Teardown:**
   Workers check an atomic cancellation flag between query stages. On cancellation or dialog close, the worker executes `ROLLBACK;` to release WAL read-marks, closes the connection, and terminates cleanly within 2000ms.
5. **Strict Non-Destructive Production Boundary:**
   Zero automated mutation. The analytics subsystem operates strictly with `mode=ro` and `PRAGMA query_only = ON`. All production files remain 100% untouched.

---

## 2. File Manifest & Implementation Boundaries

### 2.1 Files to Create:
| Target Path | Component | Responsibility |
|---|---|---|
| [`src/udemy_link_manager/ui/analytics_models.py`](src/udemy_link_manager/ui/analytics_models.py) | Module | DTO data containers, 6 virtualized `QAbstractTableModel` implementations, `AnalyticsCoordinatorWorker` (`QThread`), and `AnalyticsCoordinator` (`QObject`). |
| [`tests/test_link_manager/test_analytics_models.py`](tests/test_link_manager/test_analytics_models.py) | Test Suite | Unit tests for DTO immutability, model virtualization, async worker lifecycle, generation tracking, cancellation, and error handling. |

### 2.2 Integration Assessment with Milestone 1 (`AnalyticsService`):
In Milestone 1, `AnalyticsService` query methods (`get_kpi_summary`, `get_daily_velocity`, etc.) each call `self._execute_with_retry(_query)`, which opens its own connection per query.
To satisfy the design requirement in §4.4.1 (line 1107) and Test 54 (line 2206) — where **all queries within a refresh strictly share the exact same connection and transaction** — `AnalyticsService` requires a method to execute a unified snapshot under a single transaction.

We define two non-breaking integration options:
- **Option A (Recommended — Zero Milestone 1 Modifications):** `AnalyticsCoordinatorWorker` manages the single read-only transaction on its own dedicated connection, and passes the shared `conn` to internal query functions or an adapter, keeping `AnalyticsService` completely untouched.
- **Option B (Clean Engine Extension):** Add `fetch_dashboard_snapshot(context: AnalyticsContext) -> DashboardSnapshotDTO` to `AnalyticsService`, which manages the single read-only transaction internally.
- **Decision:** To strictly adhere to the prompt restriction (*"Do not modify the accepted Milestone 1 analytics service unless a documented integration defect requires it"*), Milestone 2 will implement Option A inside `analytics_models.py` (or leverage `AnalyticsService.get_read_only_connection()` inside the worker), modifying zero lines of `analytics_service.py`.

### 2.3 Files Strictly Protected from Modification:
- `data/state/opened_links.sqlite3` (Production tracking database)
- `data/urls/udemy_links.txt` (Permanent URL archive)
- `data/urls/latest_run_links.txt` (Scraper output)
- `data/checkpoints/seen_messages.json` (Telegram checkpoint)
- `dist/udemy_coupon_scraper_hardened.zip` (Distribution archive)
- `main.py` & `src/udemy_scraper/*` (Scraper engine)

---

## 3. Immutable Analytics DTO Schemas & Validation Rules

All DTOs transferred across threads are defined with `@dataclass(frozen=True)`. All collection fields are stored as immutable `tuple` objects rather than mutable `list` objects, preventing any thread from mutating shared data.

```mermaid
classDiagram
    class AnalyticsContext {
        +datetime snapshot_utc
        +ZoneInfo reporting_tz
        +Optional[datetime] date_range_start_utc
        +Optional[datetime] date_range_end_utc
        +Optional[str] session_type_filter
        +__post_init__()
    }

    class SessionDetailItem {
        +int session_id
        +str session_type
        +str status
        +str started_at_str
        +Optional[str] completed_at_str
        +Optional[float] duration_seconds
        +int total_requested
        +int total_launched
        +int total_failed
        +int total_skipped
        +int batch_size
        +float delay_seconds
    }

    class AnalyticsDashboardSnapshot {
        +AnalyticsContext context
        +KpiSummary kpi
        +Tuple[DailyVelocityItem, ...] daily_velocity
        +Tuple[DayOfWeekMetric, ...] day_of_week
        +SessionSummaryMetrics session_metrics
        +Tuple[SessionDetailItem, ...] sessions
        +Tuple[FailureHotspotItem, ...] failure_hotspots
        +Tuple[CourseCatalogItem, ...] course_catalog
        +Tuple[CourseActivityItem, ...] course_activity
        +Tuple[CollectionDistributionItem, ...] collection_distribution
        +GlobalTimestampAuditResult anomaly_audit
        +int generation
        +float elapsed_ms
        +__post_init__()
    }

    AnalyticsDashboardSnapshot *-- AnalyticsContext
    AnalyticsDashboardSnapshot *-- SessionDetailItem
```

### 3.1 `AnalyticsContext`
```python
@dataclass(frozen=True)
class AnalyticsContext:
    """Immutable filter and snapshot context passed to workers (§4.8.1)."""
    snapshot_utc: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    reporting_tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("UTC"))
    date_range_start_utc: Optional[datetime] = None
    date_range_end_utc: Optional[datetime] = None
    session_type_filter: Optional[str] = None

    def __post_init__(self) -> None:
        # Validation Rule 1: snapshot_utc must be timezone-aware UTC
        if self.snapshot_utc.tzinfo is None or self.snapshot_utc.utcoffset() != timedelta(0):
            raise ValueError(f"snapshot_utc must be timezone-aware UTC datetime, got {self.snapshot_utc!r}")

        # Validation Rule 2: Range bounds must be timezone-aware UTC if present
        if self.date_range_start_utc is not None:
            if self.date_range_start_utc.tzinfo is None or self.date_range_start_utc.utcoffset() != timedelta(0):
                raise ValueError("date_range_start_utc must be timezone-aware UTC datetime")
        if self.date_range_end_utc is not None:
            if self.date_range_end_utc.tzinfo is None or self.date_range_end_utc.utcoffset() != timedelta(0):
                raise ValueError("date_range_end_utc must be timezone-aware UTC datetime")

        # Validation Rule 3: start <= end interval integrity
        if self.date_range_start_utc is not None and self.date_range_end_utc is not None:
            if self.date_range_start_utc > self.date_range_end_utc:
                raise ValueError(
                    f"Invalid date range: start ({self.date_range_start_utc}) > end ({self.date_range_end_utc})"
                )
```

### 3.2 `SessionDetailItem`
```python
@dataclass(frozen=True)
class SessionDetailItem:
    """Detailed row item for the Session Summary Table (Tab 2, §8.1)."""
    session_id: int
    session_type: str
    status: str
    started_at_str: str
    completed_at_str: Optional[str]
    duration_seconds: Optional[float]
    total_requested: int
    total_launched: int
    total_failed: int
    total_skipped: int
    batch_size: int
    delay_seconds: float
```

### 3.3 `AnalyticsDashboardSnapshot`
```python
@dataclass(frozen=True)
class AnalyticsDashboardSnapshot:
    """Atomic, tear-free snapshot containing populated DTOs for all dashboard tabs (§4.4.1)."""
    context: AnalyticsContext
    kpi: KpiSummary
    daily_velocity: Tuple[DailyVelocityItem, ...]
    day_of_week: Tuple[DayOfWeekMetric, ...]
    session_metrics: SessionSummaryMetrics
    sessions: Tuple[SessionDetailItem, ...]
    failure_hotspots: Tuple[FailureHotspotItem, ...]
    course_catalog: Tuple[CourseCatalogItem, ...]
    course_activity: Tuple[CourseActivityItem, ...]
    collection_distribution: Tuple[CollectionDistributionItem, ...]
    anomaly_audit: GlobalTimestampAuditResult
    generation: int
    elapsed_ms: float

    def __post_init__(self) -> None:
        # Invariant 1: Generation must be non-negative
        if self.generation < 0:
            raise ValueError(f"Generation must be >= 0, got {self.generation}")
        # Invariant 2: Mutual exclusivity in master catalog counts
        if self.kpi.total_courses != (self.kpi.opened_courses + self.kpi.unopened_courses):
            raise ValueError("KpiSummary invariant violated: total != opened + unopened")
        # Invariant 3: Elapsed time must be non-negative
        if self.elapsed_ms < 0:
            raise ValueError(f"Elapsed time cannot be negative, got {self.elapsed_ms}")
```

---

## 4. Virtualized Qt Table Models & Pagination Contracts

All table models inherit from `PySide6.QtCore.QAbstractTableModel`. They allocate zero per-cell widgets and perform zero SQLite queries inside model accessors.

```mermaid
classDiagram
    class QAbstractTableModel {
        +rowCount()
        +columnCount()
        +headerData()
        +data()
    }

    class SessionSummaryTableModel {
        -List[SessionDetailItem] _items
        +set_items(Tuple[SessionDetailItem, ...])
        +get_item(int row)
        +sort(int column, Qt.SortOrder order)
    }

    class CourseCatalogTableModel {
        -List[CourseCatalogItem] _items
        +set_items(Tuple[CourseCatalogItem, ...])
        +get_item(int row)
        +sort(int column, Qt.SortOrder order)
    }

    class CourseActivityTableModel {
        -List[CourseActivityItem] _items
        +set_items(Tuple[CourseActivityItem, ...])
        +get_item(int row)
        +sort(int column, Qt.SortOrder order)
    }

    class FailureHotspotsTableModel {
        -List[FailureHotspotItem] _items
        +set_items(Tuple[FailureHotspotItem, ...])
        +get_item(int row)
        +sort(int column, Qt.SortOrder order)
    }

    class AnomalyRegistryTableModel {
        -List[TimestampAnomalyRecord] _items
        +set_items(Tuple[TimestampAnomalyRecord, ...])
        +get_item(int row)
        +sort(int column, Qt.SortOrder order)
    }

    class CollectionDistributionTableModel {
        -List[CollectionDistributionItem] _items
        +set_items(Tuple[CollectionDistributionItem, ...])
        +get_item(int row)
        +sort(int column, Qt.SortOrder order)
    }

    QAbstractTableModel <|-- SessionSummaryTableModel
    QAbstractTableModel <|-- CourseCatalogTableModel
    QAbstractTableModel <|-- CourseActivityTableModel
    QAbstractTableModel <|-- FailureHotspotsTableModel
    QAbstractTableModel <|-- AnomalyRegistryTableModel
    QAbstractTableModel <|-- CollectionDistributionTableModel
```

### 4.1 Table Specifications & Column Layouts:

| Model Class | Tab View | Column Headers | Default Sorting | Tie-Breaker |
|---|---|---|---|---|
| `SessionSummaryTableModel` | Tab 2: Session Performance | `["ID", "Type", "Status", "Started", "Completed", "Duration", "Requested", "Launched", "Failed", "Skipped", "Batch Size", "Delay"]` (12 cols) | Started `DESC` | `ID DESC` |
| `CourseCatalogTableModel` | Tab 3: Course Insights (Catalog) | `["Slug", "Canonical URL", "Status", "Launches", "First Opened", "Last Opened", "★", "Tags", "Notes"]` (9 cols) | Last Opened `DESC` | `Canonical URL ASC` |
| `CourseActivityTableModel` | Tab 3: Course Insights (Activity) | `["Canonical URL", "Period Launches", "Period Failures", "Last Launched"]` (4 cols) | Launches `DESC` | `Canonical URL ASC` |
| `FailureHotspotsTableModel` | Tab 3: Course Insights (Hotspots) | `["Canonical URL", "Failure Count", "Latest Failure At", "Latest Error Message"]` (4 cols) | Failure Count `DESC` | `Latest Failure At DESC, Canonical URL ASC` |
| `AnomalyRegistryTableModel` | Anomaly Audit Panel (§4.7) | `["Table", "Column", "Row ID", "Raw Value", "Anomaly Code", "Diagnostic Message"]` (6 cols) | Row ID `ASC` | `Table ASC, Column ASC` |
| `CollectionDistributionTableModel`| Tab 4: Tags & Collections | `["Collection ID", "Collection Name", "Course Count"]` (3 cols) | Course Count `DESC` | `Collection Name ASC` |

### 4.2 Data Role & Formatting Contract:
1. `Qt.ItemDataRole.DisplayRole`:
   - Dates formatted in human-readable local time according to `context.reporting_tz`.
   - Durations formatted as `"Xm Ys"` or `"-"` if interrupted/skewed (`None`).
   - Percentages formatted as `"XX.X%"`.
   - None / NULL strings displayed cleanly as `"-"` or `""`.
2. `Qt.ItemDataRole.TextAlignmentRole`:
   - Numeric columns (IDs, counts, durations, percentages) right-aligned: `Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter`.
   - Text columns (URLs, slugs, error messages) left-aligned: `Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter`.
   - Status, favorite stars, and anomaly codes centered: `Qt.AlignmentFlag.AlignCenter`.
3. `Qt.ItemDataRole.ForegroundRole`:
   - Status colors: Emerald green (`#10b981`) for completed/opened, rose red (`#f87171`) for failed, amber (`#fbbf24`) for skipped/interrupted.
   - Anomaly codes highlighted in amber or red brush.
4. `Qt.ItemDataRole.ToolTipRole`:
   - Full canonical URLs, unformatted raw timestamps, and unabbreviated error messages surfaced in tooltips.

### 4.3 Model Reset & Index Safety Protocol:
```python
def set_items(self, items: Sequence[T]) -> None:
    self.beginResetModel()
    self._items = list(items)
    self.endResetModel()

def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
    if not index.isValid() or not (0 <= index.row() < len(self._items)):
        return None
    # ... column dispatch ...
```

---

## 5. Asynchronous Coordinator & Background Worker Architecture

```mermaid
sequenceDiagram
    autonumber
    participant UI as Dashboard UI (Main Thread)
    participant Coord as AnalyticsCoordinator (Main Thread)
    participant Worker as AnalyticsCoordinatorWorker (QThread)
    participant Engine as SQLite WAL Engine (Reader Thread)

    UI->>Coord: refresh(context)
    Note over Coord: generation += 1 (e.g. Gen 1)<br>Cancel active worker if running
    Coord->>Worker: start()
    Worker-->>Coord: snapshot_started(Gen 1)
    Worker->>Engine: Open Read-Only Connection (mode=ro, busy_timeout=10.0)
    Worker->>Engine: BEGIN DEFERRED; SELECT 1 FROM schema_meta;
    Note over Engine: WAL read-mark M0 pinned!
    Worker-->>Coord: progress_updated(Gen 1, 1, 8, "KPI Summary")
    Worker->>Engine: Execute KPI Queries (reads from M0)
    Note over Worker: Check is_cancelled()
    Worker-->>Coord: progress_updated(Gen 1, 2, 8, "Launch Velocity")
    Worker->>Engine: Execute Trend Queries (reads from M0)
    Note over Worker: Check is_cancelled()
    Worker-->>Coord: progress_updated(Gen 1, 8, "Multi-Column Audit")
    Worker->>Engine: Execute Streaming Anomaly Audit
    Worker->>Engine: COMMIT; (releases read-mark M0)
    Worker->>Engine: Close Connection
    Worker-->>Coord: snapshot_ready(Gen 1, snapshot_dto)
    Note over Coord: Check gen == current_generation (Gen 1 == 1: ACCEPT)
    Coord-->>UI: data_loaded(snapshot_dto)
    Note over UI: Reset & populate table models<br>Render KPI cards & canvas charts
```

### 5.1 `AnalyticsCoordinatorWorker` API & Signal Contract
Inherits from `PySide6.QtCore.QThread`:

```python
class AnalyticsCoordinatorWorker(QThread):
    # Signal contracts
    snapshot_started = Signal(int)                          # generation
    progress_updated = Signal(int, int, int, str)           # generation, step, total_steps, description
    snapshot_ready = Signal(int, object)                    # generation, AnalyticsDashboardSnapshot
    snapshot_failed = Signal(int, str, str, int)            # generation, error_msg, error_tier, raw_code
    snapshot_cancelled = Signal(int)                        # generation

    def __init__(
        self,
        service: AnalyticsService,
        context: AnalyticsContext,
        generation: int,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._context = context
        self._generation = generation
        self._cancel_event = threading.Event()
```

### 5.2 The 8-Step Unified Execution Pipeline inside `run()`:
1. **Connection Establishment:**
   Opens dedicated thread-local read-only connection via `sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10.0)`. Sets `PRAGMA query_only = ON;`.
2. **Snapshot Pinning:**
   Executes `BEGIN DEFERRED;` followed by `SELECT 1 FROM schema_meta LIMIT 1;`. Pins WAL read-mark $M_0$.
3. **Cancellation Checkpoint 1:**
   Evaluates `self._cancel_event.is_set()`. If set $\rightarrow$ `ROLLBACK;`, emit `snapshot_cancelled(gen)`, return.
4. **Intra-Snapshot Format Eligibility Audit:**
   Audits timestamp columns under $M_0$ snapshot to derive fast-path authorization.
5. **Sequential Tab Data Extraction (reads from $M_0$):**
   - Step 1: KPI Summary & Event Partition Verification
   - Step 2: Daily Launch Velocity
   - Step 3: Day-of-Week Distribution
   - Step 4: Session Metrics & Session Detail Rows
   - Step 5: Failure Hotspots & Latest Error Messages
   - Step 6: Course Master Catalog & Period Activity Rows
   - Step 7: Collection Distribution (Zero Double-Counting)
   - Step 8: Multi-Column Global Anomaly Audit across 7 tables / 11 columns
   *Evaluates `self._cancel_event.is_set()` before and after every query step.*
6. **Transaction Teardown:**
   Executes `COMMIT;` (or `ROLLBACK;` on error/cancellation) to immediately release WAL read-mark. Closes cursor and connection in `finally:` block.
7. **Snapshot Packaging & Emission:**
   Constructs frozen `AnalyticsDashboardSnapshot` and emits `snapshot_ready(gen, snapshot)`.
8. **Exception Handling & Retry Lifecycle:**
   Catches exceptions and evaluates the 9-step WAL decision procedure:
   - If allowlisted Tier 1 (`raw_code in (5, 261, 517, 773)`) and attempt 1: backoff 500ms, close connection, instantiate fresh connection, retry once.
   - If retry fails or Tier 2–7 error: emit `snapshot_failed(gen, msg, tier, raw_code)`.

---

## 6. Thread Ownership, Cancellation & Stale-Result Suppression

### 6.1 Monotonic Generation Tracking (Staleness Suppression):
To prevent a slow, outdated query from replacing data from a newer filter selection:

```mermaid
sequenceDiagram
    autonumber
    participant UI as Dashboard UI
    participant Coord as AnalyticsCoordinator
    participant Worker1 as Worker Gen 1 (Slow 30-Day Query)
    participant Worker2 as Worker Gen 2 (Fast 7-Day Query)

    UI->>Coord: refresh(30-Days) -> Gen 1
    Coord->>Worker1: start()
    Note over Worker1: Executing large 30-day scan...
    
    UI->>Coord: refresh(7-Days) -> Gen 2
    Note over Coord: Increment generation to Gen 2!<br>worker1.cancel()
    Coord->>Worker2: start()
    
    Worker2-->>Coord: snapshot_ready(Gen 2, data_7day)
    Note over Coord: Gen 2 == current_generation (2 == 2)<br>EMIT data_loaded!
    Coord-->>UI: data_loaded(data_7day)
    
    Worker1-->>Coord: snapshot_ready(Gen 1, data_30day)
    Note over Coord: Gen 1 != current_generation (1 != 2)<br>SILENTLY DISCARDED!
```

### 6.2 Implementation in `AnalyticsCoordinator`:
```python
class AnalyticsCoordinator(QObject):
    data_loaded = Signal(object)             # AnalyticsDashboardSnapshot
    error_occurred = Signal(str, str, int)    # error_msg, error_tier, raw_code
    progress_changed = Signal(int, int, str)  # step, total_steps, description
    load_cancelled = Signal()

    def __init__(self, service: AnalyticsService, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._service = service
        self._current_generation: int = 0
        self._active_worker: Optional[AnalyticsCoordinatorWorker] = None

    def refresh(self, context: AnalyticsContext) -> int:
        self._current_generation += 1
        gen = self._current_generation

        if self._active_worker and self._active_worker.isRunning():
            self._active_worker.cancel()
            # Disconnect to ensure zero stale signals arrive
            try:
                self._active_worker.snapshot_ready.disconnect()
                self._active_worker.snapshot_failed.disconnect()
            except RuntimeError:
                pass

        worker = AnalyticsCoordinatorWorker(self._service, context, gen)
        self._active_worker = worker

        worker.snapshot_ready.connect(self._on_snapshot_ready)
        worker.snapshot_failed.connect(self._on_snapshot_failed)
        worker.progress_updated.connect(self._on_progress_updated)
        worker.snapshot_cancelled.connect(self._on_snapshot_cancelled)

        worker.start()
        return gen

    def _on_snapshot_ready(self, gen: int, snapshot: AnalyticsDashboardSnapshot) -> None:
        if gen != self._current_generation:
            return  # Stale result suppressed
        self.data_loaded.emit(snapshot)

    def _on_snapshot_failed(self, gen: int, msg: str, tier: str, code: int) -> None:
        if gen != self._current_generation:
            return  # Stale error suppressed
        self.error_occurred.emit(msg, tier, code)

    def shutdown(self, timeout_ms: int = 2000) -> None:
        """Cleanly cancel and reap worker thread upon UI close."""
        if self._active_worker and self._active_worker.isRunning():
            self._active_worker.cancel()
            if not self._active_worker.wait(timeout_ms):
                self._active_worker.terminate()
                self._active_worker.wait(500)
            self._active_worker = None
```

---

## 7. Integration Risks & Defensive Safeguards

| # | Risk Area | Failure Mechanism | Architectural Safeguard |
|---|---|---|---|
| 1 | **Qt Thread Affinity** | Creating SQLite objects on UI thread and querying on worker thread, or updating QWidgets directly from worker thread. | SQLite connections and cursors are created and destroyed strictly within `AnalyticsCoordinatorWorker.run()`. Cross-thread notifications use Qt Queued Signals (`snapshot_ready`). Models exist on UI thread and are populated only when signals arrive. |
| 2 | **SQLite Connection-per-Thread** | Passing `sqlite3.Connection` across threads causes `sqlite3.ProgrammingError`. | Complete prohibition of cross-thread connection sharing. Each worker instantiates a thread-local connection via `sqlite3.connect()`. |
| 3 | **Database Access on UI Thread** | Calling database queries in `QAbstractTableModel.data()` freezes the GUI event loop. | Models are purely in-memory buffers storing immutable DTOs. Zero SQL queries exist within table models. |
| 4 | **Stale Asynchronous Results** | Quick successive filter changes cause out-of-order completions where stale data overwrites new data. | Strict Monotonic Generation Tracking (`_current_generation`). Coordinator discards any signal where `generation != self._current_generation`. |
| 5 | **Dangling Worker Threads** | Closing the dashboard dialog leaves the worker thread running in background, holding database locks. | `AnalyticsCoordinator.shutdown()` sets cancellation event and executes `worker.wait(2000)`. Dialog `closeEvent()` invokes `shutdown()` before widget destruction. |
| 6 | **Deterministic Pagination & Sorting** | Mixed timestamp precision causes row jumping or inverted order across page boundaries. | Sorting uses exact integer epoch microseconds (`epoch_us`) with explicit deterministic tie-breakers (`id DESC` for events/sessions, `canonical_url ASC` for courses). |
| 7 | **WAL Lock Contention** | Writer commit coincides with reader startup. | Read-only connection specifies `busy_timeout=10.0s`. Transient contention qualifies for exactly 1 retry after 500ms backoff under authoritative allowlist `(5, 261, 517, 773)`. Tiers 2–7 fail closed immediately. |

---

## 8. Temporary-Database Test Strategy (`test_analytics_models.py`)

All tests will execute strictly against disposable SQLite databases created in `tmp_path`. Direct access to production database is strictly prohibited.

```mermaid
flowchart TD
    subgraph TestSuite ["tests/test_link_manager/test_analytics_models.py"]
        T1["Test 1: Immutable DTO Invariants & Validation"]
        T2["Test 2: Virtualized Table Model Formatting & Roles"]
        T3["Test 3: Model Index Bounds & Reset Protocol"]
        T4["Test 4: Deterministic Model Sorting & Tie-Breaking"]
        T5["Test 5: Async Worker Single-Transaction Execution"]
        T6["Test 6: Monotonic Generation & Staleness Suppression"]
        T7["Test 7: Cooperative Cancellation & WAL Release"]
        T8["Test 8: SQLite Error Classification & Tier 1 Retry"]
        T9["Test 9: Clean Thread Shutdown on Coordinator Teardown"]
    end

    TmpDB[("Disposable tmp_path Database")] --> T5
    TmpDB --> T6
    TmpDB --> T7
    TmpDB --> T8
    TmpDB --> T9
```

### Test Specifications:
1. `test_analytics_context_validation`:
   - Asserts naive datetimes raise `ValueError`.
   - Asserts start > end raises `ValueError`.
   - Asserts frozen immutability prevents setting attributes.
2. `test_dashboard_snapshot_dto_immutability`:
   - Asserts `dataclasses.FrozenInstanceError` when attempting to modify attributes.
   - Asserts `tuple` collection type enforcement.
   - Asserts mutual exclusivity check `total == opened + unopened`.
3. `test_virtualized_table_models_contract`:
   - Tests row/column counts across all 6 models with populated and empty datasets.
   - Asserts `data(index, DisplayRole)` formats dates, durations, percentages, and blanks correctly.
   - Asserts `data(index, TextAlignmentRole)` aligns numbers right, text left, status center.
   - Asserts `data(index, ForegroundRole)` returns appropriate QColors for status codes.
   - Asserts invalid index (`row=-1`, `row=9999`) safely returns `None`.
4. `test_model_sorting_deterministic`:
   - Tests sorting on every column in ascending and descending order.
   - Asserts deterministic tie-breaking on identical timestamps.
5. `test_async_worker_snapshot_lifecycle`:
   - Runs `AnalyticsCoordinatorWorker` against a populated `tmp_path` database.
   - Verifies `snapshot_started`, `progress_updated`, and `snapshot_ready` signals fire in order.
   - Confirms all tabs in snapshot are populated from the same frozen database state.
6. `test_generation_tracking_suppresses_stale_results`:
   - Simulates two rapid refreshes (Gen 1 and Gen 2).
   - Completes Gen 1 after Gen 2, verifying `AnalyticsCoordinator` emits `data_loaded` ONLY for Gen 2.
7. `test_worker_cancellation_releases_wal_read_mark`:
   - Starts worker, calls `cancel()` mid-flight.
   - Verifies `snapshot_cancelled` is emitted.
   - Verifies worker thread exits cleanly and database connection is closed.
8. `test_worker_sqlite_busy_retry_and_error_tiers`:
   - Simulates `SQLITE_BUSY` (773) $\rightarrow$ verifies 1 retry after 500ms backoff.
   - Simulates `SQLITE_READONLY_DIRECTORY` (1544) $\rightarrow$ verifies 0 retries and Tier 3 error signal.
9. `test_coordinator_shutdown_terminates_thread`:
   - Starts long-running worker.
   - Calls `coordinator.shutdown(timeout_ms=1000)`.
   - Asserts worker thread is terminated and no longer running.

---

## 9. Ordered Implementation Steps (Post-Approval Sequence)

```mermaid
graph TD
    Step1["Step 1: Create src/udemy_link_manager/ui/analytics_models.py<br>(Define Immutable DTOs & Validation)"] --> Step2["Step 2: Implement 6 Virtualized QAbstractTableModel Classes<br>(Formatting, Roles, Sorting, Reset Protocol)"]
    Step2 --> Step3["Step 3: Implement AnalyticsCoordinatorWorker (QThread)<br>(Single-Transaction Pipeline, Cancellation, Error Tiers)"]
    Step3 --> Step4["Step 4: Implement AnalyticsCoordinator (QObject)<br>(Generation Tracking, Staleness Suppression, Shutdown)"]
    Step4 --> Step5["Step 5: Create tests/test_link_manager/test_analytics_models.py<br>(Comprehensive Unit & Integration Test Suite)"]
    Step5 --> Step6["Step 6: Execute Targeted & Full Regression Verification<br>(test_analytics_models.py, test_analytics.py, full repo)"]
    Step6 --> Step7["Step 7: Verify Production Baseline Hashes & Publish Milestone 2 Report"]
```

---

## 10. Verification Checklist & Stop Condition

### Milestone 2 Verification Deliverables:
- [ ] `src/udemy_link_manager/ui/analytics_models.py` syntax-compiles cleanly (`py_compile`).
- [ ] `tests/test_link_manager/test_analytics_models.py` passes 100% of unit & integration tests.
- [ ] Existing Milestone 1 test suite (`tests/test_link_manager/test_analytics.py`) passes 22 of 22 tests.
- [ ] Complete repository test suite passes without regressions ($\ge 298$ passing tests).
- [ ] Scraper self-test (`main.py --test`) passes all 25 tests.
- [ ] Offline launcher smoke test (`open_link_manager.py --test`) passes with zero production DB mutation.
- [ ] All 5 protected production baseline files remain 100% hash-identical:
  * `data/state/opened_links.sqlite3`: `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C`
  * `data/urls/udemy_links.txt`: `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B`
  * `data/urls/latest_run_links.txt`: `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855`
  * `data/checkpoints/seen_messages.json`: `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE`
  * `dist/udemy_coupon_scraper_hardened.zip`: `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4`

---

### Stop Condition:
# **PLAN COMPLETE — EXECUTION HALTED**
# **AWAITING USER REVIEW & EXPLICIT APPROVAL BEFORE IMPLEMENTING MILESTONE 2**
