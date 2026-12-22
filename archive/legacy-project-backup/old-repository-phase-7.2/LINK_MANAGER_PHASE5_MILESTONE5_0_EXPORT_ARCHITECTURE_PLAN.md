# Link Manager — Phase 5, Milestone 5.0
## Analytics Export & Reporting Architecture Inspection and Implementation Plan

**Date**: November 26, 2026  
**Auditor**: Antigravity Assistant  
**Milestone**: Phase 5, Milestone 5.0 (Architecture Inspection & Implementation Plan)  
**Status**: Complete (Strictly Read-Only Planning)  

---

## 1. Executive Summary

Milestone 5.0 initiates Phase 5, Milestone 5 (Analytics Export & Reporting) with a comprehensive, strictly read-only architecture inspection of the Udemy Link Manager analytics engine, UI presentation layer, data contracts, and dependency environment.

### Core Architectural Discoveries:
1. **Zero New Dependencies Required for PDF Generation**:
   Inspection of the Python 3.12 environment confirmed that `reportlab`, `fpdf2`, and `weasyprint` are not installed. However, `PySide6.QtGui.QPdfWriter`, `PySide6.QtGui.QPainter`, `PySide6.QtGui.QPageSize`, and `PySide6.QtGui.QImage` are already fully available and operational. Furthermore, our offscreen rendering tests confirmed that existing `QPainter`-based chart widgets (`DailyVelocityBarChart`, `DayOfWeekDistributionChart`, `SessionLifecycleDistributionChart`, `CollectionDistributionChart`) can render directly to `QImage` offscreen via `chart.render(img)` and be drawn onto `QPdfWriter` canvases without WebEngine, browser automation, or third-party PDF libraries.
2. **Authoritative Data Contract**:
   `AnalyticsDashboardSnapshot` (produced by `AnalyticsService.fetch_dashboard_snapshot()`) already aggregates all 8 analytical query domains under a single atomic, read-only SQLite transaction with connection pinning in WAL mode. Consuming this existing snapshot ensures 100% consistency between on-screen metrics and exported files, eliminating query tearing and race conditions.
3. **Multi-Table CSV Packaging**:
   An analytics snapshot comprises 9 disjoint relational entities (KPI summary, daily velocity, day-of-week breakdown, session details, failure hotspots, course catalog, course activity, collections, and timestamp anomalies). Serializing these into a single monolithic CSV causes severe schema mixing. The optimal architecture generates a standardized ZIP archive (`analytics_export_<timestamp>.zip`) containing individual UTF-8 BOM (`utf-8-sig`) CSV tables, alongside metadata.
4. **Formula Injection Neutralization**:
   To protect end users opening CSV exports in Microsoft Excel or LibreOffice, all string cells beginning with formula trigger characters (`=`, `+`, `-`, `@`, `\t`, `\r`) are sanitized by prefixing with a single quote (`'`), neutralizing spreadsheet formula execution while preserving literal content.
5. **Deterministic JSON Serialization**:
   JSON export serializes the snapshot into a versioned (`"schema_version": "1.0.0"`), UTC-normalized document with deterministic key ordering, full metadata traceability, and atomic file generation via temporary file replacement.

**Milestone 5.0 Scope Commitment**: This milestone is strictly an inspection and planning document. Zero source code, tests, or database files have been created or modified.

---

## 2. Inspected Source Files and Hashes

All candidate source and test files were inspected in their current baseline state:

| File Path | Size (Bytes) | SHA-256 Checksum | Purpose in Milestone 5 |
| :--- | :--- | :--- | :--- |
| `src/udemy_link_manager/services/analytics_service.py` | 92,645 | `D5CDEA5DAB89B7C3B837E7110D0A0F2CD66E17A9838EE37D086DC27C0AA3410C` | Authoritative source of analytics DTOs and query aggregation |
| `src/udemy_link_manager/services/export_service.py` | 2,338 | `21791004F81E478037E9936701C9C433539C91E98FFDDAC046A7BC74C4140175` | Existing LinkItem text/CSV export utility |
| `src/udemy_link_manager/ui/analytics_models.py` | 39,449 | `00E52E8D44E32183A00E465EAD31E9AE2C25240D53C1B5C40F2474B9946C16D8` | Qt table models, coordinator, and worker lifecycle |
| `src/udemy_link_manager/ui/analytics_charts.py` | 51,251 | `57A714CA60675FC2A6B7CC52D8815472D4CEC5370F9ED112D75ED520850D0AA5` | QPainter-based vector charts reusable for PDF export |
| `src/udemy_link_manager/ui/analytics_dialog.py` | 33,663 | `80509159E273B3CA3A9D794D521C2498223E38F5D78363B311D685978711D78E` | Dialog shell hosting export actions and progress display |
| `src/udemy_link_manager/ui/main_window.py` | 52,604 | `04A2B04FB5C2C65C89BF68340D5853D413E71414CAC5AE22C39715CA7D9F2B38` | Main application window launching the analytics dashboard |

---

## 3. Existing Analytics DTO & Data Contract Inventory

Every export format must faithfully serialize the public fields defined in `src/udemy_link_manager/services/analytics_service.py`. No metrics may be fabricated or reinterpreted.

### A. Snapshot & Context DTOs
* **`AnalyticsContext`**:
  * `snapshot_utc` (`datetime`): UTC timestamp when the snapshot was initiated. Directly stored.
  * `reporting_tz` (`ZoneInfo`): Local timezone used for calendar date grouping. Directly stored.
  * `date_range_start_utc` (`Optional[datetime]`): Filter lower bound in UTC, or `None` for all-time.
  * `date_range_end_utc` (`Optional[datetime]`): Filter upper bound in UTC, or `None` for all-time.
  * `session_type_filter` (`Optional[str]`): Session type filter (`manual`, `batch`, `reopen`), or `None`.
* **`AnalyticsDashboardSnapshot`**:
  * Root container holding `context`, `kpi`, `daily_velocity`, `day_of_week`, `session_metrics`, `sessions`, `failure_hotspots`, `course_catalog`, `course_activity`, `collection_distribution`, `anomaly_audit`, `generation` (`int`), and `elapsed_ms` (`float`).

### B. Analytical Metric DTOs
* **`KpiSummary`**:
  * `total_courses` (`int`): Total courses in `opening_history`. Stored.
  * `opened_courses` (`int`): Courses with at least one launch request. Stored.
  * `unopened_courses` (`int`): Courses remaining unopened. Stored.
  * `starred_courses` (`int`): Courses marked as favorite. Stored.
  * `launch_requests` (`int`): Total launch request events dispatched. Stored.
  * `failed_launches` (`int`): Total failed launch attempts. Stored.
  * `legacy_count` (`int`): Pre-v2 legacy events without status. Stored.
  * `skipped_count` (`int`): Courses skipped by user. Stored.
  * `anomaly_count` (`int`): Flagged timestamp anomalies. Stored.
  * `dispatch_rate` (`float`): Derived: `launch_requests / (launch_requests + failed_launches) * 100.0`.
* **`DailyVelocityItem`**:
  * `date_str` (`str`): Date in `YYYY-MM-DD` formatted in `reporting_tz`. Stored.
  * `launch_requests` (`int`): Launch requests on that day. Stored.
  * `failed_launches` (`int`): Failed launches on that day. Stored.
* **`DayOfWeekMetric`**:
  * `day_index` (`int`): Day index `0` (Monday) to `6` (Sunday). Stored.
  * `day_name` (`str`): Localized day name (`Monday`..`Sunday`). Derived.
  * `launch_requests` (`int`): Total launch requests for this weekday. Stored.
  * `failed_launches` (`int`): Total failures for this weekday. Stored.
  * `percentage` (`float`): Proportion of weekly volume. Derived.
