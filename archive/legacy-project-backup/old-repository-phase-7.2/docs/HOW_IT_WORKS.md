# How It Works

A beginner-friendly explanation of the complete application workflow.

## Overview

The Udemy Coupon Scraper connects to Telegram, reads messages from the
@udemyzap channel, extracts Udemy course coupon URLs, and saves them to
a text file.

## Step-by-Step Workflow

### 1. Startup

```
main.py
  └── cli.py → main()
       ├── Parse command-line arguments (--full, --fill-gaps, --test)
       ├── Load credentials from .env file
       ├── Acquire exclusive file lock (prevent concurrent runs)
       ├── Truncate latest_run_links.txt to 0 bytes (clear previous run links)
       ├── Load checkpoint (which messages were already processed)
       └── Load existing URLs (which URLs were already saved in udemy_links.txt)
```

### 2. Connect to Telegram

```
telegram_client.py → connect()
  ├── Create TelegramClient with saved session
  ├── Attempt to connect
  ├── If connection fails → retry with exponential backoff
  │   (2s, 4s, 8s, 16s, 32s)
  └── Return authenticated client
```

### 3. Scan Messages

The scanner iterates over Telegram messages and processes each one:

```
scanner.py → _scan_messages()
  for each message in channel:
    ├── Skip if message ID already in seen_ids (fast set lookup)
    ├── Call process_message()
    │   ├── Try extract_button_udemy_url()      ← Check inline buttons
    │   ├── Try extract_text_urls()              ← Check text entities
    │   ├── Try extract_indirect_enroll_url()    ← Check for redirects
    │   └── Return (url, indirect_url, status)
    ├── If URL found → save to udemy_links.txt AND latest_run_links.txt (dual-write)
    ├── Add message ID to seen_ids
    └── Every 50 messages → save checkpoint to disk
```

### 4. URL Extraction Priority

The extractor checks four locations for URLs (in this order):

```
1. Inline button URL    (button.type.url or button.url)     ← Most reliable
2. Hidden text-link     (MessageEntityTextUrl)               ← Hidden hyperlink
3. Visible URL entity   (MessageEntityUrl)                   ← URL in text
4. Regex scan           (https?://...)                       ← Fallback
```

Only `udemy.com` URLs are accepted. Non-Udemy enrollment URLs are
queued for Playwright resolution.

### 5. Incremental Scanning (Default Mode)

```
Channel:  ... 5114 [unscanned gap 5115-32810] 32811 ... 37810  37811  37812  ...
               ^                                           ^
               Contiguous HWM                              Latest Scanned ID
               (gapless lower boundary: 5114)              (incremental polling bound: 37810)

API call: iter_messages(min_id=37810) → returns only messages > 37810
```

- **Latest Scanned ID (`latest_scanned_id`)**: The highest message ID observed across all scanned blocks (e.g. 37,810). Daily incremental polling uses this as `min_id`, ensuring the historical gap (5,115–32,810) is not queried repeatedly on daily runs.
- **Contiguous High-Water Mark (`contiguous_hwm`)**: The highest message ID in a fully processed contiguous block starting from the beginning (e.g. 5,114). It never crosses an unscanned gap or failed intervals. Only when historical gaps are filled via `--fill-gaps` does the contiguous HWM advance to unify the ranges!
- **Limited Scan Protection**: A limited scan (`--limit N`) extracts URLs and updates `seen_ids`, but never advances marks or closes ranges.
- **Interruption Protection**: If interrupted (Ctrl+C), all marks remain safely at established checkpoints.

### 6. Gap Recovery (--fill-gaps)

```
Scanned:  [1 ──── 5114]                    [32811 ──── 37810]
Gap:                     5115 ─────── 32810
```

The `--fill-gaps` mode detects gaps between scanned ranges and
fetches only the missing messages.

### 7. Checkpoint Persistence

After processing, the checkpoint is saved atomically:

```
1. Write JSON to seen_messages.tmp
2. Replace seen_messages.json with the .tmp file

If step 2 fails (Windows file lock):
  → Retry up to 5 times with exponential backoff
  → If all retries fail → clean up temporary files, return False, preserve original checkpoint intact, and propagate CheckpointPersistenceError to halt scanning safely without state corruption
```

### 8. Two-File URL Storage Architecture

