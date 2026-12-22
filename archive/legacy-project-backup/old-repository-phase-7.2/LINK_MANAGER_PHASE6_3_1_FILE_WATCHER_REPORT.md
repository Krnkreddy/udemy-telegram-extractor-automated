# LINK MANAGER — PHASE 6.3.1: SCRAPER FILE WATCHER & RELOAD BANNER REPORT

**Project:** Udemy & Telegram — Link Manager (`<REPO_ROOT>`)  
**Milestone:** Phase 6.3.1 (CAND-05 ONLY — CAND-06 Not Started)  
**Predecessor:** Phase 6.2 — PASS  
**Environment:** Windows / Python 3.12.10 / PySide6 / pytest 9.2.0  
**Verdict:** **PASS** — Authoritative Qt filesystem watcher, nonintrusive reload banner, and safe snapshot reload implemented and deterministically verified; full repository suite passed (`672 passed` across `37` files); all five protected production baselines preserved byte-for-byte.

---

## 1. Architecture & Authoritative Input Decision

### 1.1 Scraper Output vs. Link Manager Input Analysis

Inspection of [storage.py](src/udemy_scraper/storage.py#L34-L146), [config.py](src/udemy_link_manager/config.py#L22-L27), and [link_loader.py](src/udemy_link_manager/services/link_loader.py#L60-L90) established the following relationship:

- `data/urls/udemy_links.txt` (`PERMANENT_ARCHIVE_FILE`): Cumulative append-only canonical URL output (`clear_latest_run_urls()` never modifies it; new URLs are appended and `os.fsync()`ed). This is Link Manager's **default and primary authoritative input** (`current_source_type == "permanent"`).
- `data/urls/latest_run_links.txt` (`LATEST_RUN_FILE`): Ephemeral per-run output truncated to `0` bytes at the start of every scraper execution and populated incrementally alongside `udemy_links.txt`.
- `data/checkpoints/seen_messages.json` & `data/state/opened_links.sqlite3`: Internal scraper state / Link Manager persistence DB — never URL list inputs.

Accordingly, `resolve_authoritative_paths()` in [file_watcher.py](src/udemy_link_manager/services/file_watcher.py#L45-L66) binds `ScraperFileWatcher` strictly to the active loaded input:
- **`permanent` (default):** watches **only** `PERMANENT_ARCHIVE_FILE` (`udemy_links.txt`). Writes to sibling files in `data/urls/` (such as `latest_run_links.txt` or `.tmp` files), checkpoints, or SQLite DB files do **not** trigger reload notifications.
- **`latest_run` / `combined` / `custom`:** watches only `[LATEST_RUN_FILE]`, `[PERMANENT_ARCHIVE_FILE, LATEST_RUN_FILE]`, or `[custom_path]` respectively.

### 1.2 Chosen Qt-Native Watcher Architecture

`ScraperFileWatcher` ([file_watcher.py](src/udemy_link_manager/services/file_watcher.py#L140-L442)) is implemented as a lightweight `QObject` parented directly to `MainWindow` running strictly on the Qt GUI event-loop thread (zero background threads and zero polling loops):

- **Qt Signals & Debouncing:** Wraps `QFileSystemWatcher` (`fileChanged` + `directoryChanged`) with single-shot `QTimer` instances (`_debounce_timer` defaulting to `250 ms`, plus bounded `_retry_timer` defaulting to `150 ms` up to `6` retries).
- **Windows Parent-Directory Filtering:** Registers both the authoritative file(s) and their parent directory in `QFileSystemWatcher` so deletion followed by recreation or `os.replace()` swaps never orphan monitoring. `_on_directory_changed()` performs a lightweight `stat()` check (`_quick_stat`) strictly on `_targets` so modifications to sibling files (`latest_run_links.txt`, `seen_messages.json`, `.tmp`) are ignored immediately before arming timers or reading bytes.
- **Torn-Write & Lock Safety:** `probe_file_fingerprint()` stats `(st_size, st_mtime_ns)` before and after streaming SHA-256 read-only. If an active external writer modifies metadata mid-read or Windows raises a transient `PermissionError`/sharing violation, `transient_busy=True` triggers bounded `_retry_timer` backoff rather than emitting half-written alerts or crashing.
- **Deduplication & State Transitions:** Compares content keys `(exists, size, sha256)` against `_loaded_fingerprints` and `_last_notified_fingerprints`, collapsing redundant OS events into one notification, preserving dismissed state for unchanged content, and distinguishing `"modified"`, `"deleted"`, and `"recreated"` transitions accurately even when a deleted file is recreated with identical bytes.

---

## 2. Watcher Lifecycle & UI Integration

1. **Initialization (`MainWindow`):**
   - [`_init_models`](src/udemy_link_manager/ui/main_window.py#L134-L141) constructs `self.source_watcher = ScraperFileWatcher(self)` and connects `source_changed` and `source_unavailable`.
   - [`_init_ui`](src/udemy_link_manager/ui/main_window.py#L163-L169) inserts `self.reload_banner` (`QFrame#reloadBanner`, created hidden via [`_create_reload_banner`](src/udemy_link_manager/ui/main_window.py#L560-L585)) above `self.table_view`. Theme-consistent styling for Dark and Light themes lives in [styles.py](src/udemy_link_manager/ui/styles.py).
   - [`_sync_source_watcher`](src/udemy_link_manager/ui/main_window.py#L587-L592) configures authoritative target paths and resets baseline fingerprints on startup and after every successful reload or source switch.
2. **External Change Detection:**
   - Emits `source_changed` -> [`_on_external_source_changed`](src/udemy_link_manager/ui/main_window.py#L610-L626) displays the non-blocking banner with **`Reload Now`** and **`Dismiss`** buttons without altering the table, selection, source file, checkpoints, or database.
   - Clicking **`Dismiss`** hides the banner (`_dismiss_reload_banner`); subsequent redundant OS events for the same file content remain suppressed, while a new distinct disk edit displays the banner again.
3. **Replacement / Deletion Recovery:**
   - Both `_sync_watched_paths()` and `_reregister_replaced_file()` re-add recreated or `os.replace()`d files into `QFileSystemWatcher.files()` automatically.
4. **Shutdown Cleanup:**
   - [`closeEvent`](src/udemy_link_manager/ui/main_window.py#L512-L531) calls `self.source_watcher.stop()` (stopping `_debounce_timer` and `_retry_timer` and removing all watched files/directories) while leaving all Phase 6.1.4 worker, reaper, and instance-lock protections intact.

---

## 3. Reload Semantics & Data Preservation

Explicit user reloads (banner **`Reload Now`** or `Ctrl+R` / `Reload (Ctrl+R)`) invoke [`reload_current_source(preserve_existing_on_error=True)`](src/udemy_link_manager/ui/main_window.py#L712-L789):

1. **Active Batch Guard:** If `self.batch_manager.is_busy()`, reload refuses cleanly and keeps active table rows/stats untouched so running `OpeningWorker` callbacks stay consistent.
2. **Two-Phase Validated Snapshot:** Calls [`LinkLoader.load_source_snapshot()`](src/udemy_link_manager/services/link_loader.py#L120-L147) (backed by strict UTF-8 / NUL-byte / readability validation in [`_read_lines_strict()`](src/udemy_link_manager/services/link_loader.py#L95-L118)) into separate `(items, stats)` objects **before** modifying `LinkTableModel`, `BatchManager`, or `DashboardWidget`.
3. **Preservation Guarantees:**
   - Matching canonical URLs preserve tracking statuses (`OPENED`, `SKIPPED`, `FAILED`, `REMAINING`), timestamps/errors, favorites, tags, notes, and collection memberships directly from `TrackingDatabase`.
   - Duplicate canonical URLs in the refreshed file are deterministically flagged `LinkStatus.DUPLICATE`.
   - **Removed Source Links Policy:** Links no longer present in the updated source file are excluded from the refreshed table view and dashboard counts, while their persistent SQLite records (`opened_links`, `opening_events`, curation metadata, `collection_items`) are **never silently deleted**. If re-added later, their saved state automatically re-attaches.
   - **Failure Isolation:** Missing files, `PermissionError`/`OSError`, binary `\x00` corruption, invalid UTF-8, or files containing only invalid/incomplete URL lines (`total_valid == 0 and invalid > 0` when valid links were already loaded) abort snapshot swap safely, keep all loaded data/stats intact, and display the failure on `reload_banner` (`errorState=True`) and `status_bar`. Mixed valid + invalid lines load valid items safely and display the flagged invalid count.
   - **Source Immutability:** Reload never opens any URL file for write, never modifies checkpoints, and never alters the SQLite schema.
4. **Post-Reload UI Refresh:** Restores active sort column/order via `table_view.sortByColumn(...)`, retains active proxy filters (`_populate_filter_dropdowns()`, checked filter buttons), and restores row selection + current focus for surviving canonical URLs via [`_capture_selection_and_sort`](src/udemy_link_manager/ui/main_window.py#L644-L668) / [`_restore_selection_and_sort`](src/udemy_link_manager/ui/main_window.py#L670-L710).

---

## 4. Modified & Added Files Inventory

| File | Change Summary | Lines | Size (B) | SHA-256 |
|---|---|---:|---:|---|
| [file_watcher.py](src/udemy_link_manager/services/file_watcher.py) | New Qt `ScraperFileWatcher` service & fingerprint helpers | 442 | 15,878 | `4AD72AB54EB414BB96856E9D5EBF67653A4CBFDC7E58123CAA940132433721C2` |
| [link_loader.py](src/udemy_link_manager/services/link_loader.py) | Added `SourceLoadError`, `_read_lines_strict`, `load_source_snapshot` | 256 | 10,483 | `20A0F4C1717EC954E40EF26617C72F5AA43AA71EC0643028CBDEBA234C378F95` |
| [styles.py](src/udemy_link_manager/ui/styles.py) | Dark & Light theme QSS styles for `QFrame#reloadBanner` | 461 | 8,889 | `E0BDD87A1FF4F54195C580D4D71E0F159FF7EF26C32972B31F08208D549E019B` |
| [main_window.py](src/udemy_link_manager/ui/main_window.py) | Watcher lifecycle, reload banner, safe snapshot reload, close cleanup | 1,545 | 65,637 | `F6300FD53C44A0394F44275447333CDBBBB6AC0FCCF99BA3C65B32C9754EED19` |
| [test_phase6_3_1_file_watcher.py](tests/test_link_manager/test_phase6_3_1_file_watcher.py) | New deterministic suite (`12` tests for CAND-05) | 534 | 23,875 | `6BCD440803735B2EA5548F2EB0C294F1E92E97A64844ECAA9BC48F41DE7AE444` |

*(Zero edits to `udemy_scraper/`, database schema, Phase 6.1.4 worker/shutdown/lock files, Phase 6.2 sorting/bulk-unskip semantics, or CAND-06.)*

---

## 5. Verification Results (Post-Final-Edit Runs)

All verification stages executed cleanly after the final edit with zero failures and zero skipped tests:

| Stage | Scope | Exact Command | Executed / Total | Passed | Failed / Skipped | Duration | Exit Code |
|---:|---|---|---:|---:|---:|---:|---:|
| 0 | Focused CAND-05 watcher & banner tests | `py -3.12 -m pytest tests/test_link_manager/test_phase6_3_1_file_watcher.py -v` | 12 / 12 | 12 | 0 / 0 | 3.83s | 0 |
| 1 | URL loader, UI model & validation suites | `py -3.12 -m pytest tests/test_link_manager/test_link_loader.py tests/test_link_manager/test_ui_models.py tests/test_link_manager/test_validation_and_normalization.py -v` | 29 / 29 | 29 | 0 / 0 | 7.26s | 0 |
| 2 | `MainWindow` integration suites (`QT_QPA_PLATFORM=offscreen`*) | `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest tests/test_link_manager/test_analytics_main_window_integration.py tests/test_link_manager/test_phase6_2_bulk_unskip_ui.py tests/test_link_manager/test_phase6_3_1_file_watcher.py tests/test_link_manager/test_reopening_engine.py tests/test_link_manager/test_session_history_ui.py -v` | 66 / 66 | 66 | 0 / 0 | 65.95s | 0 |
| 3 | DB, curation, safety & migration suites | `py -3.12 -m pytest tests/test_link_manager/test_tracking_db.py tests/test_link_manager/test_curation_and_collections.py tests/test_link_manager/test_immutability_and_safety.py tests/test_link_manager/test_v2_migration_and_recovery.py -v` | 46 / 46 | 46 | 0 / 0 | 10.83s | 0 |
| 4 | Full Link Manager suite | `py -3.12 -m pytest tests/test_link_manager/ -q` | 506 / 506 | 506 | 0 / 0 | 258.71s | 0 |
| 5 | Full repository suite (single-process) | `py -3.12 -m pytest -q` | 672 / 672 (across 37 `test_*.py` files) | 672 | 0 / 0 | 259.18s | 0 |

**Test Count Reconciliation:** Phase 6.2 closed at `660 passed` across `36` test files. Phase 6.3.1 added `12` deterministic tests in `tests/test_link_manager/test_phase6_3_1_file_watcher.py`, yielding `672 passed` across `37` test files (`660 + 12 = 672`).

---

## 6. Protected Production Baseline Verification (Opening & Closing)

| Protected File | Exists | Expected Size (B) | Actual Size (B) | Opening SHA-256 | Closing SHA-256 | Status |
|---|---:|---:|---:|---|---|---|
| `data/urls/udemy_links.txt` | Yes | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH** |
| `data/urls/latest_run_links.txt` | Yes | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH** |
| `data/checkpoints/seen_messages.json` | Yes | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH** |
| `data/state/opened_links.sqlite3` | Yes | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **MATCH** |
| `dist/udemy_coupon_scraper_hardened.zip` | Yes | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH** |

---

## 7. Known Limitations & Test Environment Notes

- **Windows Transient Replacement Contention:** On Windows, `QFileSystemWatcher` directory monitoring + OS scanners (e.g. Microsoft Defender) can transiently return `WinError 5` / `WinError 32` if an external producer executes `os.replace()` into a watched folder without retry backoff. `udemy_scraper`'s checkpoint saver and Phase 6.3.1's `test_atomic_replace_reregisters_watch_and_detects_subsequent_write` handle this with bounded retry backoff on replacement, while `ScraperFileWatcher` itself opens watched files strictly read-only and retries past transient lock errors via `_retry_timer`.
- **Pre-existing Multi-File Test Note (`*` in Stage 2):** `tests/test_link_manager/test_analytics_main_window_integration.py` defines a local function-scoped `qapp()` fixture that instantiates `QApplication([])` without `QT_QPA_PLATFORM="offscreen"`, shadowing `tests/test_link_manager/conftest.py::qapp`. When `test_analytics_main_window_integration.py` is explicitly invoked first before any `conftest.py::qapp` test without `QT_QPA_PLATFORM=offscreen`, Qt initializes native Windows platform integration where `QApplication.clipboard().text()` returns `''` in headless runs (`test_session_history_ui.py::test_6_copy_and_explicit_browser_launch_actions`). Full directory runs (`tests/test_link_manager/` and `pytest -q`) and explicit `QT_QPA_PLATFORM=offscreen` runs pass 100% (`66/66`, `506/506`, `672/672`). Left `test_analytics_main_window_integration.py` and `conftest.py` untouched per scope rules.
- **Scope Boundary:** CAND-06 (in-app desktop scraper runner) has **not** been started.

**Final Milestone Verdict:** **PASS — Phase 6.3.1 (CAND-05) complete and verified.**