* **`SessionSummaryMetrics`**:
  * `total_sessions` (`int`): Count of all recorded sessions. Stored.
  * `completed_sessions` (`int`): Sessions with status `completed`. Stored.
  * `stopped_sessions` (`int`): Sessions with status `stopped`. Stored.
  * `interrupted_sessions` (`int`): Sessions with status `interrupted`. Stored.
  * `in_progress_sessions` (`int`): Sessions with status `in_progress`. Stored.
  * `other_sessions` (`int`): Sessions with unclassified status. Stored.
  * `avg_duration_seconds` (`Optional[float]`): Mean duration across completed sessions. Derived.
  * `avg_configured_batch_size` (`float`): Mean batch size configured. Derived.
  * `avg_actual_attempted` (`float`): Mean actual items processed per session. Derived.
  * `total_requested` (`int`), `total_launched` (`int`), `total_failed` (`int`), `total_skipped` (`int`): Sum totals. Stored.
* **`SessionDetailItem`**:
  * `session_id` (`int`): Primary key. Stored.
  * `session_type` (`str`): Session classification (`manual`, `batch`, `reopen`). Stored.
  * `status` (`str`): Five-category status (`completed`, `stopped`, `interrupted`, `in_progress`, `other`). Stored.
  * `started_at_str` (`str`): ISO-8601 formatted timestamp in `reporting_tz`. Stored.
  * `completed_at_str` (`Optional[str]`): ISO-8601 formatted completion time or `None`. Stored.
  * `duration_seconds` (`Optional[float]`): Elapsed duration or `None`. Derived.
  * `total_requested` (`int`), `total_launched` (`int`), `total_failed` (`int`), `total_skipped` (`int`): Per-session counters. Stored.
  * `batch_size` (`int`), `delay_seconds` (`float`): Session execution configuration. Stored.
* **`FailureHotspotItem`**:
  * `canonical_url` (`str`), `original_url` (`str`): Course identifiers. Stored.
  * `failure_count` (`int`): Total failures recorded for course. Stored.
  * `latest_failure_at` (`str`): ISO-8601 timestamp in `reporting_tz`. Stored.
  * `latest_error_message` (`Optional[str]`): Diagnostic error string. Stored.
  * `latest_epoch_us` (`int`), `latest_id` (`int`): Monotonic ordering keys. Stored.
* **`CourseCatalogItem`**:
  * `canonical_url` (`str`), `original_url` (`str`), `course_slug` (`str`): Identity fields. Stored.
  * `opening_status` (`str`): State machine value (`opened`, `failed`, `remaining`, `skipped`). Stored.
  * `open_count` (`int`): Number of openings. Stored.
  * `first_opened_at` (`str`), `last_opened_at` (`str`): Timestamps. Stored.
  * `is_favorite` (`bool`), `tags` (`str`), `notes` (`str`): User curation metadata. Stored.
* **`CourseActivityItem`**:
  * `canonical_url` (`str`), `original_url` (`str`): Identifiers. Stored.
  * `period_launches` (`int`), `period_failures` (`int`): Metrics within active date range. Stored.
  * `last_launched_at` (`str`), `latest_epoch_us` (`int`): Recency markers. Stored.
* **`CollectionDistributionItem`**:
  * `collection_id` (`int`): Primary key. Stored.
  * `collection_name` (`str`): Display name. Stored.
  * `course_count` (`int`): Member course count. Stored.
* **`TimestampAnomalyRecord` & `GlobalTimestampAuditResult`**:
  * `total_rows_scanned` (`int`), `clean_timestamps_count` (`int`), `informational_deviations_count` (`int`), `anomalies_count` (`int`).
  * `anomalies` (`List[TimestampAnomalyRecord]`): Each item records `table_name` (`str`), `column_name` (`str`), `row_id` (`int`), `raw_value` (`Any`), `anomaly_code` (`str`), and `diagnostic_message` (`str`).

---

## 4. Snapshot Consistency & Execution Strategy

