# LINK MANAGER — PHASE 6.0
# Discovery, Requirements & Scope Definition Audit Proposal

**Project**: Udemy & Telegram — Link Manager  
**Milestone**: Phase 6, Milestone 6.0 (Discovery and Planning)  
**Author**: Senior Software Engineering & Architecture Audit  
**Date**: November 28, 2026  
**Status**: Comprehensive Discovery Proposal & Planning Recommendation  
**Operating Mode**: STRICT READ-ONLY INSPECTION & DOCUMENTATION  

---

## 1. Executive Summary

Phase 5 (Analytics & Insights) was formally closed and accepted for handover under the authoritative declaration:
> *"Phase 5 is accepted for handover with documented technical qualifications and deferred limitations."*

This document presents the authoritative findings of the **Phase 6.0 Discovery Audit**. Rather than presuming feature requirements, this proposal is derived directly from a complete, static, and runtime inspection of the existing application codebase, its 578 automated tests, its database architecture, its user workflows, and the technical qualifications deferred from Phase 5.

### Key Discovery Highlights
1. **Existing Application Foundation**:
   - The Link Manager application provides an enterprise-grade desktop suite (PySide6, Qt Model/View) featuring a virtualized table model, asynchronous background browser dispatching (`OpeningWorker` in `QThread`), WAL-safe SQLite persistence (`TrackingDatabase`, Schema V2), session lifecycle logging, course curation (favorites, tags, notes, collections), and a comprehensive multi-format analytics reporting system (CSV ZIP, versioned JSON, and vector PDF exports).
2. **Critical Identified Gaps & Operational Vulnerabilities**:
   - **Single-Instance Protection Unwired**: `InstanceLock` is fully implemented and tested in `src/udemy_link_manager/database/tracking_db.py`, but it is **not instantiated or acquired in `app.py` or `MainWindow`**. Dual concurrent instances can be launched without warning.
   - **Abandoned Session Auto-Recovery Unwired**: `TrackingDatabase.recover_abandoned_sessions()` exists and passes tests, but is **never called on application startup**. Abnormally terminated sessions remain permanently flagged as `in_progress`.
   - **Lexicographical Table Sorting Bug**: `LinkTableModel.data(index, Qt.DisplayRole)` returns strings for all columns (including column 0 index `#` as `str(item.index)`). Clicking the `#` header sorts rows lexicographically (`1, 10, 100, 2, 20`) rather than numerically.
   - **Scraper / UI Decoupling**: Telegram scraping (`main.py`) and Link Manager (`open_link_manager.py`) operate completely in silos. There is no GUI trigger to run a scrape and no file-system notification when new links arrive in `data/urls/latest_run_links.txt`.
   - **Asymmetric Bulk Curation**: Users can bulk-skip links, but "Unskip" is only available as a single-item context menu action.
   - **Curation Metadata Trapped in SQLite**: Favorites, tags, notes, and collections cannot be exported or imported independently from the SQLite binary database, presenting data portability risks across machines.
   - **Analytics Custom Date Range Missing**: The analytics dashboard supports 5 fixed date presets; arbitrary start/end date filtering is missing in the UI despite being supported by the database query layer.
3. **Phase 6 Planning Verdict**:
   - **READY FOR PHASE 6 MILESTONE PLANNING** with six proposed, independently auditable milestones (M6.1 through M6.6).

---

## 2. Inspection Scope & Methodology

### 2.1 Scope of Inspection
The discovery audit performed a complete, non-destructive inspection across:
- **Application Source Code**: 22 Python modules in `src/udemy_link_manager/` (core app, config, models, database, services, UI widgets, dialogs, charts, and background workers).
- **Automated Test Suites**: All 22 test files in `tests/test_link_manager/` (412 collected tests) and 9 test files in `tests/` (166 collected tests), verifying 578 total repository tests.
- **Persistent Data Store**: Schema V2 in `data/state/opened_links.sqlite3` (tables, constraints, triggers, indexes, and migrations).
- **Master Files & Archives**: `data/urls/udemy_links.txt`, `data/urls/latest_run_links.txt`, checkpoints, and distribution archives.
- **Historical Phase Reports**: Phase 1 through Phase 5 milestone reports, architecture plans, and errata addenda.

### 2.2 Strict Read-Only Methodology
In strict compliance with audit operating rules:
- **Zero Source Edits**: No files in `src/` or `tests/` were created, modified, reformatted, or deleted.
- **Zero Database Writes**: The production database `opened_links.sqlite3` was never connected to with write access, migrated, queried through the application, or altered.
- **Binary Hash Verification**: All five protected production baselines were verified byte-for-byte via SHA-256 before and after the audit.
- **Distinction of Evidence**: Source-code analysis, automated test coverage, and deductive findings are explicitly delineated throughout this report.

---

## 3. Existing Application Capability Inventory

The application provides ten primary functional subsystems:

