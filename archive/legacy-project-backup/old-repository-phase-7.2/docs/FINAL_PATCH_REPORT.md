# FINAL AUDIT & REMEDIATION REPORT — Udemy Coupon Scraper

## Executive Summary

This report documents the final security, migration, and persistence hardening performed on the **Udemy Coupon Scraper from Course Folder Telegram** following the final independent audits.

All requirements have been completely resolved:
1. **Missing-Playwright Transactional Persistence**: In `resolve_pending()` (`src/udemy_scraper/url_resolver.py`), when importing Playwright raises `ImportError`, pending IDs are added to a candidate failed set, a candidate checkpoint is constructed and persisted to disk. If persistence fails, `CheckpointPersistenceError` is raised and active memory remains untouched; only after successful disk persistence is `cp.failed_ids` updated in memory.
2. **Portable Test Fixture for Fingerprint Verification**: Replaced test dependencies on `backups/2026-10-31_144734/seen_messages.json` with a dedicated test fixture `tests/fixtures/verified_historical_ids.json`. The test verifies that the fixture's computed fingerprint equals the fixed trusted constant `HISTORICAL_CHECKPOINT_FINGERPRINT` without calculating the expected value dynamically, making tests fully portable inside clean distribution archives where backups are excluded.
3. **Exact Legacy Checkpoint Fingerprint**: Replaced heuristic boundary checks with a trusted, immutable SHA-256 fingerprint calculated over the 10,000 sorted, normalized IDs from the independently verified original checkpoint (`HISTORICAL_CHECKPOINT_FINGERPRINT = "1cacab591601024a801227158fb9235f2b8664f1ffcd3a2478d5c5e0d9b1379f"`). Any altered, synthetic, or sparse ID sets are strictly partitioned into consecutive ranges without coverage invention, preserving all original IDs and keeping the contiguous high-water mark (HWM) from bridging the historical gap (5115–32810).
4. **Enhanced Security Scanner & Clean Distribution**: `scripts/maintenance/scan_secrets.py` was updated to inspect all 86 repository files (including tests, verification scripts, reports, documentation, and archive scripts) without blanket file or line skips. Values are strictly masked to prevent secret leakage in output. An independent ZIP archive inspection audits the 80 entries in `dist/udemy_coupon_scraper_hardened.zip`, verifying zero prohibited files (`.env`, `*.session`, `*.log`, production databases) and zero secrets.
5. **Hardcoded Credential Sanitisation**: All hardcoded credentials across active code, archive scripts, and documentation were removed and replaced with environment variable loading.
7. **Two-File URL Storage Architecture**: Implemented a decoupled URL storage system:
   - `data/urls/udemy_links.txt`: Permanent master archive that never truncates or replaces URLs, accumulating unique Udemy coupons across all runs.
   - `data/urls/latest_run_links.txt`: Execution-specific file that is cleared to 0 bytes at startup, populated strictly with newly discovered unique URLs from the current run, and remains 0 bytes if no new URLs are found.
   - Synchronous hardware flush (`f.flush()`, `os.fsync()`) across both files in `save_url()` with in-memory deduplication state updated only upon successful write.
   - Full integration with both direct message extraction and indirect Playwright resolver.
   - 12 new automated regression tests bringing total suite to 161 tests (100% passing).

---

## 1. Remediation Details

### 1.1 Missing-Playwright Persistence Path (`src/udemy_scraper/url_resolver.py`)
- **Vulnerability Eliminated**: Previously, if Playwright raised `ImportError`, pending message IDs were appended directly to `cp.failed_ids` in active memory without persisting to disk or verifying save success.
- **Implementation**:
  - `candidate_seen = set(cp.seen_ids)` and `candidate_failed = set(cp.failed_ids)` are copied from the active checkpoint.
  - All pending message IDs are added to `candidate_failed`.
  - A candidate checkpoint is instantiated:
    ```python
    candidate_cp = Checkpoint(
        version=cp.version,
        seen_ids=candidate_seen,
        failed_ids=candidate_failed,
        high_water_mark=cp.high_water_mark,
        latest_scanned_id=cp.latest_scanned_id,
        scanned_ranges=list(cp.scanned_ranges),
    )
    ```
  - `save_checkpoint(candidate_cp)` is called prior to any active memory mutation.
  - If persistence fails, `CheckpointPersistenceError` is raised immediately.
  - `cp.failed_ids = candidate_failed` is executed **only** after disk persistence succeeds.
  - Unresolved statistics (`stats[S_UNRESOLVED] += len(pending)`) are retained.