### A. Database Read Transaction Architecture
Inspection of `analytics_service.py` (lines 2028–2160) reveals:
- `fetch_dashboard_snapshot()` executes under a single `BEGIN DEFERRED;` read transaction.
- It pins the transaction mark with `SELECT 1 FROM schema_meta LIMIT 1;`.
- All 8 analytical stages (KPIs, velocity, weekday distribution, session metrics, session details, course catalog/activity, failure hotspots, and collections/anomalies) execute on the exact same read-only SQLite connection.
- A progress handler interrupts execution cooperatively if cancelled (`cancel_check()`).

### B. Export Consistency Strategy
* **Recommendation**: **Export directly from the dashboard's active snapshot (`self._last_snapshot`)**.
  - **Why**: Re-querying the database at export time could capture newly opened links or background worker events, resulting in an export that disagrees with the cards, charts, and tables visible on the user's screen. Exporting `self._last_snapshot` guarantees exact parity.
  - **Fallback**: If `self._last_snapshot is None` (e.g. headless or script execution), export will call `AnalyticsService.fetch_dashboard_snapshot()` with the desired `AnalyticsContext`.
* **Asynchronous Offloading**:
  - Export serialization and PDF generation will run in a dedicated `AnalyticsExportWorker(QThread)` to ensure the GUI thread remains responsive during large file writes (10,000+ courses) or image rasterization.
  - Progress updates (`export_progress: Signal(int, str)`) will update `AnalyticsDashboardDialog.progress_bar` and `lbl_status`.

---

## 5. CSV Export Architecture

### A. Multi-Table Packaging vs. Single File
Because the analytics snapshot contains multiple relational entities of varying shapes, exporting everything into one flat CSV creates severe column collisions.

**Architectural Design**:
1. **Primary Output Format: Multi-Table ZIP Package (`.zip`)**:
   When the user selects "Export CSV Package (*.zip)", the service writes a single `.zip` file containing individual CSV files:
   - `kpi_summary.csv` (1 row of top-level metrics)
   - `daily_velocity.csv` (`date_str`, `launch_requests`, `failed_launches`)
   - `day_of_week_distribution.csv` (`day_index`, `day_name`, `launch_requests`, `failed_launches`, `percentage`)
   - `sessions_detail.csv` (Full session history table)
   - `failure_hotspots.csv` (Course failure hotspots with error messages)
   - `course_catalog.csv` (Full course catalog, status, tags, notes)
   - `course_activity.csv` (Period activity metrics)
   - `collection_distribution.csv` (Collections and course counts)
   - `timestamp_anomalies.csv` (Full anomaly audit registry)
   - `export_metadata.txt` (Snapshot generation time, reporting timezone, date range)
2. **Focused Table CSV (`.csv`)**:
   If the user specifically exports a single table (e.g. from the active tab), a single `.csv` file will be generated for that specific entity.

### B. Encoding and Excel Compatibility
- **Encoding**: `utf-8-sig` (UTF-8 with Byte Order Mark `\xEF\xBB\xBF`).
- **Rationale**: Microsoft Excel on Windows defaults to local ANSI code pages for `.csv` files unless a UTF-8 BOM is present. `utf-8-sig` guarantees immediate, correct Unicode rendering of non-Latin course titles, accents, and emojis without prompting the user.

### C. Security: CSV Formula Injection Mitigation
- **Threat**: Untrusted text fields (course titles, error messages, user notes) starting with `=`, `+`, `-`, `@`, `\t`, or `\r` can be executed as DDE formulas by spreadsheet software.
- **Mitigation Implementation**:
  ```python
  def sanitize_csv_value(val: object) -> str:
      if val is None:
          return ""
      s = str(val)
      if s and s[0] in ('=', '+', '-', '@', '\t', '\r'):
          return f"'{s}"
      return s
  ```
  Prepending a single quote `'` forces Excel to treat the cell as raw text, completely preventing formula injection while remaining visually clean.

---

## 6. JSON Export Architecture

