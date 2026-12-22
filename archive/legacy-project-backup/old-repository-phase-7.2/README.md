# Udemy Coupon Extractor from Telegram

An automated, incremental Python scraper that monitors the [@udemyzap](https://t.me/udemyzap) Telegram channel, extracts direct and indirect **Udemy course coupon links**, deduplicates them, and maintains a reliable append-only database of free courses.

---

## Key Features

- **Reliable Incremental Scanning**: Scans only messages newer than the highest scanned ID (`latest_scanned_id`); never re-scans historical gaps daily. The contiguous high-water mark (`contiguous_hwm`) strictly represents contiguous history (e.g. 5,114) and never advances across an unprocessed gap.
- **Historical Gap Recovery**: Detects and fills unscanned historical ID ranges with `--fill-gaps` (e.g. 5,115–32,810). Only advances contiguous HWM when the entire gap is resolved.
- **Full Channel Rescan**: Can scan the entire channel history from oldest to newest with `--full`.
- **Inline Button Extraction**: Extracts URLs from Telegram inline keyboard buttons (`button.type.url` and `button.url`).
- **Entity & Text Extraction**: Scans visible URLs, hidden text hyperlinks (`MessageEntityTextUrl`), and regex fallback patterns.
- **Append-Only URL Storage**: Preserves every extracted URL; identical courses with different coupon codes are uniquely saved.
- **Two-File URL Storage Architecture**: Maintains two distinct URL files with clear responsibilities:
  - `data/urls/udemy_links.txt`: All-time master archive (append-only, deduplicated, never truncated).
  - `data/urls/latest_run_links.txt`: Run-specific file containing ONLY new unique URLs discovered during the current execution (truncated to 0 bytes at startup, empty if 0 new URLs discovered).
- **Udemy Link Manager Desktop UI**: Modern PySide6 desktop application (`open_link_manager.py`) for managing, searching, filtering, and opening course links in controlled batches (10, 20, 30, 50, 100, custom, or remaining) with configurable delays, persistent SQLite opened-link tracking (`data/state/opened_links.sqlite3`), pause/resume/stop controls, and memory-safe browser integration.
- **Atomic State Persistence**: Writes checkpoints to temporary files before atomic replacement, with `f.flush()` and `os.fsync()`, plus Windows-specific `PermissionError` retries.
- **Automated Backup Management**: Automatically snapshots and verifies data before every scan, maintaining companion checkpoint backups (`seen_messages_backup.json`) and timestamped recovery archives.
- **Concurrent Execution Lock**: Exclusive cross-platform file locking (`.extractor.lock`) prevents multiple instances from corrupting state.
- **Graceful Shutdown**: Intercepts `Ctrl+C` to save checkpoint progress before exiting cleanly.
- **Optional Playwright Resolver**: Follows indirect enrollment redirect links (e.g. intermediary websites) to their final Udemy destination and dual-writes resolved URLs.
- **Retryable Error Tracking**: Messages that encounter errors or unresolved buttons are kept in `failed_ids` and retried on the next run.
- **732 Offline Tests**: Comprehensive pytest test suite running entirely offline with zero Telegram network dependencies across scraper, runtime-path/config/logging, and Link Manager suites.

---

## Project Structure

```text
Udemy-Coupon-Scraper/
│
├── main.py                     # Single primary Telegram scraper entry point
├── open_link_manager.py        # Dedicated Udemy Link Manager desktop GUI entry point
├── pyproject.toml              # Build configuration and project metadata
├── requirements.txt            # Python dependencies
├── .env.example                # Template for Telegram API credentials
├── .gitignore                  # Excludes sessions, env, caches, and logs
├── LICENSE                     # MIT License
├── README.md                   # Project overview and quick-start guide
│
├── config/                     # Configuration package
│   ├── __init__.py             # Exports all settings
│   └── settings.py             # Paths, thresholds, retry limits, credentials
│
├── src/                        # Modular application source code
│   ├── udemy_common/           # Shared runtime paths, env/config, and rotating logging
│   │   ├── __init__.py
│   │   ├── paths.py            # APP_ROOT / USER_DATA_ROOT / PORTABLE_ROOT & opt-in migration
│   │   ├── env_config.py       # Explicit CWD-independent .env & lazy credential validation
│   │   └── logging_utils.py    # Lazy bounded rotating handler & secret/OTP/phone redaction
│   │
│   ├── udemy_scraper/          # Telegram extraction engine
│   │   ├── __init__.py         # Package metadata (v2.0.0)
│   │   ├── cli.py              # CLI argument parser and command orchestrator
│   │   ├── scanner.py          # Scan modes (incremental, full, gap-recovery)
│   │   ├── telegram_client.py  # Telegram connection with exponential backoff
│   │   ├── message_processor.py# Per-message URL analysis and status dispatch
│   │   ├── url_extractor.py    # Telegram buttons, text, and entity extraction
│   │   ├── url_resolver.py     # Playwright headless browser for redirect links
│   │   ├── url_utils.py        # URL sanitisation, validation, and domain checks
│   │   ├── checkpoint_manager.py# Checkpoint dataclass, atomic save, range merging
│   │   ├── gap_recovery.py     # Unscanned range detection algorithms
│   │   ├── storage.py          # Append-only URL persistence and deduplication
│   │   ├── backup_manager.py   # Automated backup creation, verification, restore
│   │   ├── file_lock.py        # Cross-platform exclusive process file locking
│   │   ├── logger.py           # Dual console and file logger
│   │   └── utils.py            # Common helpers and summary table formatters
│   │
│   └── udemy_link_manager/     # Desktop Link Manager package (PySide6)
│       ├── __init__.py
│       ├── app.py              # Application lifecycle & theme runner
│       ├── config.py           # Window dimensions, delays, database path
│       ├── models.py           # LinkItem, LinkStatus, DashboardStats
│       ├── database/           # SQLite tracking database & sessions
│       │   └── tracking_db.py  # Thread-safe persistent opened-link store
│       ├── services/           # Business logic & services
│       │   ├── link_loader.py  # Read-only loader (permanent, latest, custom)
│       │   ├── link_validator.py# Domain, scheme, and structure validation
│       │   ├── link_normalizer.py# Canonical normalization & coupon preservation
│       │   ├── browser_service.py# System default browser tab launching
│       │   ├── batch_manager.py# Batch coordination & status synchronization
│       │   └── export_service.py# Text and CSV export handlers
│       ├── ui/                 # Qt Widgets & Modern UI
│       │   ├── main_window.py  # Main desktop application window
│       │   ├── dashboard_widget.py# Statistics cards & progress bar
│       │   ├── link_table_model.py# Virtualized QAbstractTableModel
│       │   ├── filter_proxy_model.py# Fast search & status proxy filter
│       │   ├── dialogs.py      # Confirmation, export, & history dialogs
│       │   └── styles.py       # Modern dark and light theme QSS
│       └── workers/
│           └── opening_worker.py# Asynchronous QThread batch launcher
│
├── data/                       # Scraper data storage (excluded from git)
│   ├── README.md               # Explanation of data files
│   ├── urls/
│   │   ├── udemy_links.txt     # All collected Udemy coupon URLs (append-only master archive)
│   │   └── latest_run_links.txt# New URLs discovered ONLY in latest run (overwritten each run)
│   ├── checkpoints/
│   │   ├── seen_messages.json  # Checkpoint state (seen IDs, HWM, scanned ranges)
│   │   └── seen_messages_backup.json # Companion fallback backup
│   ├── state/
│   │   └── opened_links.sqlite3# Persistent opened-link tracking database
│   └── failed_messages/        # Reserved for error message exports
│
├── sessions/                   # Telegram authentication sessions (SENSITIVE)
│   ├── README.md               # Security guide
│   └── udemy_session.session   # Telethon session file (do NOT share or commit)
│
├── backups/                    # Timestamped recovery archives
│   └── README.md               # Backup inventory guide
│
├── logs/                       # Application execution logs
│   ├── README.md               # Log retention guide
│   └── extractor.log           # Timestamped execution log
│
├── tests/                      # Automated offline pytest test suite (732 tests)
│   ├── conftest.py             # Shared fixtures and test isolation
│   ├── README.md               # Test coverage documentation
│   ├── test_phase7_2_runtime_paths_config_logging.py # Runtime path, env, logging, DB guard tests
│   ├── test_link_manager/      # Link Manager GUI, DB, analytics, export, & hardening tests
│   │   ├── test_validation_and_normalization.py
│   │   ├── test_tracking_db.py
│   │   ├── test_link_loader.py
│   │   ├── test_batch_manager_and_worker.py
│   │   ├── test_export_service.py
│   │   ├── test_immutability_and_safety.py
│   │   └── test_ui_models.py
│   ├── test_url_extraction.py  # Button, text, entity, and indirect URL tests
│   ├── test_checkpoint.py      # Dataclass serialization, migration, atomic save
│   ├── test_storage.py         # URL loading, append-only, two-file storage
│   ├── test_gap_recovery.py    # Gap detection, range clustering, merge logic
│   ├── test_incremental.py     # HWM advancement and limited scan safety
│   ├── test_backup.py          # Backup creation, verification, and restoration
│   ├── test_error_handling.py  # Error tracking, retry recovery, unresolved buttons
│   ├── test_security.py        # Credential sanitisation and file locking
│   └── test_message_processor.py# Processing status classification
│
├── scripts/                    # Diagnostic, maintenance, and utility scripts
│   ├── README.md
│   ├── diagnostics/            # Read-only Telegram inspection tools
│   │   ├── README.md
│   │   └── inspect_telegram_buttons.py
│   ├── maintenance/            # Integrity and manual backup tools
│   │   ├── README.md
│   │   ├── create_backup.py
│   │   └── verify_data_integrity.py
│   └── utilities/              # Helper utilities
│       ├── README.md
│       └── open_links.py       # Opens collected URLs in default browser
│
├── docs/                       # In-depth architectural documentation
│   ├── PROJECT_STRUCTURE.md    # Folder-by-folder and file-by-file breakdown
│   ├── HOW_IT_WORKS.md         # Detailed workflow explanation and diagrams
│   ├── INSTALLATION.md         # Setup and dependencies on Windows 11
│   ├── CONFIGURATION.md        # Environment variables and configuration options
│   ├── TROUBLESHOOTING.md      # Common errors and resolutions
│   ├── BACKUP_AND_RECOVERY.md  # Data safety and disaster recovery procedures
│   └── DEVELOPMENT.md          # Architecture and contributing guide
│
└── archive/                    # Preserved historical code and previous versions
    ├── README.md               # Inventory of deprecated/archived scripts
    ├── old_versions/           # Earlier scraper iterations
    ├── old_scripts/            # Experimental scripts from early development
    └── deprecated/             # Deprecated standalone scripts
```

---

## Directory Roles & Importance

| Directory | Purpose | Critical? | Backup Required? | In Git? |
|-----------|---------|-----------|------------------|---------|
| `src/udemy_common/` | Shared runtime path, config, and logging utilities | Yes | Yes | Yes |
| `src/udemy_scraper/` | Telegram scraping source code | Yes | Yes | Yes |
| `src/udemy_link_manager/` | Desktop Link Manager application (PySide6) | Yes | Yes | Yes |
| `config/` | Application configuration & settings | Yes | Yes | Yes |
| `data/urls/` | Extracted Udemy coupon links (master archive & latest-run) | **Critical** | **Yes** | No |
| `data/checkpoints/` | Processed message tracking state | **Critical** | **Yes** | No |
| `data/state/` | Persistent opened-link SQLite database | Useful | Optional | No |
| `sessions/` | Telegram authentication credentials | **Sensitive** | Secure local only | No |
| `backups/` | Timestamped recovery copies | Yes | Yes | No |
| `logs/` | Execution logs | Useful | Optional | No |
| `tests/` | 732 offline automated tests | Yes | Yes | Yes |
| `scripts/` | Diagnostic & maintenance utilities | Useful | Yes | Yes |
| `docs/` | Technical documentation | Yes | Yes | Yes |
| `archive/` | Historical/deprecated code | Historical | Optional | Optional |

---

## Prerequisites

- **Python 3.10+** (tested and verified on Python 3.12 on Windows 11)
- **Telegram Account & API Credentials** (`api_id` and `api_hash`)

---

## Installation (Windows PowerShell)

### 1. Clone the repository

```powershell
git clone https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram.git
Set-Location Udemy-Coupon-Scraper-from-CourseFolder-Telegram
```

### 2. Install Python dependencies

```powershell
py -3.12 -m pip install -r requirements.txt
```

### 3. (Optional) Install Playwright Chromium

Only required if you want to automatically resolve indirect redirection links to Udemy:

```powershell
py -3.12 -m playwright install chromium
```

---

## Telegram Configuration

1. Log in to [https://my.telegram.org/auth](https://my.telegram.org/auth).
2. Navigate to **API development tools**.
3. Create an application to get your `api_id` (integer) and `api_hash` (string).
4. Create your local `.env` configuration file:

```powershell
Copy-Item .env.example .env
```

5. Edit `.env` with your credentials:

```env
TELEGRAM_API_ID=12345678
TELEGRAM_API_HASH=your_telegram_api_hash_here
TELEGRAM_CHANNEL=udemyzap
```

> [!CAUTION]
> Never commit your `.env` file or session files to GitHub. The `.gitignore` file automatically excludes them.

---

## Usage

All commands run through the single `main.py` entry point:

### 1. Daily Incremental Extraction (Default)

```powershell
py -3.12 main.py
```

Scans only messages newer than your high-water mark. Runs in seconds, consumes minimal Telegram quota, and updates `udemy_links.txt`.

### 2. Full Historical Scan

```powershell
py -3.12 main.py --full
```

Iterates over the entire channel history from oldest to newest. Already-processed messages are skipped in $O(1)$ memory time.

### 3. Historical Gap Recovery

```powershell
py -3.12 main.py --fill-gaps
```

Detects holes between scanned ranges (e.g. ranges 5115–32810) and fetches only the missing message blocks.

### 4. Offline Self-Test

```powershell
py -3.12 main.py --test
```

Runs 25 built-in smoke tests without connecting to Telegram or touching data files.

### 5. CLI Flags

| Option | Description |
|--------|-------------|
| *(none)* | Daily incremental scan (processes messages > high-water mark) |
| `--full` | Full historical scan (oldest to newest) |
| `--fill-gaps` | Detect and recover unprocessed historical ID blocks |
| `--test` | Run offline built-in self-tests |
| `--limit N` | Cap the message count (high-water mark is safely preserved) |
| `--channel NAME` | Override the target Telegram channel |

---

## Two-File URL Storage System

The scraper implements a decoupled two-file URL persistence architecture:

| File | Purpose | Lifetime | Format | Deduplication |
|---|---|---|---|---|
| `data/urls/udemy_links.txt` | **Permanent Master Archive** | Preserved indefinitely across all runs; append-only | Clean Udemy URLs (one per line) | Global deduplication vs all known URLs |
| `data/urls/latest_run_links.txt` | **Latest Execution URLs** | Truncated to 0 bytes at startup; contains ONLY new unique URLs from current run | Clean Udemy URLs (one per line) | Same-execution deduplication |

### Behavior:
1. **At Execution Startup**: Before reading Telegram messages or starting the scan, `main()` automatically clears `data/urls/latest_run_links.txt` to 0 bytes via `clear_latest_run_urls()`.
2. **When New Unique URLs Are Discovered**:
   - The URL is validated as a legitimate `udemy.com` link.
   - If not already in the master database, it is written and flushed with `os.fsync()` to `udemy_links.txt`.
   - It is simultaneously written and flushed with `os.fsync()` to `latest_run_links.txt`.
   - Both direct message extraction and asynchronous Playwright redirect resolution write to both files.
3. **If Zero New URLs Are Found**: `latest_run_links.txt` remains a clean, 0-byte file (never retaining stale links from previous runs).
4. **Inspect Latest URLs Immediately**:
   ```powershell
   notepad data\urls\latest_run_links.txt
   ```

---

## Udemy Link Manager (Desktop Application)

A modern desktop application built with PySide6 for managing, organizing, filtering, and batch-opening course coupon links. Runs independently from the Telegram scraper.

```powershell
# Launch the desktop UI
py -3.12 open_link_manager.py

# Offline initialization smoke test (headless)
py -3.12 open_link_manager.py --test
```

### Key Capabilities:
- **Flexible Source Selection**:
  - `Permanent Archive`: Loads all historical links from `data/urls/udemy_links.txt`.
  - `Latest Run`: Loads only links from the latest scraper run (`data/urls/latest_run_links.txt`).
  - `Combined`: Loads and deduplicates across both sources in memory without modifying either file.
  - `Custom File`: Loads any user-chosen `.txt` file.
- **Batch Opening Controls**:
  - Select batch size: **10**, **20**, **30**, **50**, **100**, **Custom**, or **Remaining links**.
  - Configurable inter-launch delay: **0.5s**, **1.0s** (default), **2.0s**, **3.0s**, or custom delay.
  - Interactive controls: **Open Next Batch**, **Open Selected Links**, **Pause / Resume** (`Space`), **Stop** (`Esc`).
- **Persistent Opened-Link Tracking (`data/state/opened_links.sqlite3`)**:
  - Automatically records every link launched in the browser.
  - **Never reopens previously opened links automatically**, even across application restarts, OS reboots, or file reloads.
  - Remembers canonical course URLs and preserves exact coupon codes.
- **Memory and RAM Protection**:
  - Uses virtualized Qt `QTableView` and `QAbstractTableModel` to smoothly display 6,000+ courses with negligible memory footprint.
  - Asynchronous background worker (`QThread`) keeps the interface responsive during launches.
  - Never launches thousands of tabs simultaneously; tabs remain open after launch.
- **Smart Features**:
  - **Continue Where I Left Off**: Automatically restores last-used source, batch size, and delay.
  - **Instant Search & Filtering**: Fast search by course name, coupon code, or URL, plus quick filter buttons (`All`, `Remaining`, `Opened`, `Failed`, `Skipped`).
  - **Export Tool**: Export filtered or remaining links to `.txt` (one per line) or `.csv` (with full metadata).
  - **Reset History**: Allows clearing opened tracking records with clear warnings without touching source files.
  - **Theme Toggle**: Switch between Dark theme and Light theme anytime.

---

## Runtime Data Directories & Portable Mode (Phase 7.2)

Runtime state is separated cleanly from read-only application binaries via `src/udemy_common/paths.py` (`resolve_runtime_paths()`), independent of `CWD`:

1. **`UDEMY_DATA_DIR` (env override):** Uses the specified writable root (`.env` overrideable via `UDEMY_ENV_FILE`; OS environment variables always take precedence over `.env`).
2. **`portable.flag` (portable mode):** Placing an empty `portable.flag` beside the application root stores `data/`, `sessions/`, `logs/`, `backups/`, and `.env` next to the executable.
3. **Installed / frozen execution:** Uses `%LOCALAPPDATA%\UdemyLinkManager` cleanly (never writing mutable state into `Program Files` or PyInstaller `_MEI*` directories).
4. **Source-development checkout:** Uses the editable repository root cleanly.

---

## Automated Testing

The project includes **732 offline tests** across `tests/`:

```powershell
# Run the complete test suite (732 tests)
py -3.12 -m pytest tests/ -v

# Run Phase 7.2 runtime path / config / logging / DB guard tests
py -3.12 -m pytest tests/test_phase7_2_runtime_paths_config_logging.py -v

# Run Link Manager test suite
py -3.12 -m pytest tests/test_link_manager/ -v

# Run specific test areas
py -3.12 -m pytest tests/test_storage.py -v
py -3.12 -m pytest tests/test_url_extraction.py -v
py -3.12 -m pytest tests/test_incremental.py -v
py -3.12 -m pytest tests/test_gap_recovery.py -v
py -3.12 -m pytest tests/test_backup.py -v
py -3.12 -m pytest tests/test_security.py -v
```

All tests run fully offline using mocked Telegram messages and temporary directories. No Telegram connection or credentials required.

---

## Maintenance & Utilities

Standalone tools located in `scripts/`:

```powershell
# Verify data file integrity, hashes, and duplicates
py -3.12 scripts/maintenance/verify_data_integrity.py

# Create a manual timestamped backup
py -3.12 scripts/maintenance/create_backup.py --label manual_check

# Inspect live Telegram message button formats (read-only diagnostic)
py -3.12 scripts/diagnostics/inspect_telegram_buttons.py

# Open collected links in your default browser
py -3.12 scripts/utilities/open_links.py --limit 10
```

---

## Windows Task Scheduler Setup (Daily Automation)

To run the scraper automatically every morning:

1. Open **Windows Task Scheduler** -> **Create Basic Task**.
2. Name: `Udemy Coupon Scraper Daily`.
3. Trigger: **Daily** at your preferred time (e.g. 08:00 AM).
4. Action: **Start a program**.
5. Program/script: `py`
6. Arguments: `-3.12 <REPO_ROOT>\main.py`
7. Start in: `<REPO_ROOT>`
8. Finish.

Ensure `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` are defined either in `.env` or as system environment variables.

---

## Documentation

Comprehensive guides are available in the `docs/` folder:

- [Project Structure Guide](docs/PROJECT_STRUCTURE.md): Folder-by-folder and file-by-file breakdown.
- [How It Works](docs/HOW_IT_WORKS.md): Complete architecture, scanning algorithms, and workflow diagrams.
- [Installation Guide](docs/INSTALLATION.md): Detailed Windows setup and dependency installation.
- [Configuration Guide](docs/CONFIGURATION.md): Environment settings and tuning parameters.
- [Troubleshooting](docs/TROUBLESHOOTING.md): Fixes for file locks, permission errors, and Telegram flood limits.
- [Backup and Recovery](docs/BACKUP_AND_RECOVERY.md): Safety mechanisms, disaster recovery, and data protection.
- [Development Guide](docs/DEVELOPMENT.md): Code conventions, testing guidelines, and module design.
- [Phase 7.1 Deployment Audit](LINK_MANAGER_PHASE7_1_DEPLOYMENT_REQUIREMENTS_AND_ARCHITECTURE_AUDIT_REPORT.md) & [Phase 7.2 Hardening Report](LINK_MANAGER_PHASE7_2_RUNTIME_PATH_EXTERNALIZATION_AND_CONFIG_LOGGING_REPORT.md).

---

## License

This project is licensed under the [MIT License](LICENSE).
