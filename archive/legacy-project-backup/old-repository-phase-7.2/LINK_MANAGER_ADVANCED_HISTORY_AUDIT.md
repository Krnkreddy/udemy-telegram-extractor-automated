# UDEMY LINK MANAGER — ADVANCED HISTORY & REOPEN SYSTEM
## Comprehensive Audit & Enhancement Architecture Report

**Project Directory:** `<REPO_ROOT>`  
**Date:** 2026-11-23  
**Status:** Audit & Architecture Design Complete — Awaiting Approval  

---

## Executive Summary

An in-depth source code and architectural audit of the **Udemy Link Manager** desktop application was performed to evaluate its current history management, reopening mechanisms, data persistence, and browser control behavior.

The audit verified that the application is operating cleanly on **PySide6** with **SQLite** persistent tracking (`data/state/opened_links.sqlite3` in WAL mode), backed by a virtualized table model and an asynchronous `QThread` worker.

However, the existing implementation is primarily designed for **one-way sequential batch opening** and lacks:
1. **Granular URL Opening Events**: Only aggregate `open_count`, `first_opened_at`, and `last_opened_at` are stored; intermediate timestamps are overwritten.
2. **Session-to-URL Traceability**: The `opening_sessions` table stores aggregate numbers only; it cannot determine *which* URLs were launched in a given session.
3. **Dedicated Reopening Workflows**: Reopening previously opened links requires manual row selection in the table; there are no automated options for "Reopen Last Session", "Retry All Failed", or "Reopen by Date Range".
4. **Session History Inspection**: The existing `SessionHistoryDialog` only displays a static summary of the single most recent session.
5. **Favorites, Tagging, Smart Collections, and Analytics**: Completely absent in the current schema and UI.

This document details the exact state of the source code, identifies data-integrity and concurrency risks, proposes a backward-compatible SQLite schema migration (Version 2), outlines a modern UI layout, and defines a phased implementation and testing plan.

---

## 1. Existing Features Verified in Source Code

The following capabilities were directly verified through source inspection and automated testing (201 passing tests):

### 1.1 Source File Ingestion & Immutability (`src/udemy_link_manager/services/link_loader.py`)
- **Read-Only Guarantees**: Opens files using read-only standard file handles. Bit-for-bit SHA-256 validation proves that `data/urls/udemy_links.txt` and `data/urls/latest_run_links.txt` are never altered, truncated, or modified by the Link Manager (`TestProductionDataImmutability`).
- **Flexible Source Selection**:
  - `Permanent Archive`: Reads `data/urls/udemy_links.txt` (`load_permanent_archive()`).
  - `Latest Run`: Reads `data/urls/latest_run_links.txt` (`load_latest_run()`).
  - `Combined`: Unions both sources in memory and deduplicates without touching disk files (`load_combined()`).
  - `Custom File`: Loads arbitrary `.txt` files selected via file dialog (`load_from_path()`).
- **Validation & Duplicate Detection**:
  - `is_valid_udemy_url()` (`link_validator.py`): Validates scheme (`http`/`https`), host (`udemy.com`, `*.udemy.com`), and course path structure; rejects lookalikes, non-Udemy domains, and script injection.
  - Intra-source duplicates are flagged with `LinkStatus.DUPLICATE` during initial load without discarding the row.

### 1.2 URL Normalization & Parameter Preservation (`src/udemy_link_manager/services/link_normalizer.py`)
- **Canonical Normalization**: Standardizes host to `www.udemy.com`, lowercases course paths, collapses redundant slashes, and sorts query parameters (`canonicalize_url()`).
- **Strict Coupon Preservation**: Extracts and preserves `couponCode` parameters with their exact original casing (`extract_coupon_code()`).
- **Tracking Parameter Sanitization**: Discards tracking tags (`utm_source`, `utm_medium`, `utm_campaign`, `utm_term`, `utm_content`, `ref`, `referralCode`, `fbclid`, `gclid`, `source`, `xref`, `deal_code`, etc.) during canonicalization to ensure distinct affiliate URLs resolve to the same underlying course.
- **Original URL Launch**: Passes the `original_url` to the browser launcher so that full parameters are delivered to the browser.