```mermaid
graph TD
    subgraph Data Layer
        A1[Master Archive: udemy_links.txt] --> B1[LinkLoader]
        A2[Latest Run: latest_run_links.txt] --> B1
        A3[Tracking Database: opened_links.sqlite3] <--> B1
        A3 <--> B2[BatchManager]
        A3 <--> B3[AnalyticsService]
    end

    subgraph Business Logic & Workers
        B1 --> C1[LinkTableModel & ProxyModel]
        B2 --> C2[OpeningWorker - QThread]
        C2 --> D1[BrowserLauncher: webbrowser.open_new_tab]
        B3 --> C3[AnalyticsCoordinator - QThread]
    end

    subgraph User Interface
        C1 --> E1[MainWindow Table & Filters]
        C2 --> E1
        E1 --> F1[Curation Dialogs: Tags, Notes, Collections]
        E1 --> F2[Session History Dialog: Reopening Engine]
        C3 --> F3[Analytics Dashboard Dialog]
        F3 --> G1[CSV ZIP Export]
        F3 --> G2[JSON Export]
        F3 --> G3[PDF Vector Export]
    end
```

### 3.1 Subsystem Inventory Breakdown

| Capability Subsystem | Implementation Location | Relevant Test Suite | Verified Capabilities & Behaviors |
| :--- | :--- | :--- | :--- |
| **1. Link Ingestion & Validation** | `src/udemy_link_manager/services/link_loader.py`<br>`link_validator.py`<br>`link_normalizer.py` | `tests/test_link_manager/test_link_loader.py`<br>`test_validation_and_normalization.py`<br>`test_immutability_and_safety.py` | Loads raw `.txt` files without file modification. Validates scheme (`http`/`https`), host (`udemy.com`, `www.udemy.com`), and non-empty course paths. Canonicalizes URLs (strips `utm_*`, `ref`, lowercase path, deterministic query order) while strictly preserving `couponCode`. Deduplicates within load. |
| **2. Browser Dispatch Engine** | `src/udemy_link_manager/services/browser_service.py`<br>`src/udemy_link_manager/workers/opening_worker.py` | `tests/test_link_manager/test_batch_manager_and_worker.py`<br>`test_launcher_isolation.py` | Launches URLs into default system browser via Python `webbrowser.open_new_tab()`. Runs asynchronously in background `QThread` (`OpeningWorker`). Implements cooperative pause/resume (`msleep(50)` slices) and stop controls with configurable delay (0.1s to 30.0s). Protocol abstraction (`BrowserLauncherInterface`) allows complete mock isolation. |
| **3. Batch Coordination & Sizing** | `src/udemy_link_manager/services/batch_manager.py`<br>`src/udemy_link_manager/ui/main_window.py` | `tests/test_link_manager/test_batch_manager_and_worker.py`<br>`test_ui_models.py` | Supports presets (10, 20, 30, 50, 100), custom size (1–10,000), and "Remaining Links" with mandatory safety confirmation (`ConfirmRemainingDialog`). Synchronizes aggregate metrics (`opened`, `remaining`, `failed`, `skipped`). Employs generation counters (`_worker_generation`) to drop stale signals. |
| **4. Persistent SQLite Tracking (Schema V2)** | `src/udemy_link_manager/database/tracking_db.py` | `tests/test_link_manager/test_tracking_db.py`<br>`test_v2_migration_and_recovery.py` | Thread-safe connection management with WAL mode (`PRAGMA synchronous=NORMAL`). Tracks opened links (`opened_links`), granular URL launch events (`url_opening_events`), batch execution sessions (`opening_sessions`), collections (`collections`, `collection_items`), and user state (`app_settings`). WAL-safe backup/restore and transactional schema migration. |
| **5. Reopening Engine & Session History** | `src/udemy_link_manager/ui/session_history_dialog.py`<br>`session_models.py`<br>`batch_manager.py` | `tests/test_link_manager/test_reopening_engine.py`<br>`test_session_history_ui.py` | Master-detail inspection interface. Master table lists all batch sessions with pagination (20/page), type, status, and date filters. Detail table lists granular launch events (50/page). Supports explicit reopening: "Reopen Selected Session", "Retry Failed in Session", "Reopen Last Session", and "Reopen Selected Events". |
| **6. Course Curation (Favorites, Tags, Notes, Collections)** | `src/udemy_link_manager/ui/curation_dialogs.py`<br>`src/udemy_link_manager/services/tag_service.py` | `tests/test_link_manager/test_curation_and_collections.py` | Star/unstar courses (single & bulk). Tag editor with whitespace normalization, deduplication, and case-preserving merge/removal. Per-course notes editor. Collection Manager (Create, Rename, Delete collections without deleting underlying course records). Course Details inspector displaying metadata and launch timeline. |
| **7. Search, Filtering & Virtualized Table** | `src/udemy_link_manager/ui/link_table_model.py`<br>`filter_proxy_model.py`<br>`main_window.py` | `tests/test_link_manager/test_ui_models.py` | Virtualized `QAbstractTableModel` displaying 9 columns without per-cell widget allocation. Instantaneous filtering across search keywords (course name, URL, coupon, tags, notes, errors), status buttons (All, Remaining, Opened, Favorites, Failed, Skipped), Collection dropdown, and Tag dropdown. |
| **8. Analytics Query Engine & Vector Charts** | `src/udemy_link_manager/services/analytics_service.py`<br>`src/udemy_link_manager/ui/analytics_charts.py`<br>`analytics_dialog.py` | `tests/test_link_manager/test_analytics.py`<br>`test_analytics_charts.py`<br>`test_analytics_models.py` | Strictly read-only query engine (`mode=ro`, `PRAGMA query_only=ON`). Pure integer 64-bit microsecond arithmetic. Asynchronous `AnalyticsCoordinator` with single-flight worker execution. High-DPI canvas charts (`QPainter`): Daily Velocity Bar Chart, Day of Week Distribution, Session Lifecycle Distribution, and Collection Distribution with adaptive labels and hover tooltips. |
| **9. Multi-Format Analytics Exporters** | `src/udemy_link_manager/services/analytics_export_service.py`<br>`analytics_json_export_service.py`<br>`analytics_pdf_export_service.py` | `tests/test_link_manager/test_analytics_csv_export.py`<br>`test_analytics_json_export.py`<br>`test_analytics_pdf_export.py`<br>`test_analytics_cross_format_reconciliation.py` | Exports immutable snapshot into three production formats: (1) CSV ZIP package containing 6 sanitized CSV files + manifest; (2) Versioned JSON report adhering to JSON schema v1.0 with strict anomaly serialization; (3) Multi-page PDF report (`QPdfWriter`) with vector KPI headers, embedded canvas charts, data tables, and page numbering. |
| **10. Basic Data Export** | `src/udemy_link_manager/services/export_service.py`<br>`src/udemy_link_manager/ui/dialogs.py` | `tests/test_link_manager/test_export_service.py` | Table export dialog allowing export of filtered or categorized links (Remaining, Opened, Failed, Skipped, Filtered, All) to plain text (`.txt` URLs only) or spreadsheet CSV (`.csv` with full column metadata). |