### 1.2 Portable Test Fixture (`tests/fixtures/verified_historical_ids.json` & `tests/conftest.py`)
- **Issue Eliminated**: Checkpoint regression tests previously read directly from `backups/2026-10-31_144734/seen_messages.json`. Because `backups/` is strictly excluded from distributable archives, running tests from the unpacked ZIP archive would fail with `FileNotFoundError`.
- **Implementation**:
  - Created `tests/fixtures/verified_historical_ids.json` containing the exact 10,000 verified baseline message IDs.
  - Exposed session fixtures `verified_historical_data` and `verified_historical_ids` in `tests/conftest.py`.
  - Updated all tests in `tests/test_checkpoint.py` to use these fixtures.
  - Validated that `compute_ids_fingerprint(verified_historical_ids) == HISTORICAL_CHECKPOINT_FINGERPRINT` without dynamic calculation.

### 1.3 Exact Legacy Checkpoint Fingerprint (`src/udemy_scraper/checkpoint_manager.py`)
- **Implementation**:
  - Immutable trusted migration constant:
    ```python
    HISTORICAL_CHECKPOINT_FINGERPRINT = (
        "1cacab591601024a801227158fb9235f2b8664f1ffcd3a2478d5c5e0d9b1379f"
    )
    ```
  - `_is_verified_historical_checkpoint(ids)` verifies both `len(ids) == 10_000` and `compute_ids_fingerprint(ids) == HISTORICAL_CHECKPOINT_FINGERPRINT`.
  - If the fingerprint does not match, the migration uses strictly consecutive range construction (`_consecutive_ids_to_ranges(ids)`).
  - Every original ID is preserved in `seen_ids`.
  - For the verified original checkpoint, contiguous HWM is set to 5114, and the historical gap 5115–32810 remains completely unscanned until actual recovery.

### 1.4 Security Scanner & Distribution Audit (`scripts/maintenance/scan_secrets.py`)
- **No Blanket Exclusions**: Tests, verification scripts, report files, archived scripts, and documentation are all actively inspected (86 repository files).
- **Targeted Candidate Validation**: Inspects matched candidate values and verifies fallback defaults of `os.getenv`.
- **Redaction / Masking**: Secret matches are masked (e.g. `123...[REDACTED]...789`) so no real credentials or tokens are printed.
- **Independent ZIP Archive Audit**:
  - Scans all 80 entries inside `dist/udemy_coupon_scraper_hardened.zip`.
  - Verifies zero forbidden files (`.env`, `*.session`, `*.log`, `seen_messages.json`, `udemy_links.txt`, `latest_run_links.txt`).
  - Reads and inspects the text contents of every file in the ZIP archive against the full credential rule set.
  - Current status: **0 findings (PASS)**.

### 1.5 Two-File URL Storage System (`src/udemy_scraper/storage.py`, `config/settings.py`, `src/udemy_scraper/cli.py`)
- **Decoupled Architecture**: Separated permanent master archive from latest execution discovery:
  - `data/urls/udemy_links.txt`: All-time master archive. Append-only, never truncated, preserves historical URLs (6,317 unique URLs).
  - `data/urls/latest_run_links.txt`: Per-run output containing ONLY newly discovered unique URLs from the current execution.
- **Execution Startup Truncation**:
  - `cli.py` invokes `clear_latest_run_urls()` immediately upon acquiring the process file lock inside `main()`.
  - Truncates `latest_run_links.txt` to 0 bytes before scanning begins, guaranteeing no stale links remain even if execution terminates early.
  - If 0 new URLs are discovered during the run, the file remains exactly 0 bytes.
- **Atomic Dual Persistence with Hardware Sync**:
  - `save_url(url, existing, output_file=None, latest_output_file=None)` serves as the single source of truth for both direct Telegram message extraction and async Playwright redirect resolution.
  - Appends to `udemy_links.txt` with `flush()` and `os.fsync()`.
  - Appends to `latest_run_links.txt` with `flush()` and `os.fsync()`.
  - In-memory deduplication set (`existing.add(url)`) is updated **only** after both physical disk writes complete successfully.
  - If writing to `latest_run_links.txt` raises `OSError`, the exception propagates, leaving active memory unmutated for safe recovery.
- **Automated Test Isolation**:
  - `tests/conftest.py` autouse fixture `isolate_production_data` monkeypatches both `storage.LATEST_RUN_OUTPUT_FILE` and `config.LATEST_RUN_OUTPUT_FILE` to temporary paths, permanently safeguarding the production `latest_run_links.txt` and `udemy_links.txt`.
- **Distribution Exclusions**:
  - `scripts/maintenance/build_distributable_zip.py` explicitly excludes `latest_run_links.txt`.
  - `scripts/maintenance/scan_secrets.py` enforces prohibition of `latest_run_links.txt` in the distribution ZIP archive.
- **Inspection Command**:
  - Documented PowerShell inspection command: `notepad data\urls\latest_run_links.txt`.