### 1.3 Asynchronous Batch Opening Engine (`src/udemy_link_manager/workers/opening_worker.py` & `services/batch_manager.py`)
- **Batch Sizing**: Supports 10, 20, 30, 50, 100, Custom (1..10,000), and Remaining links.
- **Inter-Launch Pacing**: Configurable delays (0.5s, 1.0s default, 2.0s, 3.0s, custom) prevent overwhelming the OS shell or browser.
- **Asynchronous Execution**: `OpeningWorker` runs in a dedicated `QThread`. The Qt event loop remains fluid; no GUI freezing or Windows "Not Responding" events.
- **Cooperative Controls**:
  - `pause()`: Sets `_is_paused = True`, pausing between launches without terminating the queue.
  - `resume()`: Clears pause and continues the current batch.
  - `stop()`: Sets `_is_stopped = True`, breaks the launch loop, and records the session status as `stopped`.
  - Responsive sleep: 50ms slicing during inter-launch delays ensures `stop()` responds instantaneously.
- **Browser Launch Semantics**:
  - Uses `webbrowser.open_new_tab(url)` in `DefaultBrowserLauncher` (`browser_service.py`).
  - **Tabs Remain Open**: Never closes browser windows or tabs.
  - Does not automate login or course enrollment.
  - `MockBrowserLauncher` allows 100% offline testing without launching real browser tabs.

### 1.4 Persistent Tracking Database (`src/udemy_link_manager/database/tracking_db.py`)
- **Storage Path**: `data/state/opened_links.sqlite3`.
- **Concurrency & WAL Mode**: Configured with `PRAGMA journal_mode=WAL;` and `PRAGMA synchronous=NORMAL;`, guarded by Python `threading.RLock()`.
- **Tables**:
  - `opened_links`: Stores canonical URL, original URL, source file, `first_opened_at`, `last_opened_at`, `opening_status`, `open_count`, and `last_error`. Unique index on `canonical_url`.
  - `opening_sessions`: Logs `started_at`, `completed_at`, `total_requested`, `total_launched`, `total_failed`, `total_skipped`, `batch_size`, `delay_seconds`, and `status`.
  - `app_settings`: Key-value store persisting last-used source, custom path, batch size, and delay for "Continue Where I Left Off".
- **Tracking Logic**:
  - `record_launch_success()`: Inserts or updates row, sets status to `launch_requested`, increments `open_count`, updates `last_opened_at`.
  - `record_launch_failure()`: Sets status to `launch_failed` and stores error message.
  - `record_skipped()` / `record_unskipped()`: Manages user-skipped link states.
  - `reset_history()`: Clears `opened_links` while leaving text archives untouched.

### 1.5 Desktop UI & Performance Safeguards (`src/udemy_link_manager/ui/`)
- **Virtualized Model/View**: `LinkTableModel` (`QAbstractTableModel`) renders cells on demand. 6,317 course rows load in $< 0.1$s and consume $< 15$ MB of RAM.
- **Fast Filter Proxy**: `LinkFilterProxyModel` provides real-time search (`Ctrl+F`) and status filtering (`All`, `Remaining`, `Opened`, `Failed`, `Skipped`).
- **Real-Time Dashboard**: `DashboardWidget` displays 6 metric cards (Total, Opened, Remaining, Skipped, Failed, Invalid/Dups) and an animated percentage progress bar.
- **Themes**: Modern Dark theme default with Light theme toggle (`styles.py`).
- **Exporting**: `ExportService` exports subsets to `.txt` or `.csv`.
- **Keyboard Shortcuts**: `Ctrl+O` (Browse), `Ctrl+F` (Search), `Ctrl+R` (Reload), `Space` (Pause/Resume), `Esc` (Stop).

---

## 2. Missing Features

The following features were requested in the advanced history and reopening specification but are **completely absent** in the current code:

| Missing Feature | Impact & Current Limitation |
|---|---|
| **1. URL-Level Opening Event Log** | There is no event table. If a course is opened multiple times, only the first and last timestamps are retained. All intermediate opening events are lost. |
| **2. Session-to-URL Relationship** | `opening_sessions` only records summary integers. There is no foreign key or join table connecting a session to the specific URLs opened in that session. |
| **3. Session History Browser & Inspection** | The existing `SessionHistoryDialog` only displays a single static string of the *most recent* session. There is no list of past sessions, no date filtering, and no way to inspect which URLs were in a session. |
| **4. "Reopen Last Session" Action** | No mechanism exists to retrieve and launch the exact set of URLs that were opened during the previous batch session. |
| **5. "Reopen Recently Opened (Last N)"** | No mechanism exists to query and reopen the last $N$ links opened within a given time window (e.g. today, past 2 hours). |
| **6. "Retry All Failed" Batch Action** | Failed links can only be retried one-by-one via right-click context menu. There is no one-click toolbar action to launch all failed links as a batch. |
| **7. History Search & Date Range Filters** | Search is restricted to the currently loaded file. There is no search across all historically opened links, and no date filtering (e.g. "Opened this week"). |
| **8. Excel (.xlsx) Export** | `ExportService` only supports `.txt` and `.csv`. Direct Excel spreadsheet generation is not supported. |
| **9. Favorites & Tagging System** | No schema fields or UI controls exist to star/favorite courses or assign custom category tags. |
| **10. Smart Collections** | No ability to create or save dynamic filtered lists (e.g. "Unopened Python Courses", "Failed Links", "Starred Courses"). |
| **11. Analytics & Opening Trends** | No daily/weekly opening charts, velocity tracking, or failure-rate analytics. |
| **12. Startup Session Recovery** | If the app crashes during a batch, the active session remains permanently in `status = 'in_progress'`. No startup routine detects or marks orphaned sessions as `'interrupted'`. |
| **13. Database Backup & Restore Tool** | No user-facing tool to snapshot `opened_links.sqlite3` to a backup file or restore from a previous backup. |
| **14. Schema Versioning Framework** | No `schema_meta` table exists to manage structured, repeatable database migrations. |

---

## 3. Partially Implemented Features

The following capabilities are partially implemented but require enhancement to satisfy the advanced requirements:

| Feature | What Is Implemented | What Is Missing |
|---|---|---|
| **Reopening Opened URLs** | Users can select individual rows in the table (even if `OPENED`) and click "Open Selected" or double-click to launch them. | Automated batch reopening ("Reopen Next 20 Opened", "Reopen Last Session", "Reopen by Date Range"). `open_next_batch()` strictly excludes `OPENED` links. |
| **Session Tracking** | Creates a session row on batch start and updates it on batch completion with total counts and duration. | Does not track *which* URLs were launched in the session; cannot inspect past sessions; cannot resume or reopen past sessions. |
| **Failed Link Retrying** | Context menu has "Retry Failed Link" (`_on_table_context_menu`). Failed links are recorded with `last_error`. | Only operates on single links. No batch retry. If a failed link is later opened successfully, its failure history is completely erased. |
| **History Export** | `ExportDialog` allows exporting links currently marked `OPENED` in the active file to `.txt` or `.csv`. | Cannot export the full historical opening event timeline, cannot export session summaries, and cannot export to Excel `.xlsx`. |

---

## 4. Relevant Source Files and Function Names