---

## 4. User Workflow Assessment

Tracing user journeys from entry points through persistence reveals the following workflow characteristics:

### 4.1 Daily Batch Processing Workflow
- **Path**: Launch app $\rightarrow$ auto-load `last_source_type` $\rightarrow$ inspect KPI cards on top dashboard $\rightarrow$ adjust batch size / delay $\rightarrow$ click "Open Next Batch" $\rightarrow$ monitor mini-progress bar $\rightarrow$ batch finishes.
- **Strengths**: Smooth, non-blocking UI; responsive pause/stop controls; instant status synchronization; persistent opened state.
- **Friction & Gaps**:
  - *No Live Ingestion*: If the scraper runs in the background and populates `latest_run_links.txt`, the user receives no in-app notification. They must manually select "Reload (Ctrl+R)".
  - *No Visual Distiction of Browser Dispatch vs Load*: Once `webbrowser.open_new_tab()` executes, the row turns green ("Opened"). The user has no feedback if Udemy returned 404, if Cloudflare blocked the tab, or if the coupon was exhausted.

### 4.2 Targeted Search, Filter, and Selective Launching
- **Path**: Focus search (Ctrl+F) $\rightarrow$ type query $\rightarrow$ filter dynamically $\rightarrow$ select rows $\rightarrow$ click "Open Selected".
- **Strengths**: Real-time filtering across name, coupon, tag, notes, and URL; multiselect support.
- **Friction & Gaps**:
  - *Broken Numeric Sort*: Clicking column 0 `#` sorts alphabetically (`1, 10, 100, 2`), scrambling course numbering.
  - *Search Syntax Limited*: Only simple case-insensitive substring match is supported; boolean operators (`python AND web`), negative terms (`-beginner`), or field prefixes (`tag:dev`) are unavailable.

### 4.3 Course Curation & Organization Workflow
- **Path**: Right-click row $\rightarrow$ context menu $\rightarrow$ star / tag / notes / collection $\rightarrow$ filter by collection or tag dropdown.
- **Strengths**: Context menu is rich; non-destructive collection deletion; tag normalization prevents accidental casing duplicates (`#python` vs `python`).
- **Friction & Gaps**:
  - *Asymmetric Bulk Actions*: User can bulk-skip 50 links, but cannot bulk-unskip them (unskip requires clicking links one-by-one).
  - *No Curation Backup / Export*: Notes and custom tags cannot be backed up to a portable file (e.g. JSON/CSV) independently of the binary SQLite database.

### 4.4 Session History & Reopening Workflow
- **Path**: Click "Session History" in status bar $\rightarrow$ select past batch session $\rightarrow$ review failed links $\rightarrow$ click "Retry Failed in Session" $\rightarrow$ launches batch in MainWindow.
- **Strengths**: Clear separation of session events; historical accuracy; signal isolation prevents cross-session pollution.
- **Friction & Gaps**:
  - *Orphaned Session Indication*: If an earlier session was interrupted by sudden app close or crash, it remains shown as "in_progress" in the history table because session recovery is never triggered on startup.