### A. Document Schema Definition (`schema_version: "1.0.0"`)
The JSON export produces a single self-contained, human-readable, machine-parsable document:

```json
{
  "schema_version": "1.0.0",
  "metadata": {
    "exporter": "Udemy Link Manager Analytics Engine",
    "exported_at_utc": "2026-11-26T16:20:00Z",
    "database_name": "opened_links.sqlite3",
    "generation": 1,
    "elapsed_ms": 45.2
  },
  "context": {
    "snapshot_utc": "2026-11-26T16:20:00Z",
    "reporting_timezone": "UTC",
    "date_range_start_utc": "2026-10-27T00:00:00Z",
    "date_range_end_utc": "2026-11-26T16:20:00Z",
    "session_type_filter": null
  },
  "kpi_summary": {
    "total_courses": 10482,
    "opened_courses": 2450,
    "unopened_courses": 8032,
    "starred_courses": 142,
    "launch_requests": 2450,
    "failed_launches": 12,
    "legacy_count": 0,
    "skipped_count": 48,
    "anomaly_count": 0,
    "dispatch_rate": 99.51
  },
  "daily_velocity": [ ... ],
  "day_of_week_distribution": [ ... ],
  "session_performance": {
    "summary_metrics": { ... },
    "sessions": [ ... ]
  },
  "failure_hotspots": [ ... ],
  "course_activity": [ ... ],
  "course_catalog": [ ... ],
  "collections": [ ... ],
  "integrity_audit": {
    "total_rows_scanned": 10482,
    "clean_timestamps_count": 10482,
    "informational_deviations_count": 0,
    "anomalies_count": 0,
    "anomalies": []
  }
}
```

### B. Data Representation Rules
1. **Timestamps**: Serialized in ISO-8601 format (`YYYY-MM-DDTHH:MM:SSZ` or with timezone offset).
2. **Numeric Precision**:
   - Integers remain standard JSON numbers (`10482`).
   - Floats are formatted to exact decimal precision (`dispatch_rate`: 2 decimal places, durations: 2 decimal places).
3. **Null Values**: Serialized as literal `null`. Missing data is never coerced to misleading zeros or empty strings.
4. **Deterministic Ordering**: Top-level keys follow a fixed schema hierarchy; dictionaries are serialized with consistent key ordering.
5. **Encoding**: UTF-8 without ASCII escapes (`json.dumps(..., ensure_ascii=False, indent=2)`).

---

## 7. PDF Reporting Architecture

### A. Native PySide6 Qt Engine (`QPdfWriter` + `QPainter`)
Our environment inspection and prototype validation established that **no external PDF libraries are needed**:
- `PySide6.QtGui.QPdfWriter` provides native PDF creation with full vector text and shape drawing.
- Standard page layouts (`QPageSize(QPageSize.PageSizeId.A4)` or `Letter`, `QPageLayout.Orientation.Portrait`) are natively supported.
- System fonts provide full Unicode text rendering (e.g. Cyrillic, CJK, accents).
- Headless execution is supported via `QT_QPA_PLATFORM=offscreen`.

### B. Offscreen Chart Visualization Embedding
The Link Manager charts (`DailyVelocityBarChart`, `DayOfWeekDistributionChart`, `SessionLifecycleDistributionChart`, `CollectionDistributionChart`) inherit from `QWidget` and implement custom `paintEvent` rendering with anti-aliasing.

**Proven Technique**:
```python
# Instantiate chart offscreen, resize, assign data, and render to QImage
chart = DailyVelocityBarChart()
chart.resize(700, 280)
chart.set_data(snapshot.daily_velocity)

img = QImage(700, 280, QImage.Format.Format_ARGB32)
img.fill(0)
chart.render(img)

# Draw image directly onto QPdfWriter canvas
painter.drawImage(dest_rect, img)
```
This renders crisp charts into the PDF matching the desktop UI styling.