| Component | Source File Path | Key Functions & Classes | Audit Notes |
|---|---|---|---|
| **Tracking Database** | `src/udemy_link_manager/database/tracking_db.py` | `TrackingDatabase`<br>`_init_db()` (line 56)<br>`record_launch_success()` (line 142)<br>`record_launch_failure()` (line 170)<br>`create_session()` (line 240)<br>`update_session()` (line 259)<br>`get_last_session()` (line 283) | Lacks event table; lacks session-to-URL linkage; only fetches single latest session; lacks migration meta table. |
| **Worker Thread** | `src/udemy_link_manager/workers/opening_worker.py` | `OpeningWorker`<br>`run()` (line 86)<br>`pause()` (line 64)<br>`resume()` (line 69)<br>`stop()` (line 74) | Creates session ID on line 93, but never passes `session_id` to `record_launch_success` (line 125); no granular event logging. |
| **Batch Coordination** | `src/udemy_link_manager/services/batch_manager.py` | `BatchManager`<br>`get_eligible_remaining()` (line 29)<br>`get_next_batch()` (line 33)<br>`start_batch()` (line 52) | Strictly filters for `LinkStatus.REMAINING`; lacks methods for reopening queues, session queues, or failed queues. |
| **Source Loader** | `src/udemy_link_manager/services/link_loader.py` | `LinkLoader`<br>`load_from_path()` (line 28)<br>`_process_raw_lines()` (line 79) | Cross-references flat dictionary from `get_all_opened_map()`; no historical event ingestion. |
| **Export Service** | `src/udemy_link_manager/services/export_service.py` | `ExportService`<br>`export_to_txt()` (line 19)<br>`export_to_csv()` (line 33) | Only exports loaded `LinkItem` lists; no Excel `.xlsx` format, no session or event export. |
| **Main Window UI** | `src/udemy_link_manager/ui/main_window.py` | `MainWindow`<br>`_create_source_bar()` (line 172)<br>`_create_batch_bar()` (line 220)<br>`open_next_batch()` (line 560)<br>`open_selected_links()` (line 586)<br>`_open_session_history()` (line 868) | Session History button placed in status bar; lacks History and Analytics views; no dedicated Reopen toolbar controls. |
| **Dialogs** | `src/udemy_link_manager/ui/dialogs.py` | `SessionHistoryDialog` (line 230)<br>`ResetHistoryDialog` (line 88)<br>`ExportDialog` (line 134) | `SessionHistoryDialog` displays only static label of last session; lacks session list, URL table, and reopening actions. |

---

## 5. Existing Database Schema Analysis

### Current Schema DDL (`data/state/opened_links.sqlite3`):