---

## 5. Architecture & Maintainability Findings

```text
src/udemy_link_manager/
├── app.py                     [Application Runner & Theme Setup]
├── config.py                  [Constants, Paths, Batch Options]
├── models.py                  [Dataclasses: LinkItem, LinkStatus, BatchSession]
├── database/
│   └── tracking_db.py         [SQLite Store, WAL, Migrations, InstanceLock]
├── services/
│   ├── link_loader.py         [Safe File Parsing & Track Cross-Referencing]
│   ├── link_validator.py      [Domain & Scheme Validation]
│   ├── link_normalizer.py     [URL Canonicalization & Coupon Extraction]
│   ├── browser_service.py     [webbrowser Dispatch & Protocol Interface]
│   ├── batch_manager.py       [Batch Selection & Worker Generation Sync]
│   ├── tag_service.py         [Tag Normalization & Merging Logic]
│   ├── export_service.py      [Basic TXT/CSV Link Export]
│   ├── analytics_service.py   [Read-Only Analytics Engine & Microsecond Math]
│   ├── analytics_export_service.py     [CSV ZIP Packaging Engine]
│   ├── analytics_json_export_service.py [JSON v1.0 Schema Exporter]
│   └── analytics_pdf_export_service.py  [QPdfWriter Vector Report Engine]
├── ui/
│   ├── main_window.py         [Central Window, Toolbars, Menus]
│   ├── dashboard_widget.py    [KPI Metric Summary Cards]
│   ├── link_table_model.py    [Virtualized QAbstractTableModel]
│   ├── filter_proxy_model.py  [QSortFilterProxyModel Multi-Filter]
│   ├── dialogs.py             [Confirm, Export, Reset Dialogs]
│   ├── curation_dialogs.py    [Collection Manager, Tag & Note Editors]
│   ├── session_history_dialog.py [Master-Detail Session Inspector]
│   ├── session_models.py      [Session & Event Table Models]
│   ├── analytics_dialog.py    [Analytics Dashboard Multi-Tab Dialog]
│   ├── analytics_models.py    [Analytics Table Models & Coordinator]
│   ├── analytics_charts.py    [QPainter Vector Canvas Charts]
│   └── styles.py              [Dark and Light Theme QSS]
└── workers/
    └── opening_worker.py      [QThread Batch Launch Loop]
```

### 5.1 Architectural Strengths
1. **Model/View Decoupling**: Qt widgets never hold independent copies of row data; `LinkTableModel` virtualizes all display elements, ensuring high responsiveness even with 10,000+ items.
2. **Read/Write Database Separation**: Application writes go through `TrackingDatabase` with WAL transactions; analytics queries go through `AnalyticsService` using strictly read-only connections (`mode=ro`, `PRAGMA query_only = ON`).
3. **Immutability of Data Models**: `AnalyticsDashboardSnapshot` and its DTOs are immutable frozen dataclasses, completely isolating analytical exports from active database operations.
4. **Mockability & Test Isolation**: All network and browser boundaries implement clean protocols (`BrowserLauncherInterface`), allowing 578 automated tests to execute offline in under 100 seconds with zero Telegram or browser dependencies.

### 5.2 Architectural Deficiencies & Maintenance Risks
1. **Unwired Security & Recovery Services**:
   - `InstanceLock` in `tracking_db.py` is implemented and verified by tests, but neither `app.py` nor `MainWindow` ever instantiates or acquires it.
   - `recover_abandoned_sessions()` in `tracking_db.py` is verified by tests, but is never invoked on startup.
2. **Missing UI Role Separation in `LinkTableModel`**:
   - `LinkTableModel.data()` only responds to `Qt.DisplayRole` (and colors/tooltips). It lacks `Qt.EditRole` or `Qt.UserRole` for typed sorting. As a consequence, `QSortFilterProxyModel` sorts integer IDs as strings.
3. **Tight Coupling to Default System Browser**:
   - `DefaultBrowserLauncher` directly invokes `webbrowser.open_new_tab()`. There is no mechanism for users to select an alternative browser executable (e.g. brave, chrome, edge, firefox) or specify a dedicated user-data profile where their Udemy session is authenticated.
4. **Hardcoded UI Dimensions & Style Duplication**:
   - Several dialogs have fixed minimum sizes or inline CSS stylesheets (`#1a1c23`, `#2d3139`) rather than inheriting centralized styling from `styles.py`.

---

## 6. Phase 5 Deferred-Limitation Assessment

The six qualifications documented during Phase 5 handover have been audited against the codebase and classified:

| Deferred Limitation | Technical Characterization | Evidence & Source Location | Phase 6 Classification |
| :--- | :--- | :--- | :--- |
| **1. Shallow Immutability of Anomaly List** | `AnalyticsDashboardSnapshot` is `@dataclass(frozen=True)`. `timestamp_anomalies` is a `tuple[TimestampAnomalyRecord, ...]`. The tuple prevents adding/removing items, but `TimestampAnomalyRecord` is a standard dataclass. A rogue caller could mutate an individual anomaly field in memory. | `src/udemy_link_manager/services/analytics_service.py` (line 1202) | **2. Can safely remain deferred**<br>*(Minor hardening candidate. Exporters treat snapshots strictly as read-only; no mutation occurs in practice.)* |
| **2. Analytics Worker Shutdown Lifecycle** | `AbandonedWorkerReaper` retains worker threads to prevent Python wrapper garbage collection while the Qt event loop is active. If a worker runs past `app.exec()`, interpreter finalization could theoretically race with native thread unwinding. | `src/udemy_link_manager/ui/analytics_models.py` (line 512)<br>M2.5 & M5.3.2 audit logs | **1. Requires Phase 6 attention**<br>*(Ensure all background workers—both OpeningWorker and AnalyticsCoordinatorWorker—implement bounded synchronous join on application exit.)* |
| **3. CSV Formula-Sanitization Non-Injectivity** | `sanitize_csv_string` prepends `'` to strings starting with formula prefixes (`=, +, -, @, \t, \r`). Inputs `"=1+1"` and `"'=1+1"` both produce `"'=1+1"`. Mathematical injectivity does not hold globally. | `src/udemy_link_manager/services/analytics_export_service.py` (line 104)<br>Phase 5.6.2 Addendum (§2.2) | **4. Accepted operational constraint rather than defect**<br>*(Spreadsheet injection prevention [CWE-1236] strictly supersedes mathematical reversibility of malformed formula strings.)* |
| **4. PDF GUI-Thread QPainter Constraint** | `AnalyticsPdfExporter` requires `QPdfWriter` and `QPainter`. Qt painting architecture requires `QPainter` to execute on the main GUI thread. Attempting to paint from a worker thread crashes Qt. | `src/udemy_link_manager/services/analytics_pdf_export_service.py` (line 18)<br>M5.3.2 Audit (§3) | **4. Accepted operational constraint rather than defect**<br>*(Qt architecture enforces this constraint. PDF export executes in 30–50ms, producing no perceptible UI frame drop.)* |
| **5. Atomic File Replacement vs Power-Loss Durability** | `replace_file_atomically` creates a temporary file and calls `os.replace()`. On Windows NTFS, directory metadata is not synchronously flushed to disk hardware (`FlushFileBuffers`), posing a theoretical risk during host power loss. | `src/udemy_link_manager/services/analytics_export_service.py` (line 74) | **2. Can safely remain deferred**<br>*(Export files are disposable reports. The core database `opened_links.sqlite3` uses SQLite WAL with `synchronous=NORMAL` and verified recovery.)* |
| **6. Browser Dispatch vs Confirmed Page Load** | `webbrowser.open_new_tab()` requests OS launch. Link Manager marks the item `OPENED` (`launch_requested`), but cannot verify whether Udemy loaded, if the coupon expired, or if Cloudflare blocked the request. | `src/udemy_link_manager/services/browser_service.py` (line 49)<br>`src/udemy_link_manager/models.py` (line 18) | **1. Requires Phase 6 attention**<br>*(Improve UI state naming and feedback [e.g. "Dispatched"]; provide optional coupon pre-check utility.)* |

---

## 7. Verified Defects vs. Improvement Opportunities

To ensure engineering discipline, findings are strictly separated into verified defects (broken or unwired code) versus enhancement opportunities:

### 7.1 Verified Defects (Gaps in Current Implementation)
1. **DEF-01: Single-Instance Lock Unwired**:
   - *Status*: Verified Defect.
   - *Evidence*: `InstanceLock` in `src/udemy_link_manager/database/tracking_db.py` is tested in `test_v2_migration_and_recovery.py`, but is **never instantiated or called** in `app.py`, `MainWindow.__init__`, or `open_link_manager.py`. Multiple instances can run concurrently and collide on SQLite WAL writes.
2. **DEF-02: Abandoned Session Recovery Unwired on Startup**:
   - *Status*: Verified Defect.
   - *Evidence*: `recover_abandoned_sessions()` in `tracking_db.py` is tested in `test_reopening_engine.py`, but is **never called during startup**. A crash leaves sessions permanently in `status = 'in_progress'`.
3. **DEF-03: Lexicographical Table Sorting on Numeric Columns**:
   - *Status*: Verified Defect.
   - *Evidence*: `LinkTableModel.data()` returns `str(item.index)` for column 0. Sorting on `#` sorts as text: `1, 10, 100, 2, 20`.
4. **DEF-04: Lack of Bulk Unskip**:
   - *Status*: Usability/Workflow Defect.
   - *Evidence*: `MainWindow` implements `_skip_selected_links()` (bulk), but only provides `_unskip_item()` for a single row in the context menu. Unskipping 20 courses requires 20 separate manual context menu clicks.