### C. Multi-Page Document Layout
* **Page 1 — Executive Summary & Activity Trends**:
  - Title Banner: "Udemy Link Manager — Analytics & Insights Executive Report"
  - Metadata block: Generated date, active date filter, reporting timezone, database name.
  - KPI Summary Block: 5 formatted metric cards (Total Courses, Launch Requests, Failed Launches, Dispatch Rate, Starred Courses).
  - Embedded Chart 1: Daily Velocity Bar Chart.
  - Embedded Chart 2: Day of Week Distribution Chart.
* **Page 2 — Session Performance & Failure Hotspots**:
  - Session Summary Metric Box (completed, stopped, interrupted, avg duration, batch size).
  - Embedded Chart 3: Session Lifecycle Distribution Donut Chart.
  - Top Failure Hotspots Table: Formatted grid with course URL, failure count, last failure time, and error snippet.
* **Page 3 — Collections & Integrity Audit**:
  - Embedded Chart 4: Collection Distribution Chart.
  - Collections Distribution Table (Collection Name, Course Count, Share %).
  - Database Integrity Audit Block: Total rows scanned, clean timestamps, anomalies flagged.
  - Anomaly Audit Table: Formatted grid listing flagged records (or clean audit certificate badge).
* **Header & Footer (All Pages)**:
  - Running header: "Udemy Link Manager — Confidential Analytics Report".
  - Running footer: "Page X of Y | Generated: <timestamp>".

---

## 8. Dashboard UI Integration Design

### A. UI Placement
In `src/udemy_link_manager/ui/analytics_dialog.py`, the footer bar (`_build_footer_bar()`) currently hosts `lbl_footer_info` on the left and `btn_close` on the right.

**Recommended Integration**:
Add an **Export Action Button** with a popup menu immediately preceding `btn_close`:
```
[ lbl_footer_info (expanding) ]  [ ▾ Export Analytics ]  [ Close ]
```
Clicking `Export Analytics` displays a `QMenu`:
1. **Export CSV Package (*.zip)...** (Full multi-table export)
2. **Export JSON Document (*.json)...** (Complete snapshot JSON)
3. **Export PDF Executive Report (*.pdf)...** (Visual multi-page report)

### B. File Dialog & Overwrite Handling
- Uses `QFileDialog.getSaveFileName()` with native file picker.
- Default filename automatically populated:
  - `udemy_analytics_<range>_<YYYYMMDD_HHMMSS>.zip`
  - `udemy_analytics_<range>_<YYYYMMDD_HHMMSS>.json`
  - `udemy_analytics_report_<range>_<YYYYMMDD_HHMMSS>.pdf`
- Extension enforcement: Appends correct extension if omitted by user.
- Overwrite protection: `QFileDialog.Option.DontConfirmOverwrite` is NOT set; the OS file dialog confirms overwrites.

### C. Busy State and User Feedback
- During export execution:
  - `btn_export` and `btn_refresh` are disabled.
  - `progress_bar` is set to visible with progress percentage.
  - `lbl_status` displays e.g. "Generating PDF report...".
- Upon completion:
  - `progress_bar` hides.
  - `lbl_status` displays "Export complete: <filename>".
  - A non-blocking toast or status bar notification informs the user, with an option to open the containing folder.
- On failure:
  - `QMessageBox.critical` presents clear diagnostic details without crashing.

---

## 9. Security, Concurrency, and Data Integrity

1. **Strictly Read-Only Database Invariance**:
   - The export subsystem NEVER connects in writable mode.
   - All underlying database connections use `file:{db_path}?mode=ro` URI format.
   - Zero SQL DDL, zero migrations, zero `INSERT`/`UPDATE`/`DELETE` queries.
2. **Atomic Output Generation**:
   - Files are written to a temporary sibling file (`<target>.tmp.<uuid>`) and flushed to disk before being renamed (`os.replace`) to the final target path.
   - If writing fails or is cancelled, the temporary file is deleted; no corrupt or empty files remain.