```sql
CREATE TABLE IF NOT EXISTS opened_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_url TEXT NOT NULL UNIQUE,
    original_url TEXT NOT NULL,
    source_file TEXT NOT NULL,
    first_opened_at TEXT NOT NULL,
    last_opened_at TEXT NOT NULL,
    opening_status TEXT NOT NULL,
    open_count INTEGER NOT NULL DEFAULT 1,
    last_error TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_opened_canonical ON opened_links (canonical_url);
CREATE INDEX IF NOT EXISTS idx_opened_status ON opened_links (opening_status);

CREATE TABLE IF NOT EXISTS opening_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    total_requested INTEGER NOT NULL DEFAULT 0,
    total_launched INTEGER NOT NULL DEFAULT 0,
    total_failed INTEGER NOT NULL DEFAULT 0,
    total_skipped INTEGER NOT NULL DEFAULT 0,
    batch_size INTEGER NOT NULL DEFAULT 10,
    delay_seconds REAL NOT NULL DEFAULT 1.0,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

### Limitations of Current Schema:
1. **No Multiple Opening Event History**: `opened_links` enforces `canonical_url UNIQUE`. When a URL is reopened, `last_opened_at` is overwritten and `open_count` is incremented. All intermediate timestamps (2nd, 3rd, 4th opening) are permanently destroyed.
2. **Missing Session-to-URL Foreign Key**: `opening_sessions` has an `id`, but `opened_links` does not reference `session_id`. There is no way to query which URLs were launched during session #1 vs session #5.
3. **Loss of Failure History**: If a link fails on Monday (`launch_failed`, `last_error = "Timeout"`), and succeeds on Tuesday, `record_launch_success` overwrites `opening_status = 'launch_requested'` and sets `last_error = NULL`. The historical record of the Monday failure is erased.
4. **No Tagging or Favorites**: There are no columns for `is_favorite`, `tags`, or user notes.

---

## 6. Data-Integrity and Concurrency Risks

1. **Intermediate Timestamp Loss**: Reopening a link destroys its previous opening timestamp, preventing chronological auditability.
2. **Orphaned Sessions on Process Crash**: If the user ends the application process (or power is lost) while a batch is in progress, the active session row in `opening_sessions` remains stuck in `status = 'in_progress'` with `completed_at = NULL`. The database currently has no startup recovery routine to identify or mark orphaned sessions as `'interrupted'`.
3. **Browser Launch vs Database Record Decoupling**:
   - `self.launcher.launch(item.original_url)` is called first.
   - If successful, `self.db.record_launch_success(...)` is called in its own transaction.
   - If the system crashes in the microsecond between browser launch and database commit, the tab was launched in Windows, but SQLite never records it. On restart, the link remains "Remaining".
   - Current ordering (launch first, then record) is the safer choice because recording an unlaunched link would falsely mark it opened when the user never saw it. However, adding an event log with immediate commit minimizes this race window.
4. **Browser Launch Request vs Page Load Reality**:
   - `webbrowser.open_new_tab(url)` only submits the URL to the OS shell. It does NOT and CANNOT know if the Udemy page finished rendering, expired, or was blocked by a CAPTCHA.
   - The application must continue using accurate status terminology (`launch_requested`) rather than claiming confirmed course enrollment.
5. **Multi-Instance Concurrency**:
   - SQLite WAL mode handles multi-process reads safely. However, if two instances of `open_link_manager.py` are executed simultaneously on the same database, race conditions could occur on `open_count` and session IDs. Adding an application-level lock (or warning) prevents conflicting concurrent batches.

---

## 7. Recommended Database Schema Changes (Version 2)

To support granular event history, session inspection, reopening, favorites, tags, and collections while preserving 100% backward compatibility:

### 7.1 Schema Versioning Table
```sql
CREATE TABLE IF NOT EXISTS schema_meta (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    description TEXT NOT NULL
);
```

### 7.2 Non-Destructive Enhancements to `opened_links`
Add columns via `ALTER TABLE`:
```sql
ALTER TABLE opened_links ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0;
ALTER TABLE opened_links ADD COLUMN tags TEXT DEFAULT '';
ALTER TABLE opened_links ADD COLUMN notes TEXT DEFAULT '';
```

### 7.3 Granular Opening Events Table (`url_opening_events`)
Records every single launch attempt with timestamp, session reference, and outcome:
```sql
CREATE TABLE IF NOT EXISTS url_opening_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES opening_sessions(id) ON DELETE SET NULL,
    canonical_url TEXT NOT NULL,
    original_url TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    event_type TEXT NOT NULL, -- 'initial_batch', 'reopen_selected', 'reopen_session', 'retry_failed', 'manual_single'
    status TEXT NOT NULL,     -- 'launch_requested', 'launch_failed'
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_canonical ON url_opening_events (canonical_url);
CREATE INDEX IF NOT EXISTS idx_events_session ON url_opening_events (session_id);
CREATE INDEX IF NOT EXISTS idx_events_opened_at ON url_opening_events (opened_at);
CREATE INDEX IF NOT EXISTS idx_events_status ON url_opening_events (status);
```

### 7.4 Smart Collections & Tags (`collections` and `collection_items`)
```sql
CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    created_at TEXT NOT NULL,
    is_smart INTEGER NOT NULL DEFAULT 0,
    filter_query_json TEXT
);