### 7.2 Improvement Opportunities
1. **OPP-01: Desktop Scraper Integration & Live File Watcher**:
   - Providing an in-app "Run Scraper" trigger and a `QFileSystemWatcher` on `data/urls/` eliminates manual terminal switching and manual reloads.
2. **OPP-02: Curation Portability (JSON/CSV Backup & Import)**:
   - Enabling users to export and re-import their favorites, tags, notes, and collections safeguards manual curation across environments.
3. **OPP-03: Arbitrary Custom Date-Range Selector in Analytics**:
   - Adding a start/end date picker in `AnalyticsDashboardDialog` unlocks the custom date-filtering capability already present in `AnalyticsService`.
4. **OPP-04: User Preferences & Custom Browser Configuration**:
   - Allowing users to specify a preferred browser path (Chrome, Edge, Brave, Firefox) or browser profile where Udemy is authenticated.

---

## 8. Prioritized Candidate Backlog

| Candidate ID | Proposed Capability / Improvement | User Problem Addressed | Technical Complexity | Risk | Dependencies | Priority | Phase 6 Status |
| :---: | :--- | :--- | :---: | :---: | :--- | :---: | :---: |
| **CAND-01** | **Single-Instance Enforcement & Crash Recovery** | Concurrent app launches cause SQLite lock conflicts; crashed sessions stay `in_progress`. | **Low** | **Low** | None | **P0** | **Phase 6 Scope (M6.1)** |
| **CAND-02** | **Cooperative Worker Termination on App Exit** | Background queries or launch loops could race with Python interpreter shutdown. | **Medium** | **Low** | None | **P0** | **Phase 6 Scope (M6.1)** |
| **CAND-03** | **Numeric & Chronological Table Sorting Fix** | Course list sorts as text (`1, 10, 100, 2`), disorienting users. | **Low** | **Low** | `link_table_model.py` | **P1** | **Phase 6 Scope (M6.2)** |
| **CAND-04** | **Symmetric Bulk Curation (Bulk Unskip & Tag Clearing)** | Users cannot unskip multiple courses at once or bulk-clear tags. | **Low** | **Low** | `main_window.py` | **P1** | **Phase 6 Scope (M6.2)** |
| **CAND-05** | **Live Scraper File Watcher & Reload Banner** | Users do not know when the scraper has finished extracting new links. | **Medium** | **Low** | `QFileSystemWatcher` | **P1** | **Phase 6 Scope (M6.3)** |
| **CAND-06** | **In-App Desktop Scraper Runner** | Running scraper requires opening terminal and remembering CLI commands. | **Medium** | **Medium** | Scraper `main.py` | **P2** | **Phase 6 Scope (M6.3)** |
| **CAND-07** | **Curation Data Portability (Export & Import)** | User notes, tags, and collections are trapped in SQLite; cannot be transferred. | **Medium** | **Low** | `tracking_db.py` | **P1** | **Phase 6 Scope (M6.4)** |
| **CAND-08** | **Application Preferences & Browser Selection Dialog** | Links open only in OS default browser; cannot use specific browser profile. | **Medium** | **Low** | `config.py` | **P2** | **Phase 6 Scope (M6.4)** |
| **CAND-09** | **Custom Date-Range Picker for Analytics** | Analytics dialog is restricted to 5 presets; cannot analyze specific months. | **Medium** | **Low** | `analytics_dialog.py` | **P2** | **Phase 6 Scope (M6.5)** |
| **CAND-10** | **Pre-Launch Coupon Validity Checker** | Opening expired coupons wastes user time and browser memory. | **High** | **High** | Network / Anti-bot | **P3** | **Deferred (Post-Phase 6)** |
| **CAND-11** | **Dynamic Smart Collection Query Engine** | Smart collections in DB schema lack dynamic evaluation engine. | **High** | **Medium** | DB schema | **P3** | **Deferred (Post-Phase 6)** |

---

## 9. Proposed Phase 6 Milestone Structure

Phase 6 is structured into six focused, sequentially verifiable milestones:

```mermaid
flowchart LR
    M6_0["Phase 6.0<br>Discovery & Scope<br>(Current)"] --> M6_1["Milestone 6.1<br>Runtime Hardening &<br>Single-Instance Safety"]
    M6_1 --> M6_2["Milestone 6.2<br>Table Usability &<br>Bulk Curation"]
    M6_2 --> M6_3["Milestone 6.3<br>Scraper Desktop Integration<br>& File Watcher"]
    M6_3 --> M6_4["Milestone 6.4<br>Curation Portability &<br>Preferences Dialog"]
    M6_4 --> M6_5["Milestone 6.5<br>Custom Analytics Ranges &<br>Reporting Polish"]
    M6_5 --> M6_6["Milestone 6.6<br>Full Regression &<br>Phase 6 Closure"]
```