3. **Zero Secrets Leakage**:
   - Export documents contain strictly operational metrics, course metadata, and error strings.
   - No scraper credentials, API keys, telegram tokens, or sensitive user environment variables are exported.
4. **Cooperative Cancellation**:
   - `AnalyticsExportWorker` polls `isInterruptionRequested()` during long loops (e.g. catalog row serialization or multi-page rendering).
   - Cancellation cleans up temporary files and leaves the active dashboard unaffected.

---

## 10. Dependency Inventory

| Component | Library Source | Status | Purpose |
| :--- | :--- | :--- | :--- |
| **CSV Serialization** | Python standard library `csv` | Built-in | Generating RFC 4180-compliant CSV rows |
| **ZIP Packaging** | Python standard library `zipfile` | Built-in | Packaging multi-table CSVs and metadata |
| **JSON Serialization** | Python standard library `json` | Built-in | Deterministic JSON document serialization |
| **PDF Generation** | `PySide6.QtGui.QPdfWriter` | Installed | Native vector/raster PDF rendering engine |
| **PDF Canvas Painting** | `PySide6.QtGui.QPainter` | Installed | Text layout, table grids, headers/footers |
| **Offscreen Chart Rasterization** | `PySide6.QtGui.QImage` | Installed | Offscreen rendering of existing chart widgets |
| **Date & Timezone** | Python standard library `datetime`, `zoneinfo` | Built-in | ISO-8601 conversion and timezone localization |
| **Thread Offloading** | `PySide6.QtCore.QThread` | Installed | Asynchronous export execution without GUI blocking |

**Conclusion**: Zero new packages or third-party dependencies are required.

---

## 11. Proposed Implementation Milestone Breakdown

```
Phase 5 Milestone 5 Roadmap:
  M5.0: Architecture Inspection & Implementation Plan (Current - Read-Only)
    ↓
  M5.1: CSV Analytics Export Service & Multi-Table Package
    ↓
  M5.2: JSON Analytics Export Service & Schema Contract
    ↓
  M5.3: PDF Analytics Reporting Engine (QPdfWriter & Charts)
    ↓
  M5.4: Analytics Dashboard UI Export Integration & Asynchronous Worker
    ↓
  M5.5: Cross-Format Reconciliation, Full Regression & Final Acceptance
```

### Milestone 5.1: CSV Analytics Export Service & Multi-Table Package
* **Objective**: Implement `AnalyticsCsvExporter` to export snapshot data to individual CSV tables and a multi-table ZIP package with UTF-8 BOM and formula injection protection.
* **Files Created/Modified**:
  - `src/udemy_link_manager/services/analytics_export_service.py` (New)
  - `tests/test_link_manager/test_analytics_csv_export.py` (New)
* **Focused Tests**:
  - Multi-table ZIP creation and table completeness.
  - UTF-8 BOM encoding verification.
  - Formula injection sanitization on untrusted strings (`=`, `+`, `-`, `@`).
  - Empty snapshot handling.
  - Atomic writing and cleanup on failure.
* **Acceptance Criteria**: All 9 tables correctly formatted; Excel opens files without encoding artifacts or formula warnings; 100% tests pass.

### Milestone 5.2: JSON Analytics Export Service & Schema Contract
* **Objective**: Implement `AnalyticsJsonExporter` to serialize `AnalyticsDashboardSnapshot` into a versioned (`1.0.0`), deterministic JSON document.
* **Files Created/Modified**:
  - `src/udemy_link_manager/services/analytics_export_service.py` (Extend)
  - `tests/test_link_manager/test_analytics_json_export.py` (New)
* **Focused Tests**:
  - JSON schema conformance and structure validation.
  - UTC ISO-8601 formatting for timestamps.
  - Numeric precision and null representation.
  - Deterministic key ordering.
  - Atomic write and permission error handling.
* **Acceptance Criteria**: Validated against standard schema; zero data loss; round-trip deserialization preserves all values.