### 1.6 Udemy Link Manager Desktop Application (`src/udemy_link_manager/`, `open_link_manager.py`)
- **Independent Desktop GUI Architecture**: Built with PySide6 (Qt Widgets, QThread, Model/View architecture) operating completely decoupled from the Telegram scraping engine:
  - Entry point: `open_link_manager.py` (offline smoke test: `py -3.12 open_link_manager.py --test`).
  - Never connects to Telegram, modifies checkpoints, or requires Telegram credentials.
- **Safe Read-Only Source Loading**:
  - `LinkLoader` loads from Permanent Archive (`data/urls/udemy_links.txt`), Latest Run (`data/urls/latest_run_links.txt`), Combined view, or user-selected custom `.txt` files.
  - Strictly preserves original source files: zero modifications or deletions.
  - Categorizes duplicates and non-Udemy/invalid URLs cleanly.
- **Persistent Opened-Link Tracking (`data/state/opened_links.sqlite3`)**:
  - SQLite database in WAL mode with transactional updates.
  - `opened_links` table stores canonical course URL, original URL, source file, first/last opened timestamps, launch status (`launch_requested`, `launch_failed`, `skipped`), and error messages.
  - **Never reopens previously opened links automatically**: subsequent batch runs automatically skip already launched links.
  - Normalizes canonical URLs while strictly preserving coupon codes (`couponCode=...`) and stripping irrelevant tracking tags (`utm_*`).
- **Memory-Efficient Batch Opening & Background Execution**:
  - Batch size options: 10, 20, 30, 50, 100, Custom, or Remaining links.
  - Configurable inter-launch delays (0.5s, 1.0s default, 2.0s, 3.0s, or custom) to protect browser responsiveness and prevent flood blocks.
  - `OpeningWorker` runs in a dedicated `QThread`, emitting Qt signals for live dashboard updates without freezing the GUI.
  - Live cooperative **Pause**, **Resume**, and **Stop** controls.
  - Virtualized `QTableView` with `LinkTableModel` (`QAbstractTableModel`) handles 6,000+ links effortlessly with minimal RAM consumption.
  - Browser integration uses Python's standard `webbrowser.open_new_tab()`: tabs remain open (never closed automatically).
- **Productivity & Safety Features**:
  - "Continue Where I Left Off": Saves and restores last-used source, batch size, and delay across restarts.
  - Instant search and status filtering (All, Remaining, Opened, Failed, Skipped).
  - Export dialog: exports subsets to plain text (.txt) or CSV (.csv).
  - Reset history dialog with explicit warning: resets SQLite tracking table while leaving source files 100% untouched.
  - Dark and Light theme toggle.

---

## 2. Comparative Data Integrity Audit

A comprehensive comparative audit was performed across baseline backups and active data files:

| Attribute | Pristine Baseline (`backups/2026-10-31_144734/`) | Pre-Implementation Backup (`backups/2026-11-16_213925_pre_two_file_storage/`) | Active Database (`data/`) | Comparison & Status |
|---|---|---|---|---|
| **Checkpoint Path** | `seen_messages.json` | `seen_messages.json` | `data/checkpoints/seen_messages.json` | Bit-for-bit identical to pre-implementation state |
| **Checkpoint IDs** | 10,000 processed IDs | 11,294 processed IDs | 11,294 processed IDs | **100% Match** |
| **Contiguous HWM** | 5,114 | 5,114 | 5,114 | Preserved across gap |
| **Checkpoint SHA-256**| `ebb8761f...` | `8ec4feb235abff9d9ac58a849b469e4237fc065447dad7e02301bfc4a2736ade` | `8ec4feb235abff9d9ac58a849b469e4237fc065447dad7e02301bfc4a2736ade` | **100% Match** |
| **Master URL Path** | `udemy_links.txt` | `udemy_links.txt` | `data/urls/udemy_links.txt` | Preserved master archive |
| **Master URL Lines** | 5,668 lines | 6,323 lines | 6,323 lines | **100% Match** |
| **Master Unique URLs**| 5,668 URLs | 6,317 URLs | 6,317 URLs | **100% Match** |
| **Master URL SHA-256**| `29eb9b21...` | `f8d8650886e7281425872399c670591668a67d4739d6ea5be345b1276a8fff9b` | `f8d8650886e7281425872399c670591668a67d4739d6ea5be345b1276a8fff9b` | **100% Match** |
| **Latest Run File** | N/A | N/A | `data/urls/latest_run_links.txt` | 0 bytes (clean state) |

All 6,317 production unique URLs and all 11,294 checkpoint IDs are 100% preserved.

---

## 3. Test Suite & Validation Summary

### 3.1 Automated Tests (201 Total Tests)
```text
============================= 201 passed in 8.20s =============================
```

The test suite contains **201 automated offline tests** (161 existing scraper tests + 40 new link manager tests):