### Milestone 6.1: Core Runtime Hardening, Single-Instance Safety & Clean Shutdown
- **Objective**: Wire single-instance enforcement and startup session recovery; guarantee clean background worker teardown on application exit.
- **In-Scope**:
  - Wire `InstanceLock.acquire()` into `app.py` / `MainWindow` with a user-friendly modal warning if another instance is active.
  - Wire `TrackingDatabase.recover_abandoned_sessions()` into `MainWindow._restore_saved_state()`.
  - Standardize bounded cooperative thread join in `MainWindow.closeEvent()` for `OpeningWorker` and `AnalyticsCoordinatorWorker`.
- **Exclusions**: UI redesign, table model changes, new scraper features.
- **Key Modules**: `src/udemy_link_manager/app.py`, `main_window.py`, `database/tracking_db.py`.
- **Target Tests**: Dedicated single-instance tests, crash recovery startup tests, shutdown lifecycle tests.

### Milestone 6.2: Table Model Usability, Numeric Sorting & Bulk Curation Enhancements
- **Objective**: Fix table sorting defects and provide complete, symmetric bulk curation workflows.
- **In-Scope**:
  - Implement `Qt.EditRole` / `Qt.UserRole` in `LinkTableModel` for numeric sorting of column 0 (`#`) and date sorting of column 5 (`Opened At`).
  - Configure `LinkFilterProxyModel.setSortRole()` to ensure numerical order.
  - Implement "Bulk Unskip" in toolbar and context menu.
  - Add "Has Notes" quick filter and bulk tag/note clearing actions.
- **Exclusions**: Database schema changes, scraper execution.
- **Key Modules**: `src/udemy_link_manager/ui/link_table_model.py`, `filter_proxy_model.py`, `main_window.py`.
- **Target Tests**: Model sorting tests, proxy filter tests, bulk curation tests.

### Milestone 6.3: Scraper Desktop Integration & Live File Watcher
- **Objective**: Connect Telegram scraping with the desktop UI seamlessly without blocking the GUI.
- **In-Scope**:
  - Add `QFileSystemWatcher` to monitor `data/urls/` and display a non-intrusive reload banner when new URLs are appended.
  - Implement an asynchronous "Run Scraper" dialog/runner (`QProcess`) to trigger `main.py` with progress feedback.
  - Ensure scraper process runs with exclusive lock protection.
- **Exclusions**: Telethon/Telegram client rewrites, headless Playwright modifications.
- **Key Modules**: `src/udemy_link_manager/ui/main_window.py`, `src/udemy_scraper/cli.py`.
- **Target Tests**: File watcher notification tests, scraper process launcher tests.

### Milestone 6.4: Curation Data Portability & User Preferences Configuration
- **Objective**: Enable full backup/restore of user curation metadata and configurable browser selection.
- **In-Scope**:
  - Implement JSON/CSV export and import for course curation (favorites, tags, notes, collections) with conflict resolution (Merge vs Overwrite).
  - Implement `PreferencesDialog` allowing user to specify custom browser path, default batch delay, and UI startup preferences.
- **Exclusions**: Modifying master URL archives (`udemy_links.txt`).
- **Key Modules**: `src/udemy_link_manager/database/tracking_db.py`, `ui/curation_dialogs.py`, `ui/dialogs.py`, `config.py`.
- **Target Tests**: Curation serialization/deserialization tests, preferences persistence tests.

### Milestone 6.5: Analytics Custom Date-Range Filtering & Visualization Polish
- **Objective**: Support arbitrary start/end date filtering in the Analytics Dashboard and polish vector chart rendering.
- **In-Scope**:
  - Add "Custom Date Range..." to the Date Range combo in `AnalyticsDashboardDialog`, prompting with start/end date pickers.
  - Feed custom boundaries to `AnalyticsService.get_dashboard_snapshot()`.
  - Ensure CSV, JSON, and PDF exporters faithfully record custom date range boundaries.
- **Exclusions**: Database schema migrations, new analytics metrics.
- **Key Modules**: `src/udemy_link_manager/ui/analytics_dialog.py`, `analytics_models.py`, `services/analytics_service.py`.
- **Target Tests**: Custom range analytics tests, exporter reconciliation tests with custom bounds.

### Milestone 6.6: Full Regression, Protected Baseline Verification & Final Closure
- **Objective**: Execute end-to-end regression across all scraper and Link Manager test suites; verify baseline preservation; prepare final handover.
- **In-Scope**:
  - Run complete pytest suite (>600 tests).
  - Verify all 5 protected production baselines byte-for-byte.
  - Final documentation and architectural closeout.
- **Exclusions**: Feature development.

---

## 10. Dependencies & Prerequisites

1. **Python Runtime**: Python 3.10+ (Current verified development environment: Python 3.12.0 on Windows 11).
2. **PySide6 / Qt**: PySide6 6.7+ (utilizing core, widgets, and gui modules; `QPdfWriter` and `QPainter`).
3. **Database Version**: Schema V2 in SQLite 3.35+ (utilizing WAL journal mode, atomic transactions, foreign keys, and `sqlite3.Row`).
4. **Preservation Invariant**: Absolute prohibition against modifying or running destructive tests against:
   - `data/urls/udemy_links.txt`
   - `data/urls/latest_run_links.txt`
   - `data/checkpoints/seen_messages.json`
   - `data/state/opened_links.sqlite3`
   - `dist/udemy_coupon_scraper_hardened.zip`