### Milestone 5.3: PDF Analytics Reporting Engine
* **Objective**: Implement `AnalyticsPdfExporter` using `QPdfWriter` and `QPainter` to generate a 3-page executive report with embedded chart visualizations.
* **Files Created/Modified**:
  - `src/udemy_link_manager/services/analytics_pdf_exporter.py` (New)
  - `tests/test_link_manager/test_analytics_pdf_export.py` (New)
* **Focused Tests**:
  - Multi-page document generation in offscreen headless mode.
  - Offscreen chart rasterization and placement.
  - Running headers, footers, and page numbering.
  - Unicode character rendering.
  - Empty table and zero-anomaly representation.
* **Acceptance Criteria**: Crisp visual rendering; valid PDF format readable by standard PDF viewers; zero external library dependencies.

### Milestone 5.4: Analytics Dashboard UI Export Integration
* **Objective**: Integrate export menu, file dialogs, and asynchronous worker into `AnalyticsDashboardDialog`.
* **Files Created/Modified**:
  - `src/udemy_link_manager/ui/analytics_dialog.py` (Modified)
  - `src/udemy_link_manager/ui/analytics_models.py` (Add `AnalyticsExportWorker`)
  - `tests/test_link_manager/test_analytics_dialog_export_ui.py` (New)
* **Focused Tests**:
  - Export menu action triggers and default filename resolution.
  - Asynchronous background worker execution without GUI freezing.
  - Progress updates and status feedback.
  - Error dialog presentation on write failure.
  - Cancellation handling.
* **Acceptance Criteria**: Seamless user experience; UI remains 100% responsive during large exports; zero child widget leaks.

### Milestone 5.5: Cross-Format Reconciliation, Full Regression & Final Acceptance
* **Objective**: Perform cross-format verification (CSV vs. JSON vs. PDF values), full test suite regression, and final Phase 5 project acceptance audit.
* **Files Created/Modified**:
  - `tests/test_link_manager/test_analytics_cross_format_reconciliation.py` (New)
  - Final audit reports
* **Focused Tests**:
  - Value reconciliation across CSV, JSON, and PDF for identical snapshots.
  - Full regression execution across all 26 test suites (420+ tests).
  - Protected baseline integrity verification.
* **Acceptance Criteria**: 100% test pass rate; identical metrics across all formats; zero protected baseline modifications.

---

## 12. Performance and Scalability Analysis

| Domain | Scalability Limit | Proposed Mitigation |
| :--- | :--- | :--- |
| **Course Catalog (10,000+ items)** | High memory usage during string building | Stream rows directly to CSV / JSON files in batches rather than building full in-memory strings. |
| **PDF Generation (Chart Rasterization)** | CPU time (100–500ms per chart) | Execute all chart rendering and PDF page assembly inside `AnalyticsExportWorker(QThread)`. |
| **Disk I/O Latency** | Slow network drives / USB storage | Write atomically to local temporary file first, then perform single file replacement. |
| **Cancelled Exports** | Lingering temporary files on disk | Worker implements `try...finally` block that removes temporary files if cancelled or failed. |

---

## 13. Protected Production Baselines Hash Comparison

All five authoritative production baseline files were inspected and verified in Milestone 5.0:

| File Path | Authoritative Size | Measured Size | Authoritative SHA-256 | Measured SHA-256 | Verification Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `data/urls/udemy_links.txt` | 661,634 B | 661,634 B | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **PASS (Intact)** |
| `data/urls/latest_run_links.txt` | 0 B | 0 B | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **PASS (Intact)** |
| `data/checkpoints/seen_messages.json` | 129,853 B | 129,853 B | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **PASS (Intact)** |
| `data/state/opened_links.sqlite3` | 106,496 B | 106,496 B | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **PASS (Intact)** |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 B | 299,041 B | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **PASS (Intact)** |

---

## 14. Explicit Stop Statement

**Milestone 5.0 is an architecture inspection and implementation plan only.**  
Zero source code files, tests, configurations, or databases have been created or modified. Implementation of Milestone 5.1 is pending user authorization.