The application decouples long-term historical URL accumulation from per-execution discovery:

1. **`data/urls/udemy_links.txt` (Master Permanent Archive)**:
   - Append-only collection of all valid Udemy coupon URLs ever extracted.
   - Preserved across all executions; never truncated or overwritten.
   - Global deduplication: checks against in-memory `existing` URLs loaded at startup.
2. **`data/urls/latest_run_links.txt` (Latest Execution URLs)**:
   - Truncated to 0 bytes at startup by `clear_latest_run_urls()` in `main()`.
   - Populated ONLY with new unique URLs found during the current run.
   - If 0 new URLs are found, it remains 0 bytes (no stale links from prior runs).
3. **Dual Persistence with Hardware Sync**:
   - `save_url()` writes and flushes (`f.flush()`, `os.fsync()`) to `udemy_links.txt` first.
   - Then it writes and flushes (`f.flush()`, `os.fsync()`) to `latest_run_links.txt`.
   - In-memory `existing.add(url)` is updated only after both writes succeed.
   - Handled uniformly for both direct message extraction and async Playwright redirects.

### 9. Summary and Shutdown

```
cli.py → main()
  ├── Print extraction statistics (including latest_run_links.txt location)
  ├── Release the exclusive file lock
  └── Exit
```

### 10. Udemy Link Manager Desktop Architecture

The desktop application (`open_link_manager.py`) provides an interactive interface for managing, organizing, and launching course links:

```
open_link_manager.py
  └── app.py → run_app()
       ├── Initialize PySide6 QApplication & Dark Theme
       ├── Open TrackingDatabase (data/state/opened_links.sqlite3)
       ├── Load MainWindow
       │    ├── LinkLoader → reads udemy_links.txt or latest_run_links.txt (read-only)
       │    ├── LinkNormalizer → computes canonical URLs, preserves couponCode
       │    ├── LinkTableModel (virtualized QAbstractTableModel) → renders table
       │    ├── DashboardWidget → displays metrics & progress bar
       │    └── BatchManager → coordinates OpeningWorker (QThread)
       └── User triggers "Open Next Batch"
            └── OpeningWorker executes launches with inter-launch delay
                 ├── BrowserService → webbrowser.open_new_tab(url)
                 ├── TrackingDatabase → record_launch_success()
                 └── Emits Qt signals to update UI & progress live
```

1. **Source Loading**:
   - `LinkLoader` loads links from `udemy_links.txt`, `latest_run_links.txt`, a combined view, or custom files.
   - Strictly read-only: never alters, cleans, or writes to source files.
   - Identifies duplicates and invalid URLs during parsing.
2. **Persistent Opened-Link Tracking**:
   - Uses SQLite database at `data/state/opened_links.sqlite3` in WAL mode.
   - Persists launch status immediately upon successful browser submission.
   - Once marked `Opened`, a link is never reopened in subsequent batch runs.
   - Preserves exact coupon code parameters (`couponCode=...`) while stripping analytics tags (`utm_*`).
3. **Controlled Batch Execution**:
   - The user selects batch size (10, 20, 30, 50, 100, Custom, or Remaining).
   - The user selects inter-launch delay (0.5s, 1.0s, 2.0s, 3.0s, or Custom).
   - `OpeningWorker` runs in a background `QThread` without blocking GUI responsiveness.
   - Provides live cooperative **Pause**, **Resume**, and **Stop** controls.
   - Links open in the default web browser and tabs **remain open** (never closed automatically).
4. **RAM & Performance Protection**:
   - Designed for 16 GB RAM systems: uses `QTableView` with virtualized model rendering so thousands of links consume minimal memory.

## Data Flow Diagram

```
 Telegram API                    File System
 ───────────                    ───────────
 @udemyzap channel              data/urls/udemy_links.txt (Master Archive)
      │                              ▲
      ▼                              │ (append + fsync)
 iter_messages()                 save_url()
      │                              │ (append + fsync)
      ▼                              ▼
 process_message()    ──────►   data/urls/latest_run_links.txt (Latest Run)
      │                         ▲
      │                         │ is it new?
      │                         ├── Yes ──► write to BOTH files
      │                         └── No  ──► skip (duplicate)
      ▼
 seen_ids.add(msg_id)
      │
      ▼
 save_checkpoint()  ──────►  data/checkpoints/seen_messages.json
```