#### Dedicated Link Manager Test Suite (`tests/test_link_manager/` — 40 Tests):
1. **Validation & Normalization (10 tests)**:
   - Valid Udemy URLs accepted, non-Udemy domains rejected, lookalikes rejected, unsupported schemes rejected, empty/malformed URLs rejected.
   - Canonical URL normalization: host and path standardization, query parameter sorting, tracking parameters stripped.
   - Coupon code preservation: exact coupon code values and casing strictly preserved.
   - Course slug extraction.
2. **Persistent Tracking Database (9 tests)**:
   - SQLite creation, WAL mode configuration, thread safety.
   - Launch success recording, timestamp updating, open counter incrementing.
   - Launch failure recording with detailed error messages.
   - Skipped and unskipped link state transitions.
   - Fast $O(1)$ in-memory bulk status map lookup (`get_all_opened_map`).
   - History reset: clears database records while leaving text archive untouched.
   - Session lifecycle tracking and metrics recording.
   - Key-value application settings storage ("Continue Where I Left Off").
   - Transactional safety and automatic rollback on failure.
3. **Link Loading & Immutability (8 tests)**:
   - Loading from permanent archive, latest run, combined view, and custom paths.
   - Empty file handling (returns empty list and zero counters).
   - Missing file handling.
   - Intra-source duplicate detection (subsequent duplicate entries flagged `DUPLICATE`).
   - Cross-referencing tracking database (sets `OPENED`, `FAILED`, `SKIPPED`, or `REMAINING`).
   - Source file immutability: verifies bit-for-bit identical SHA-256 before and after loading.
4. **Batch Management & Background Worker (5 tests)**:
   - Batch sizing (10, 20, 30, custom, and remaining links).
   - Prevention of automatic reopening: subsequent batches skip already opened links.
   - MockBrowserLauncher: launches without real browser tabs.
   - Worker execution: signal dispatching, live progress updates, database persistence.
   - Worker cooperative pause, resume, and stop controls.
5. **Export Service (2 tests)**:
   - Export to plain text (.txt, one URL per line).
   - Export to CSV (.csv, full metadata: Index, Course Name, URL, Status, Coupon Code, Timestamps).
6. **Production Data Immutability (1 test)**:
   - Proves `data/urls/udemy_links.txt`, `data/urls/latest_run_links.txt`, and `data/checkpoints/seen_messages.json` remain bit-for-bit identical during link manager operations.
7. **Virtualized UI Models & Performance (5 tests)**:
   - `LinkTableModel`: dimensions, headers, text display, color formatting, tooltips.
   - `LinkFilterProxyModel`: status filtering (Remaining, Opened, Failed, Skipped).
   - `LinkFilterProxyModel`: instant keyword search filtering.
   - Large list performance: verifies loading and accessing 7,000 links in $< 0.1$s with negligible RAM consumption.
   - `MainWindow`: offline smoke test and widget initialization.

#### Scraper Regression Coverage (161 Tests):
- `test_storage.py` (12 tests)
- `test_url_extraction.py` (22 tests)
- `test_checkpoint.py` (19 tests)
- `test_gap_recovery.py` (17 tests)
- `test_incremental.py` (15 tests)
- `test_backup.py` (8 tests)
- `test_error_handling.py` (12 tests)
- `test_security.py` (4 tests)
- `test_message_processor.py` (52 tests)

### 3.2 Offline Smoke / Self-Tests
- Scraper built-in self-test (`py -3.12 main.py --test`):
  ```text
  All 25 self-tests passed.
  ```
- Link Manager offline initialization test (`py -3.12 open_link_manager.py --test`):
  ```text
  [OK] Udemy Link Manager v1.0.0 initialized successfully in offline test mode.
  ```

### 3.3 Data Integrity Verification (`scripts/maintenance/verify_data_integrity.py`)
```text
ALL DATA INTEGRITY CHECKS COMPLETED.
```
- Permanent URL Archive: 6,317 unique URLs (6,323 lines, SHA-256 `f8d86508...`). Preserved 100%.
- Checkpoint: 11,294 seen IDs, HWM 5,114, SHA-256 `8ec4feb2...`. Preserved 100%.
- Latest Run: 0 bytes. Preserved 100%.

### 3.4 Security & Distribution Audit (`scripts/maintenance/scan_secrets.py`)
```text
======================================================================
HARDENED SECURITY SCANNER — CREDENTIALS & DISTRIBUTION AUDIT
======================================================================
Repository scan complete: 115 files inspected.

--- Scanning Distribution ZIP Archive: udemy_coupon_scraper_hardened.zip ---
Total entries in archive: 108

======================================================================
SCAN AUDIT RESULTS
======================================================================
[PASS] Zero exposed secrets or forbidden files detected across repository and ZIP archive.
======================================================================
```
```