---

## 11. Test & Data-Preservation Strategy

### 11.1 Test Isolation Rules
- **No Shared Databases**: Every new test must use a temporary, disposable database (e.g. `tmp_path / "test.sqlite3"`) or `:memory:`.
- **Mock Browser Launcher**: All launch testing must continue using `MockBrowserLauncher` to avoid spawning desktop browser windows during test runs.
- **Signal Handling & Process Isolation**: UI tests must use `QSignalSpy` and `processEvents()` with explicit cleanup in `tearDown()`.

### 11.2 Cryptographic Baseline Preservation
Before and after every milestone execution, an automated verification script will compute SHA-256 hashes of all five protected baseline files. Any hash deviation will trigger an immediate hard stop.

---

## 12. Risks & Exclusions

### 12.1 Explicit Exclusions for Phase 6
- **NO Cloudflare / Anti-Bot Bypass**: No web scrapers or browser emulators designed to bypass Cloudflare Turnstile, CAPTCHAs, or proof-of-work gates on Udemy.
- **NO Automated Course Enrollment**: The application will not automate clicking "Enroll Now", entering credit cards, or solving purchase flows. It remains strictly a coupon manager and dispatch launcher.
- **NO Telegram Client Protocol Changes**: Telethon connection logic, session management, and credential structures will not be modified.
- **NO Breaking Database Schema Migrations**: Schema V2 tables will remain backward-compatible; any new preferences will use `app_settings` or backward-compatible additive columns.

### 12.2 Risk Management Matrix
| Identified Risk | Severity | Likelihood | Mitigation Strategy |
| :--- | :---: | :---: | :--- |
| **Worker thread hang on exit** | Medium | Low | Implement cooperative `requestInterruption()` with bounded 1000ms join; fallback to event detach. |
| **Scraper process collision** | High | Low | Enforce `.extractor.lock` cross-platform file locking when launching scraper from desktop UI. |
| **Large-scale table lag (>50k links)** | Medium | Low | Retain virtualized `QAbstractTableModel`; tune `QSortFilterProxyModel` invalidation. |
| **Curation import corruption** | High | Low | Validate JSON schema before import; wrap all import operations in atomic SQLite transactions. |

---

## 13. Open Questions & Unresolved Evidence

1. **Udemy Anti-Bot & Coupon Availability Verification (CAND-10)**:
   - *Status*: Open Question / Technical Uncertainty.
   - *Detail*: Automated pre-checking of coupon validity via HTTP HEAD requests often triggers Cloudflare 403 Forbidden on `udemy.com` unless full browser headers and cookies are provided.
   - *Recommendation*: Defer CAND-10 to post-Phase 6 research to avoid introducing fragile scraping dependencies or IP blacklisting risks.
2. **Custom Browser Profile Paths**:
   - *Status*: Open Usability Question.
   - *Detail*: Different browsers store user profiles in differing OS locations (e.g. `%LOCALAPPDATA%\Google\Chrome\User Data\Default`).
   - *Recommendation*: In Milestone 6.4, provide custom browser executable selection first (`chrome.exe`, `brave.exe`, `firefox.exe`), and allow optional CLI flags (`--profile-directory=...`) for advanced users.

---

## 14. Final Planning Recommendation & Verdict

### Final Verdict:
# **READY FOR PHASE 6 MILESTONE PLANNING**

The discovery audit has established a thorough, evidence-based understanding of the Link Manager application. Existing capabilities are stable and mature, while remaining gaps and operational risks have been identified, categorized, and sequenced into an actionable six-milestone roadmap.

Development should proceed sequentially starting with **Milestone 6.1 (Core Runtime Hardening, Single-Instance Safety & Clean Shutdown)**.

---

## 15. Closing Verification Audit

All five protected production baselines and Phase 5 deliverables were audited via binary-read SHA-256 computation:

| Protected File | Required Size (B) | Actual Size (B) | Authoritative Expected SHA-256 | Actual Computed SHA-256 | Status |
| :--- | :---: | :---: | :--- | :--- | :---: |
| `data\urls\udemy_links.txt` | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **PASS (100%)** |
| `data\urls\latest_run_links.txt` | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **PASS (100%)** |
| `data\checkpoints\seen_messages.json` | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **PASS (100%)** |
| `data\state\opened_links.sqlite3` | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **PASS (100%)** |
| `dist\udemy_coupon_scraper_hardened.zip` | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **PASS (100%)** |

**Confirmation Statements**:
- **Application Source Files**: Zero files in `src/` modified.
- **Automated Tests**: Zero files in `tests/` modified.
- **Production Data**: Production SQLite database was never accessed, queried, or modified.
- **Phase 5 Closure Documents**: Preserved 100% intact.
- **Phase 6 Implementation**: Not started. Phase 6.0 is strictly discovery and planning.