CREATE TABLE IF NOT EXISTS collection_items (
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    canonical_url TEXT NOT NULL,
    added_at TEXT NOT NULL,
    PRIMARY KEY (collection_id, canonical_url)
);
```

### 7.5 Backward-Compatible Migration Routine:
1. Wrap migration in a single SQLite transaction with an automatic backup snapshot (`opened_links.sqlite3.v1.bak`).
2. If `schema_meta` is missing:
   - Create `schema_meta`, `url_opening_events`, `collections`, `collection_items`.
   - Apply `ALTER TABLE opened_links ADD COLUMN ...` for new columns.
   - **Backfill Existing Events**: For each existing row in `opened_links`:
     - Insert an event into `url_opening_events` with `opened_at = first_opened_at`, `event_type = 'initial_batch'`, `status = opening_status`.
     - If `open_count > 1` and `last_opened_at != first_opened_at`:
       - Insert an event with `opened_at = last_opened_at`, `event_type = 'reopen'`, `status = opening_status`.
   - Record `version = 2` in `schema_meta`.
3. All existing code querying `opened_links` or `opening_sessions` continues to work with zero code breaks.

---

## 8. Proposed UI Layout & User Experience

We propose a modern **Sidebar Navigation Layout** to organize the expanded feature set without cluttering the main screen:

```text
┌────────────────────────────────────────────────────────────────────────────────────────┐
│  Udemy Link Manager v2.0                                                    [Theme: Dark]│
├──────────────┬─────────────────────────────────────────────────────────────────────────┤
│ NAVIGATION   │  MAIN WORKSPACE                                                         │
│              │                                                                         │
│ [=] Links    │  TOP DASHBOARD:                                                         │
│ [@] History  │  [ Total: 6,317 ] [ Opened: 1,200 ] [ Remaining: 5,117 ] [ Failed: 4 ]  │
│ [~] Sessions │  Progress: [=====================>           ] 19.0%                    │
│ [*] Favorites│ ─────────────────────────────────────────────────────────────────────── │
│ [#] Analytics│  SOURCE BAR:                                                            │
│ [?] Settings │  Source: [Permanent Archive v] [Reload] [Open Folder] [Backup DB...]    │
│              │ ─────────────────────────────────────────────────────────────────────── │
│              │  BATCH CONTROLS:                                                        │
│              │  Batch: [ 10 v ] Delay: [ 1.0s v ] [> Open Next Batch] [Pause] [Stop]    │
│              │  Reopen: [v Reopen Actions: Last Session | Selected | Retry Failed ]    │
│              │ ─────────────────────────────────────────────────────────────────────── │
│              │  SEARCH & FILTER BAR:                                                   │
│              │  [ Search courses, coupons, tags... ] [All] [Remaining] [Opened] [Fav]  │
│              │  [Select All] [Reopen Selected...] [Add Tag...] [Export v]              │
│              │ ─────────────────────────────────────────────────────────────────────── │
│              │  INTERACTIVE TABLE (Model/View Virtualized):                            │
│              │  [#] [*] Course Name          Coupon     Status    Opened At     Tags   │
│              │  1   *   Python Masterclass   FREE100    Opened    2026-11-23    python │
│              │  2       JS Bootcamp 2026     NOV26      Remaining -             web    │
│              │  3       React Full Course    -          Failed    2026-11-23    -      │
├──────────────┴─────────────────────────────────────────────────────────────────────────┤
│ STATUS: Ready. Last session: 20 opened (21.4s). Interrupted sessions recovered: 0.     │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

### Detailed Workspace Views:
1. **Links View (Enhanced Main View)**:
   - High-performance virtualized table with added **Favorite Star** toggle and **Tags** column.
   - Batch control bar enhanced with a dedicated **Reopen Actions Dropdown**:
     - `Reopen Selected Links`
     - `Reopen Last Session (20 links)`
     - `Retry All Failed Links (4 links)`
     - `Reopen Recently Opened (Last N)...`
2. **History & Events View**:
   - Chronological audit log showing every single opening attempt.
   - Filter by date range (Today, Yesterday, Last 7 Days, Custom Date Range).
   - Filter by event type (`Initial`, `Reopen`, `Retry Failed`).
   - Actions: "Reopen Selected Events", "Export History to CSV / Excel".
3. **Sessions View**:
   - **Master-Detail Layout**:
     - Top table: List of all sessions with start time, duration, batch size, launched count, failure count, and status (`completed`, `stopped`, `interrupted`).
     - Bottom table: Exact URLs launched in the selected session.
     - Actions: "Reopen Entire Session", "Export Session Details", "Resume Interrupted Session".
4. **Favorites & Smart Collections View**:
   - Manage starred courses and custom collections ("Python", "WebDev", "Machine Learning").
   - Filter and launch collections in batches.
5. **Analytics View**:
   - Launch velocity charts (courses opened per day / week).
   - Success vs. failure rate distributions.
   - Most active launch hours and session duration summaries.
6. **Settings & Maintenance View**:
   - "Backup Tracking Database Now" (saves timestamped copy to `data/state/backups/`).
   - "Restore Tracking Database from Backup" (with hash check and safety confirmation).
   - "Verify Database Integrity" (runs `PRAGMA integrity_check`).

---

## 9. Recommended Implementation Phases

To ensure stability, safety, and 100% regression protection, the implementation should be executed in 5 modular phases:

### Phase 1: Database Architecture & Safe Migration
- Implement `schema_meta` and Version 2 schema migration in `TrackingDatabase`.
- Create `url_opening_events`, `collections`, `collection_items`.
- Add `is_favorite`, `tags`, and `notes` columns to `opened_links`.
- Implement `backup_database()`, `restore_database()`, and `verify_database_integrity()`.
- Implement startup crash recovery to transition orphaned `'in_progress'` sessions to `'interrupted'`.
- Add comprehensive migration, backup, and rollback unit tests.

### Phase 2: Granular Event Logging & Reopening Core Engine
- Update `OpeningWorker` to accept `session_id`, `event_type`, and record granular event rows in `url_opening_events`.
- Update `BatchManager` to support:
  - `get_session_items(session_id)`
  - `get_failed_items()`
  - `get_recently_opened_items(limit, hours)`
  - `start_reopen_batch(items, batch_size, delay)`
- Unit tests verifying that reopening creates new event rows while properly updating master counters without data erasure.

### Phase 3: Session History & Event Inspection UI
- Build `SessionHistoryView` (Master-detail: session list + session URL table).
- Build `HistoryEventsView` (Chronological event table with date range picker).
- Add "Reopen Last Session", "Reopen Selected", and "Retry All Failed" toolbar buttons.
- Implement CSV and Excel (`.xlsx`) export for sessions and event logs.

### Phase 4: Favorites, Tags & Smart Collections
- Add interactive favorite star column and tag editor dialog.
- Implement `CollectionsView` for user-defined and smart filter collections.
- Connect collection batch opening to `BatchManager`.

### Phase 5: Analytics Dashboard & Final Verification
- Implement daily/weekly launch velocity charts and metrics cards.
- Run complete automated test suite (ensuring all 201 existing tests + all new tests pass).
- Verify production file immutability (`udemy_links.txt` and `seen_messages.json` bit-for-bit preserved).
- Verify clean distribution ZIP packaging and credential scanner.

---

## 10. Testing Strategy

1. **Migration & Integrity Tests**:
   - Test upgrading a Version 1 database to Version 2 without data loss.
   - Test that existing 10 opened links and 1 session are fully preserved and backfilled into `url_opening_events`.
   - Test automatic rollback on migration error.
2. **Reopening & Event Logging Tests**:
   - Test that multiple openings of the same URL create multiple records in `url_opening_events` and correctly increment `open_count` in `opened_links`.
   - Test "Reopen Last Session" retrieves the exact URLs from that session.
   - Test "Retry All Failed" launches only failed links and updates status to `OPENED` upon success.
   - Test crash recovery: simulate an unclosed session and verify startup routine marks it `'interrupted'`.
3. **Backup & Restore Tests**:
   - Test `backup_database()` creates a verified valid SQLite copy.
   - Test `restore_database()` restores records accurately with integrity checks.
4. **Export Tests**:
   - Test exporting history events and session details to both CSV and Excel (.xlsx) formats.
5. **UI & Performance Tests**:
   - Headless offscreen Qt tests for `SessionHistoryView`, `HistoryEventsView`, and `AnalyticsView`.
   - Virtualized model performance test verifying that 50,000 historical events load in $< 0.1$s with negligible RAM consumption.
6. **Regression Tests**:
   - All 161 existing Telegram scraper tests must continue passing (100% pass rate).
   - All 40 existing Link Manager tests must continue passing.
   - Production file hashes must remain identical.

---

## 11. Backward-Compatibility Requirements

1. **Scraper Independence**: The Telegram scraper (`main.py`) does not access SQLite and must remain 100% untouched.
2. **Source File Immutability**: `data/urls/udemy_links.txt` and `data/urls/latest_run_links.txt` must remain completely untouched.
3. **Checkpoint Immutability**: `data/checkpoints/seen_messages.json` must remain completely untouched.
4. **SQLite Data Preservation**: The existing 10 opened links, 1 session, and application settings must be preserved seamlessly during the migration to Version 2.
5. **Clean Distribution Packaging**: All newly created database backup files (`*.sqlite3.bak`) and temporary files must be explicitly excluded from the distributable ZIP archive.

---

## 12. Conclusion & Next Steps

The audit confirms that the existing Link Manager provides a solid, stable foundation. The recommended architecture introduces granular event tracking, session traceability, and flexible reopening workflows while maintaining strict data safety and high performance on 16 GB RAM systems.

**Awaiting user review and approval before proceeding with Phase 1 implementation.**
