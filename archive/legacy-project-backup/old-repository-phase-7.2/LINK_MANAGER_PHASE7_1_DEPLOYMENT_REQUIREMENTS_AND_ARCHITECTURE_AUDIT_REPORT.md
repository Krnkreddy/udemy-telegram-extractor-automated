# PHASE 7.1 — DEPLOYMENT REQUIREMENTS & ARCHITECTURE AUDIT REPORT

**Project:** Udemy Coupon Scraper + Telegram + Link Manager  
**Repository:** `<REPO_ROOT>`  
**Milestone:** Phase 7.1 — Deployment Requirements & Architecture Audit  
**Environment:** Windows 11, Python `3.12.10` (`<PYTHON_3_12_EXE>`), PySide6-Essentials `6.12.0`, SQLite `3.49.1`  
**Repository VCS Status:** Not a Git repository (`GIT_DIR_EXISTS: False` — `.git` directory absent; branch/HEAD/worktree history cannot be verified via Git)  
**Mode:** STRICTLY READ-ONLY AUDIT — Zero source, test, configuration, database, dependency, or package modifications

---

## 1. Executive Summary

**READ-ONLY AUDIT VERDICT: NOT READY FOR DIRECT END-USER WINDOWS PACKAGING WITHOUT TARGETED PATH, PROCESS, CONFIG, AND PACKAGING REMEDIATIONS (3 BLOCKERS, 5 HIGH-SEVERITY GAPS IDENTIFIED).**

While the application suite (`udemy_scraper` + `udemy_link_manager`) is functionally verified and stable on this development checkout following Phase 6 closure (`717/717` automated tests), direct inspection of runtime entry points, configuration loading, path resolution, subprocess execution, dependency manifests, and packaging infrastructure reveals structural blockers for clean-machine Windows deployment:

1. **All Mutable State Is Anchored to Code `PROJECT_ROOT` (`BLOCKER-01`):** Database (`opened_links.sqlite3`), OS locks (`.oslock`, `.lock`, `.extractor.lock`), URL archives, Telethon `.session` auth files, checkpoints, logs, and backups write directly under `Path(__file__).resolve().parent...` (`config/settings.py`, `src/udemy_link_manager/config.py`). Installing into `Program Files` triggers Windows `PermissionError`, and PyInstaller `--onefile` stores user data inside ephemeral `_MEI*` temp folders wiped on exit.
2. **In-App Scraper Runner Assumes Source Checkout `python.exe + main.py` (`BLOCKER-02`):** `ScraperRunner` builds `[sys.executable, str(PROJECT_ROOT / "main.py")]` (`scraper_runner.py` L167–169), which fails or recursively launches the GUI inside any frozen `.exe`.
3. **First-Time Telegram Authentication Fails in GUI Runner (`BLOCKER-03`):** `telegram_client.py` L70–73 requires interactive stdin phone/OTP/2FA prompts, whereas `ScraperRunner` closes child stdin immediately (`scraper_runner.py` L380).
4. **Configuration, Dependency, and Release-Artifact Risks (`HIGH-01`..`HIGH-05`):** Leaving `.env.example`'s `TELEGRAM_API_ID` placeholder crashes at import time (`ValueError`); `load_dotenv()` relies on current working directory (`CWD`); `logger.py` opens `extractor.log` at import time without rotation; dependencies have zero version pins and omit `[project.scripts]` / `config/` wheel packaging; and `dist/udemy_coupon_scraper_hardened.zip` is stale from Phase 4 (`2026-11-23`, missing Phase 5 & Phase 6).

Recommended deployment target: **Split read-only application code (`--onedir` bundle inside a Windows installer or user-space installer) from per-user writable data (`%LOCALAPPDATA%\UdemyLinkManager\`), paired with a unified multi-mode CLI/GUI executable dispatch and defensive config initialization.**

---

## 2. Application Architecture Inventory

```text
+-------------------------------------------------------------------+
|  User Entry Points                                                |
|  - Desktop GUI: open_link_manager.py -> udemy_link_manager.app    |
|  - Scraper CLI: main.py              -> udemy_scraper.cli         |
+------------------------+-------------------------+----------------+
                         |                         |
       (QProcess child)  |                         | (Shared files under PROJECT_ROOT)
                         v                         v
+-------------------------------------------------------------------+
|  Shared Data & Runtime Files (Currently All Under PROJECT_ROOT)   |
|  - URLs:        data/urls/udemy_links.txt, latest_run_links.txt   |
|  - Checkpoints: data/checkpoints/seen_messages*.json              |
|  - Tracking DB: data/state/opened_links.sqlite3 (+ -wal, -shm)    |
|  - Locks:       data/state/opened_links.{lock,oslock}, .extractor.lock
|  - Auth/Env:    .env (API_ID/API_HASH/CHANNEL), sessions/*.session|
|  - Logs/Backup: logs/extractor.log, backups/, data/state/backups/ |
+-------------------------------------------------------------------+
```

### 2.1 Scraper Entry Points, Flow & Locking
- **Entry Point (`main.py` L39–50):** Prepends `PROJECT_ROOT / "src"` and `PROJECT_ROOT` to `sys.path`, then runs `asyncio.run(udemy_scraper.cli.main())`.
- **Execution Pipeline (`src/udemy_scraper/cli.py` L150–235):**
  1. Installs `SIGINT` and `SIGTERM` signal handlers (`_install_signal_handlers()`, L82–86; no `SIGBREAK` / Windows GUI message pump).
  2. Parses CLI flags (`--full`, `--fill-gaps`, `--test`, `--limit N`, `--channel NAME`). `--test` runs offline self-tests (`L169–171`) *after* `udemy_scraper.config` and `udemy_scraper.logger` have already imported at module top level.
  3. Validates non-zero `API_ID` & `API_HASH` (`L174–179`).
  4. Acquires exclusive OS lock (`file_lock.acquire_lock()` using `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)` on `.extractor.lock` at `L42–82`; releases & unlinks in `finally:` at `L232–234`).
  5. Truncates `latest_run_links.txt` (`clear_latest_run_urls()`, `storage.py` L34–53).
  6. Creates and SHA-256-verifies pre-run backup under `backups/<timestamp>_pre_run/` (`backup_manager.py` L90–185), aborting immediately on backup failure (`cli.py` L201–210).
  7. Loads `seen_messages.json` checkpoint (with `seen_messages_backup.json` fallback) and existing `udemy_links.txt` URLs, runs `run_full_scan` / `run_fill_gaps` / `run_incremental` (`scanner.py`), writes checkpoint atomically (`.tmp` -> `fsync` -> `os.replace` with Windows `PermissionError` retries), and optionally invokes Playwright indirect URL resolution (`url_resolver.py` L112–218).

### 2.2 Telegram Integration & Authentication Requirements
- **Client Stack (`src/udemy_scraper/telegram_client.py` L29–101):** Uses `telethon.TelegramClient(SESSION_NAME, API_ID, API_HASH)` where `SESSION_NAME` resolves to `PROJECT_ROOT / "sessions" / "udemy_session"` (producing `udemy_session.session` SQLite store).
- **Network Retry Policy:** Up to `CONNECT_RETRIES = 5` with exponential backoff `CONNECT_RETRY_BASE * 2**(attempt-1)` (`2s, 4s, 8s, 16s`).
- **Interactive First-Run Auth:** When `.session` is missing or unauthorized (`not await client.is_user_authorized()`), Telethon calls `await client.start()` (`L70–73`), prompting interactively on stdin/tty for phone number, SMS/Telegram login code, and optional 2FA password. Subsequent runs reuse `udemy_session.session` headlessly until invalidated/revoked.

### 2.3 Link Manager Entry Point, Startup & Shutdown Lifecycle
- **Entry Point (`open_link_manager.py` L25–128):** Prepends `src/` and `PROJECT_ROOT` to `sys.path`. Supports `--test` (creates isolated `tempfile.mkdtemp()` DB, initializes offscreen `QApplication` + `MainWindow`, pumps events, closes, verifies directory cleanup) or normal GUI `sys.exit(run_app(sys.argv))`.
- **Startup Lifecycle (`src/udemy_link_manager/app.py` L26–128):**
  1. Ensures single `QApplication` with `APP_NAME = "Udemy Link Manager"`, `APP_VERSION = "1.0.0"` (`config.py` L37–39), and applies `DARK_THEME_QSS`.
  2. Hooks `AbandonedWorkerReaper.ensure_hooked()` to `QApplication.aboutToQuit`.
  3. Acquires `InstanceLock` (`opened_links.oslock` kernel byte lock via `msvcrt.locking` + JSON `opened_links.lock` PID metadata at `tracking_db.py` L145–298). Duplicate launch checks `is_locked()`, shows modal `QMessageBox.warning` (or stderr if headless), and exits with code `0` before opening SQLite or constructing `MainWindow`.
  4. Initializes `TrackingDatabase()`, executes `db.recover_abandoned_sessions()` (marking dead-PID `in_progress` sessions `'interrupted'`, `tracking_db.py` L2091–2145), creates/shows `MainWindow`, and runs `app.exec()`.
- **Shutdown Preservation Contract:** `MainWindow.closeEvent()` (`main_window.py` L564–612) blocks closing while `scraper_runner.is_running()` is `True`, stops `ScraperFileWatcher`, disconnects signals, calls `scraper_runner.cleanup()`, persists settings, closes child dialogs, stops/waits `2000 ms` on `OpeningWorker` (transferring unfinished threads to `AbandonedWorkerReaper.mark_abandoned`). After `app.exec()`, `run_app()` runs `drain_workers(2500)` followed by an unbounded `wait_for_all_workers()` loop (`app.py` L113–127) keeping `.oslock` held until all workers reach `isFinished() == True` (never calling `QThread.terminate()` or `os._exit()`), then releases `InstanceLock`.

### 2.4 Configuration Loading, Browser Preferences & Database Initialization
- **Scraper Config (`config/settings.py` re-exported via `src/udemy_scraper/config.py`):** Calls bare `load_dotenv()` (`L29`), derives `PROJECT_ROOT = Path(__file__).resolve().parent.parent`, reads `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_CHANNEL` (`"udemyzap"`).
- **Link Manager Config (`src/udemy_link_manager/config.py`):** Independently derives `PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent` and defines `DATA_DIR`, `URLS_DIR`, `STATE_DIR`, `BACKUPS_DIR`, `TRACKING_DB_FILE`, `INSTANCE_LOCK_FILE`.
- **Browser Discovery & Selection (`browser_service.py` L51–389, `preferences_service.py` L40–192):** Strictly read-only detection of Chrome (`chrome.exe`), Edge (`msedge.exe`), Firefox (`firefox.exe`), and Brave (`brave.exe`) via `winreg.KEY_READ` (`HKCU`/`HKLM` `App Paths` and `StartMenuInternet`), `%LOCALAPPDATA%`/`%PROGRAMFILES%`/`%PROGRAMFILES(X86)%` fallback paths, and `shutil.which`. Persists `{"version": 1, "browser_id": ..., "display_name": ...}` in `app_settings["browser_preferences"]`; launches via `webbrowser.open_new_tab` (for `system_default`) or `subprocess.Popen([exe_path, url], shell=False, ...)` without silent fallback.
- **SQLite DB Initialization & Migrations (`tracking_db.py` L314–485, L536–931):**
  - `_get_connection()` sets `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `PRAGMA foreign_keys=ON;`, `timeout=30.0`, guarded by `threading.RLock()` and ephemeral `with self.transaction() as conn:`.
  - `_init_db()` creates fresh Schema V2 (`CURRENT_SCHEMA_VERSION = 2`: `schema_meta`, `opened_links`, `url_opening_events`, `opening_sessions`, `collections`, `collection_items`, `app_settings`) or automatically backs up to `BACKUPS_DIR` (`data/state/backups/`) and migrates V1 -> V2 (`migrate_to_v2()`). Note: `AnalyticsService` (`analytics_service.py` L804–827) opens separate strictly read-only connections (`?mode=ro` + `PRAGMA query_only = ON;`).

### 2.5 Logging, Error Handling & CWD Assumptions
- **Logging:** `udemy_scraper/logger.py` L26–51 configures root `logging.basicConfig` with `StreamHandler` + `FileHandler(LOG_FILE, encoding="utf-8")` immediately at import time (`L50: log = setup_logging()`). `udemy_link_manager` uses module `logging.getLogger(__name__)` without a dedicated disk file handler.
- **CWD Assumptions Identified:**
  1. `config/settings.py` L29 bare `load_dotenv()` relies on CWD (or CWD ancestor traversal) to locate `.env`! Launching `py D:\...\main.py` from `C:\Users\...` or Task Scheduler with default CWD `C:\Windows\System32` fails to read the project `.env`.
  2. `analytics_dialog.py` L1279 initializes export save dialogs at `Path.cwd() / default_filename`; `dialogs.py` L220 passes bare relative `"udemy_links_export.{ext}"`.
  3. Core data paths use `__file__`-relative `PROJECT_ROOT` rather than CWD — deterministic inside an editable checkout, but unsuitable once installed into read-only OS directories.

### 2.6 Coupling Between Scraper, Telegram & Link Manager
- **Loose File Coupling (Normal Operation):** Scraper appends to `data/urls/udemy_links.txt` and `latest_run_links.txt`; Link Manager reads them read-only (`LinkLoader`), watches them (`ScraperFileWatcher`), and tracks opened state independently in `data/state/opened_links.sqlite3`.
- **Direct Process Coupling (CAND-06):** `ScraperRunner` directly invokes `sys.executable` + `PROJECT_ROOT / "main.py"` (`cwd = PROJECT_ROOT`) and non-destructively probes `PROJECT_ROOT / ".extractor.lock"` via `msvcrt.LK_NBLCK`.
- **Import Decoupling:** `udemy_link_manager` does NOT import `telethon`, `playwright`, `config.settings`, or `udemy_scraper` directly, so Link Manager startup has zero Telegram/network coupling.

---

## 3. Dependency and Runtime Audit

### 3.1 Manifest vs. Installed Runtime Comparison

| Component / Package | `requirements.txt` | `pyproject.toml` | Installed Version (Host) | Actual Usage in `src/` | Audit Finding |
|---|---|---|---|---|---|
| **Python Runtime** | Not specified | `requires-python = ">=3.10"` (`pyproject.toml` L11) | `3.12.10` (64-bit MSC v.1943) | PEP 585/604 annotations (`from __future__ import annotations`, `X \| Y`), `sqlite3` `3.49.1`, `zoneinfo` | Recommend `>=3.11,<3.14` (or `==3.12.*` verified baseline) |
| **`telethon`** | `telethon` (unpinned) | `dependencies = ["telethon", ...]` | `1.45.0` (deps: `pyaes`, `rsa`) | 3 files (`scanner.py`, `telegram_client.py`, `url_extractor.py`) | **Unpinned**; `cryptg` optional accelerator missing |
| **`python-dotenv`** | `python-dotenv` (unpinned) | `dependencies = [..., "python-dotenv"]` | `1.2.4` | `config/settings.py` L28–29 (wrapped in `try/except ImportError`) | **Unpinned**; imported from `config/`, not under `src/` |
| **`PySide6-Essentials`** | `PySide6-Essentials` (unpinned) | `[project.optional-dependencies] gui = ["PySide6-Essentials"]` | `6.12.0` (`shiboken6==6.12.0`) | 18 files in `udemy_link_manager/` (`QtCore`, `QtGui`, `QtWidgets`) | **Unpinned**; listed as optional despite Link Manager requiring it; full `PySide6` & `PySide6-Addons` not installed |
| **`playwright`** | `playwright` (unpinned) | `[project.optional-dependencies] resolver = ["playwright"]` | `1.64.0` (`pyee`, `greenlet`) + `%LOCALAPPDATA%\ms-playwright` | 1 file (`url_resolver.py` lazy import) | **Unpinned**; requires external ~400 MB+ browser binaries (`playwright install chromium`) |
| **`pytest`** | `pytest` (unpinned) | `[project.optional-dependencies] dev = ["pytest"]` | `9.2.0` (`iniconfig`, `packaging`, `pluggy`, `pygments`, `colorama`) | Dev/test suite only | **Pollutes runtime `requirements.txt`** alongside production deps |
| **`PyInstaller`** | Absent | Absent | **NOT INSTALLED** | Packaging tool (Phase 7 candidate) | Must be build-time dependency only if frozen EXE chosen |

### 3.2 Qt Runtime & Windows System Dependencies
- **Verified Qt Submodules Needed:** Exclusively `PySide6.QtCore`, `PySide6.QtGui` (includes `QPdfWriter`, `QPainter`, `QFontMetrics`, `QImage`), and `PySide6.QtWidgets`. Zero `QtWebEngine`, `QtQml`, `QtQuick`, `QtSql`, `QtNetwork`, or `QtMultimedia` usage in Python code.
- **Qt Runtime Plugins & DLLs Observed (`PySide6-Essentials 6.12.0`):**
  - Essential platform plugin: `plugins/platforms/qwindows.dll` (plus `qoffscreen.dll` for headless `--test`/CI, `qminimal.dll`, `qdirect2d.dll`), `plugins/styles/qmodernwindowsstyle.dll`, and core Qt6 DLLs (`Qt6Core.dll`, `Qt6Gui.dll`, `Qt6Widgets.dll`, plus `opengl32sw.dll` software fallback). Notice PDF generation (`QPdfWriter` in `Qt6Gui`) works out-of-the-box without external Poppler/ReportLab libraries or `QtPdf` widgets, though QML/Quick DLLs shipped in `PySide6-Essentials` can be excluded during frozen builds to cut bundle size.
- **Windows Runtime & OS Requirements:**
  - Windows 10/11 x64 (`win32`, `msvcrt.locking`, `winreg`, `ctypes.windll.kernel32` `OpenProcess`/`GetExitCodeProcess`).
  - Microsoft Visual C++ Redistributable (`vcruntime140.dll`, `vcruntime140_1.dll`, `msvcp140*.dll`, `concrt140.dll` — bundled inside `PySide6-Essentials` dir on this host, required on clean target Windows machines if using non-PySide6 Python/VC runtime).
  - External user browsers (`chrome.exe`, `msedge.exe`, `firefox.exe`, `brave.exe`, or OS default HTTPS handler) and Microsoft Edge / system URL association for `System Default Browser`.

---

## 4. Configuration and Secrets Assessment

### 4.1 Configuration Inputs & Variables

| Key / Input | Source | Required? | Default / Behavior | Security Sensitivity |
|---|---|---|---|---|
| `TELEGRAM_API_ID` | Env var / `.env` (`config/settings.py` L44) | **Yes** (for scraper Telegram runs) | `"0"` -> `int(...)` crash if non-integer placeholder | Secret / API credential |
| `TELEGRAM_API_HASH` | Env var / `.env` (`config/settings.py` L45) | **Yes** (for scraper Telegram runs) | `""` -> exits in `cli.py` L174 | Secret / API credential |
| `TELEGRAM_CHANNEL` | Env var / `.env` or `--channel` (`config/settings.py` L50) | Optional | `"udemyzap"` | Public handle |
| `QT_QPA_PLATFORM` | OS env var (`open_link_manager.py` L63, tests) | Optional / Test only | Native Windows (`"offscreen"` for headless `--test`/pytest) | Non-secret |
| `.session` files | `sessions/udemy_session.session` (`SESSION_NAME`) | **Yes** (for headless/non-interactive scraping) | Prompts phone/OTP/2FA via stdin if missing | **HIGHLY SENSITIVE** (grants full Telegram account access) |
| `app_settings` SQLite KV | `data/state/opened_links.sqlite3` | Auto-created | Stores `last_source_type`, `last_custom_path`, `last_batch_size`, `last_delay_seconds`, `browser_preferences` (`{"version":1,"browser_id":...}`) | Non-sensitive (zero browser cookies/passwords/profiles stored) |

### 4.2 Credential Safety, Exposure Scan & Configuration Defects
- **Host `.env` Inspection (Values Never Printed):** `.env` exists in workspace root containing keys `L1: TELEGRAM_API_ID (len=8)` and `L2: TELEGRAM_API_HASH (len=32)`; `.env` is excluded in `.gitignore` (`L2`) and absent from `dist/udemy_coupon_scraper_hardened.zip`.
- **Legacy Root Duplicate Files Alert:** Alongside active `sessions/udemy_session.session` and `data/checkpoints/seen_messages.json`, root directory retains legacy copies (`session_name.session`, `udemy_session.session`, `seen_messages.json`, `seen_messages_backup.json`, `udemy_links.txt`, `udemy_seen_ids.json`, `extractor.log`) from prior project layout — elevating accidental disclosure risk during naive folder copying/zipping.
- **Placeholder Crash Defect (`config/settings.py` L44 vs `.env.example` L3):** `.env.example` provides non-numeric `TELEGRAM_API_ID=your_telegram_api_id_here`. Calling `int(os.getenv("TELEGRAM_API_ID", "0"))` at import time raises an unhandled `ValueError` traceback if a user copies `.env.example` directly or tests `--test`/`--help` before replacing the placeholder.
- **Secret Scanner Verification (`scripts/maintenance/scan_secrets.py`):** Executed read-only:
  - `scan_repository()`: `340` files inspected -> **`0` exposed secret findings**.
  - `scan_zip_archive()` (`dist/udemy_coupon_scraper_hardened.zip`): `121` entries scanned -> **`0` prohibited files/secrets** (only template `.env.example`).
  - Log scan (`logs/extractor.log` `1,642,308` B / `11,122` lines; `extractor.log` `1,527,499` B / `10,258` lines): **`0` secret findings**. Runtime `ScraperRunner.redact_secrets()` (`scraper_runner.py` L76–101) also masks bot tokens, secret KV pairs, and matching `os.environ` secret values in UI output.
- **Telegram Bot Token Clarification:** This application uses a **Telethon user client session (`API_ID` + `API_HASH` + user phone/OTP `.session`)** rather than a Telegram Bot Token, though `scan_secrets.py` and `redact_secrets()` defensively scrub bot-token patterns if encountered.

---

## 5. Packaging Feasibility Comparison

| Criterion | A. PyInstaller One-Folder (`--onedir`) | B. PyInstaller One-File (`--onefile`) | C. Conventional Windows Installer (e.g., Inno Setup / WiX wrapping `--onedir` or Python venv) | D. Portable Distribution (Expanded ZIP / Folder App) |
|---|---|---|---|---|
| **Startup Latency** | Fast (~1–2s native DLL load from folder) | Slow (unpacks ~100+ MB Qt/Python DLLs to `%TEMP%\_MEI*` every launch) | Fast (`Program Files` / `%LOCALAPPDATA%\Programs` installed files) | Fast (pre-extracted folder; fast if Python/bundle included) |
| **Antivirus / SmartScreen Friction** | Medium (needs code signing; stable file paths reduce repeat scans) | **High** (self-extracting temp `%TEMP%\_MEI*` commonly flagged by Windows Defender) | Low-Medium once installer & `.exe` are Authenticode-signed | High if unsigned `.exe`, or requires pre-installed Python if source ZIP |
| **Qt Plugins & DLL Handling** | Clean: PySide6 hook bundles `platforms\qwindows.dll`, `styles\`, Qt6 DLLs cleanly; `QPdfWriter` works out of box; strip QML/Quick bloat | Same plugins bundled, but unpacking overhead hurts + PySide6 `--onefile` breaks `__file__` expectations unless `sys._MEIPASS` handled | Full control over bundled Qt plugins, VC++ 2015–2022 Redistributable check, desktop/Start Menu shortcuts | Source ZIP requires user to run `pip install -r requirements.txt`; `--onedir` portable ZIP self-contained (~150+ MB) |
| **`PROJECT_ROOT` & Writable Data Dirs** | **Requires source refactor:** install folder may be read-only; writable `data/`/`sessions/`/`logs/`/`backups/` must move to `%LOCALAPPDATA%` (or explicit portable subfolder) | **FAILS dangerously** unless refactored: `__file__` sits inside ephemeral `_MEI*` deleted on process exit (`BLOCKER-01`) | **Ideal pattern:** Read-only code in `Program Files` (or per-user `LocalAppData\Programs`); writable state isolated safely in `%LOCALAPPDATA%\UdemyLinkManager\` | Self-contained portable folder keeps state adjacent, **only safe if NOT placed inside `Program Files`** and path resolver uses exe dir (`Path(sys.executable).parent`), not `_MEIPASS` |
| **Browser Discovery & Opening** | Clean (`winreg` & `LocalAppData` probes work identically); `System Default Browser` works cleanly | Clean | Clean | Clean |
| **Playwright Chromium Handling** | Do **not** bundle ~400 MB Chromium inside PyInstaller; let user optionally install to `%LOCALAPPDATA%\ms-playwright` or call CLI bootstrap | Unfeasible to embed inside single EXE (~500+ MB) | Installer can offer optional checkbox / post-install command `playwright install chromium` cleanly | Works if optional Playwright enabled or skipped gracefully (`cp.failed_ids`) |
| **`ScraperRunner` Subprocess Spawn** | Needs exe-mode CLI flag (`UdemyLinkManager.exe --run-scraper`) OR sibling `UdemyScraper.exe` (`BLOCKER-02`) | Needs `--run-scraper` self-dispatch + careful `_MEI*` isolation | Cleanly ships dual `.exe` or unified `--run-scraper` launcher with Start Menu shortcuts | Clean if dual `.exe` or bundled embeddable Python |
| **SQLite WAL, Locks & Upgrades** | Safe once DB & `.oslock`/`.lock` live in persistent AppData dir; upgrades must preserve `%LOCALAPPDATA%` DB + trigger V2/V3 migrations cleanly | Safe **only** with external AppData dir; catastrophic data loss if DB resolves into `_MEI*` | **Best upgrade & rollback hygiene:** upgrades replace binaries while leaving AppData DB/sessions untouched; uninstaller preserves user data by default | Overwriting portable folder risks clobbering `data/`, `.env`, `sessions/` unless data sits outside app binary dir |
| **Recommendation Verdict** | **Recommended Build Engine** | **NOT Recommended** (temp extraction, AV/startup penalty, `_MEI*` hazard) | **PRIMARY RECOMMENDED PRODUCTION DELIVERY** (`--onedir` wrapped in Inno Setup / WiX per-user or per-machine installer) | **Recommended Secondary Option** (standalone portable archive using explicit portable data layout, distinct from developer source ZIP) |

---

## 6. Installation and Upgrade Requirements

### 6.1 Clean-Machine Prerequisites & Runtime Components
- **OS:** Windows 10/11 (64-bit).
- **VC++ Runtime:** Microsoft Visual C++ 2015–2022 Redistributable (x64) — present inside `PySide6-Essentials` on dev host, must be verified/chained by installer on bare VMs.
- **If Frozen Distribution (Recommended Phase 7 target):** Self-contained Python `3.12` + `PySide6-Essentials` + `telethon` + `python-dotenv` + Qt plugins inside installer (no system Python install required for basic use). Optional Playwright indirect link resolver still requires installing/downloading headless Chromium (`%LOCALAPPDATA%\ms-playwright`).
- **If Source-Based / Developer Setup (Current State):** Python `3.12` (verified `3.12.10`, `>=3.10`), `pip`, `requirements.txt` deps + optional `py -3.12 -m playwright install chromium`, and system web browser.

### 6.2 Initial Configuration & First-Run Initialization Sequence
1. **Install Application Binaries** to read-only binary dir (`%LOCALAPPDATA%\Programs\UdemyLinkManager\` or `C:\Program Files\UdemyLinkManager\`).
2. **Initialize Per-User Writable Data Root** (must be separated from install dir before packaging — currently writes to `PROJECT_ROOT`):
   - `data\urls\` (`udemy_links.txt`, `latest_run_links.txt`)
   - `data\checkpoints\` (`seen_messages.json`, `seen_messages_backup.json`)
   - `data\state\` (`opened_links.sqlite3`, `-wal`, `-shm`, `.lock`, `.oslock`) and `data\state\backups\`
   - `sessions\` (`udemy_session.session`)
   - `logs\` (`extractor.log`)
   - `backups\` (timestamped pre-run backup snapshots)
   - User config (`%APPDATA%\UdemyLinkManager\.env` or `%LOCALAPPDATA%\UdemyLinkManager\.env`)
3. **Configure Telegram Credentials:** User provides valid numeric `TELEGRAM_API_ID`, 32-char hex `TELEGRAM_API_HASH`, and optional `TELEGRAM_CHANNEL` (`udemyzap`).
4. **First-Run Authentication:** Before desktop `Run Scraper...` works unattended (`closeWriteChannel()`), user must authenticate once interactively (`main.py` or dedicated first-time login terminal/wizard) to generate `sessions\udemy_session.session`.
5. **First-Run Database Initialization:** `TrackingDatabase()` automatically creates Schema V2 (`schema_meta` `version = 2`) with WAL mode (`tracking_db.py` L370–483).

### 6.3 Backup, Upgrade Compatibility, Rollback & Uninstall Requirements
- **Active Backup Mechanisms:**
  - Scraper runs pre-scan snapshot (`backups/<ts>_pre_run/` with SHA-256 `manifest.json`) + rolling `seen_messages_backup.json`.
  - Link Manager pre-V2 migration creates online WAL backup (`tracking_db.backup_database()`).
  - **Gap:** No automated retention pruning exists (`backups/` and `data/state/backups/` grow unboundedly over months); production upgrades must trigger a pre-upgrade snapshot of `opened_links.sqlite3` + `seen_messages.json`.
- **Upgrade & Rollback Risks:**
  - `InstanceLock` (`opened_links.oslock`) and `.extractor.lock` **must not be held** during an in-place upgrade (installer must check/prevent running Link Manager or Scraper processes before replacing binaries).
  - `TrackingDatabase._init_db()` (`L346–368`) handles V1 -> V2 forward migration safely, **but lacks a `version > CURRENT_SCHEMA_VERSION` guard** (`LOW-02`), meaning downgrading binaries against a future V3 database would not cleanly abort with an explicit downgrade error.
  - Up-to-date SQLite WAL checkpoint (`PRAGMA wal_checkpoint(TRUNCATE)`) should be flushed cleanly on app shutdown before backup/uninstall/downgrade so `-wal` state isn't stranded across binary upgrades.
- **Uninstall & Data Preservation:** Uninstalling binaries **must remove only install-dir binaries/shortcuts and never silently delete user `%LOCALAPPDATA%` `data/`, `sessions/`, `.env`, or `backups/`** unless the user explicitly checks an opt-in `"Remove all user data & Telegram session"` prompt.

---

## 7. Production-Readiness Gap Matrix

| ID | Severity | Finding Title | 1. Evidence & Source Location | 2. Why It Matters | 3. Required Remediation | 4. Requires Source Changes? | 5. Risks Existing Production Data? |
|---|---|---|---|---|---|---|---|
| **GAP-01** | **BLOCKER** | Mutable data, DB, locks, logs, sessions & backups hardcoded to code `PROJECT_ROOT` | `config/settings.py` L37, L51, L56–60; `src/udemy_link_manager/config.py` L14–27; `backup_manager.py` L110 | Fails (`PermissionError`) under `Program Files` and causes data loss under PyInstaller `--onefile` `_MEI*` temp folders | Introduce explicit app-root vs writable user-data-root resolver (`%LOCALAPPDATA%\UdemyLinkManager` + env/portable override) & safe data-dir migration | **Yes** | **High risk if improperly migrated** (must preserve & verify hashes/counts of existing `data/` & `sessions/`) |
| **GAP-02** | **BLOCKER** | `ScraperRunner` hardcodes `sys.executable` + `main.py` script execution | `src/udemy_link_manager/services/scraper_runner.py` L30, L167–190, L349 | In frozen `.exe` builds, `sys.executable` is the GUI binary itself, failing `main.py` lookup or re-launching GUI blocked by `InstanceLock` | Package companion `udemy_scraper.exe` OR dispatch `UdemyLinkManager.exe --run-scraper` before Qt/InstanceLock initialization | **Yes** | **No** (process invocation fix) |
| **GAP-03** | **BLOCKER** | First-run Telethon interactive auth incompatible with GUI `closeWriteChannel()` | `src/udemy_scraper/telegram_client.py` L70–73 (`await client.start()`); `scraper_runner.py` L380 (`closeWriteChannel()`) | Clean install without `.session` fails immediately inside GUI `Run Scraper...` because Telethon cannot prompt for phone/OTP/2FA | Detect missing/unauthorized session upfront cleanly and launch interactive CLI auth helper or dedicated login flow | **Yes** | **No** (prevents broken onboarding) |
| **GAP-04** | **HIGH** | Import-time `ValueError` crash when `.env` contains `.env.example` placeholder | `.env.example` L3 (`your_telegram_api_id_here`); `config/settings.py` L44 (`int(os.getenv("TELEGRAM_API_ID", "0"))`) | Uncaught `ValueError` traceback on any import (`main.py --test`, `--help`, settings check) before friendly `cli.py` validation executes | Validate `TELEGRAM_API_ID` safely (default `0` on non-integer or defer parse/raise clean `ConfigError` at runtime) and align docs/templates | **Yes** | **No** |
| **GAP-05** | **HIGH** | CWD-dependent `load_dotenv()` and import-time unrotated `FileHandler` | `config/settings.py` L29; `src/udemy_scraper/logger.py` L35–51 (`setup_logging()` at module import; no rotation; `1.64 MB` `logs/extractor.log`) | Desktop shortcuts/Task Scheduler starting in `System32` miss `.env`; import-time log file creation crashes under read-only dirs and grows forever | Pass explicit `.env` path to `load_dotenv(dotenv_path=...)`; initialize rotating `RotatingFileHandler` lazily inside CLI startup | **Yes** | **No** |
| **GAP-06** | **HIGH** | Unpinned dependencies (`requirements.txt`, `pyproject.toml`) & incomplete package config | `requirements.txt` L1–5 (includes `pytest`, 0 pins); `pyproject.toml` L12–23 (`PySide6-Essentials` optional, no `packages.find`, no `[project.scripts]`, `config/` outside `src/`) | Non-reproducible installs; `pip install .` drops `config.settings` & GUI deps and creates no Windows entry points | Pin dependency versions / generate lockfile; separate dev deps; move `config/settings.py` cleanly under `src/` (with shim) and define entry points | **Yes** (manifests + `config/` packaging) | **No** |
| **GAP-07** | **HIGH** | Stale Phase 4 `dist/udemy_coupon_scraper_hardened.zip` & permissive zip builder | `dist/udemy_coupon_scraper_hardened.zip` (`2026-11-23`, 40 vs 52 `src/` files); `build_distributable_zip.py` L24–89 | Existing ZIP omits all of Phase 5 Analytics & Phase 6 safety/UI; rebuild script includes `tests/`, audit `.md`/`.json`, root `=`, `scratch/` | Update/replace ZIP builder exclusions (`tests/`, `scratch/`, `verify_phase*`, reports) or supersede with `--onedir` + installer pipeline | **Yes** (build script only) | **No** (keep existing `.zip` untouched until Phase 7 build) |
| **GAP-08** | **HIGH** | Unsigned Windows executables / Defender heuristics & AV file locks | `tracking_db.py` (`OpenProcess`, `msvcrt.locking`), `browser_service.py` (`winreg`, `Popen`), Windows 11 SmartScreen; Phase 6.3.1 §7 transient `PermissionError` | Unsigned bundles trigger SmartScreen block warnings on clean machines and AV real-time locks on SQLite/temp files | Use `--onedir` installer (avoid `--onefile` temp extraction), add Windows version/manifest/icon metadata, and Authenticode-sign release binaries | Build/signing pipeline + metadata | **No** |
| **GAP-09** | **MEDIUM** | Export save dialogs default to `Path.cwd()` / relative filename | `analytics_dialog.py` L1279; `dialogs.py` L220 | When launched from `Program Files` or `System32` shortcut, Save dialogs open in non-writable system folders by default | Default save dialogs to `QStandardPaths.DocumentsLocation` / user home directory cleanly | **Yes** (2 UI lines) | **No** |
| **GAP-10** | **MEDIUM** | Missing Windows GUI cooperative Stop & unbounded backup accumulation | `scraper_runner.py` L212 (`supports_graceful_stop = False`); `backup_manager.py` L90–146; `data/state/backups/` (`765` files) | Long full/gap scans cannot be cancelled safely from GUI; unbounded backups consume disk (`test_v2_migration_and_recovery.py` also pollutes `data/state/backups/`) | Optional post-Phase-6 stop-token file/IPC if GUI Stop desired; add configurable backup retention cap & fix test fixture `BACKUPS_DIR` isolation | **Yes** | **Low** (retention must never prune active/latest backup) |
| **GAP-11** | **MEDIUM** | Optional Playwright Chromium (~400+ MB) external download requirement | `url_resolver.py` L141, L181 (`%LOCALAPPDATA%\ms-playwright`) | Clean machines fail indirect URL resolution (`cp.failed_ids`) unless `playwright install chromium` ran separately; `--no-sandbox` flag hardcoded | Document/expose optional Playwright Chromium installer check or clean post-install helper; avoid bloating core app installer with mandatory Chromium | Optional helper / docs | **No** |
| **GAP-12** | **LOW** | Missing schema-downgrade guard in `TrackingDatabase._init_db()` | `tracking_db.py` L346–368 (`if version < CURRENT_SCHEMA_VERSION:`) | Rolling back to an older app binary against a newer schema DB would proceed without a clear version-mismatch error | Add `elif version > CURRENT_SCHEMA_VERSION: raise DatabaseMigrationError(...)` | **Yes** (2 lines) | **Prevents corruption on rollback** |
| **GAP-13** | **LOW** | Workspace legacy clutter (`=`, root `extractor.log`, `.session`, `seen_messages.json`) & stale docs | Root listing; `.gitignore` (misses `*.oslock`, `opened_links.sqlite3*`); `docs/INSTALLATION.md`, `README.md` | Confuses operators & packaging scripts; docs omit Link Manager setup & cite obsolete test counts (`201` / `105` vs actual `717`) | Archive/clean dev-only clutter on release branch & update `.gitignore` + `docs/` in Phase 7 packaging | Docs / VCS hygiene only | **No** (preserve legacy copies until verified safe) |
| **GAP-14** | **INFO** | Browser discovery/preferences safe under standard privileges | `browser_service.py` L190–260; `preferences_service.py` L126–133 | Confirms no UAC elevation, no browser profile/cookie harvesting, and no silent fallback needed during packaging | Retain read-only discovery & `ConfiguredBrowserLauncher` design intact | **No** | **No** |

---

## 8. Recommended Deployment Architecture (Windows 11)

1. **Install vs. Data Directory Separation:**
   - **Application Install Dir (Read-Only):** `%LOCALAPPDATA%\Programs\UdemyLinkManager\` (per-user no-UAC default) or `C:\Program Files\UdemyLinkManager\` containing PyInstaller `--onedir` binaries (`UdemyLinkManager.exe`, `_internal/` with Python `3.12`, `PySide6-Essentials` Qt6 DLLs + `platforms\qwindows.dll`, `telethon`, `python-dotenv`, VC++ runtime).
   - **Per-User Mutable AppData Dir (`UDEMY_DATA_DIR` overrideable, default `%LOCALAPPDATA%\UdemyLinkManager\`):**
     - `config\.env` (API credentials, loaded via explicit `dotenv_path`)
     - `sessions\udemy_session.session`
     - `data\urls\{udemy_links.txt, latest_run_links.txt}`
     - `data\checkpoints\{seen_messages.json, seen_messages_backup.json}`
     - `data\state\{opened_links.sqlite3, opened_links.lock, opened_links.oslock, backups\}`
     - `data\.extractor.lock`
     - `logs\extractor.log` (rotating)
     - `backups\<timestamp>_<label>\`
   - **Optional Portable Mode:** Activated only when an explicit adjacent marker file (`portable.flag` or `--portable`) sits beside `UdemyLinkManager.exe` in a user-writable directory, writing to `<ExeDir>\data\`.
2. **Process & Scraper Invocation Architecture:**
   - Package either dual executables (`UdemyLinkManager.exe` + `UdemyScraper.exe`) OR single-binary subcommand dispatch (`UdemyLinkManager.exe --run-scraper [args]` inspected at process entry *before* Qt/GUI initialization and `InstanceLock`), eliminating the `sys.executable + main.py` blocker while keeping identical `.extractor.lock` mutual exclusion.
3. **Distribution Channel:**
   - **Primary:** Signed Windows Inno Setup (`.exe`) installer wrapping the PyInstaller `--onedir` payload (with Start Menu/Desktop shortcuts, running-instance `InstanceLock`/mutex check before upgrade, optional VC++ Redist check, and optional post-install Telegram onboarding / Playwright Chromium setup).
   - **Secondary:** Clean `--onedir` Portable ZIP (`portable.flag` enabled), excluding `tests/`, `.env`, `.session`, logs, and legacy dev files.

---

## 9. Proposed Phase 7 Implementation Sequence (Roadmap — Not Executed Here)

- **Phase 7.2 — Runtime Path Externalization & Config/Logging Hardening:**
  - Introduce unified path/data-dir resolver (`app_dir` vs `%LOCALAPPDATA%\UdemyLinkManager\` vs `--portable`), unify `config/settings.py` + `src/udemy_link_manager/config.py`, fix `TELEGRAM_API_ID` placeholder crash, pass explicit `dotenv_path` to `load_dotenv()`, make `logger.py` lazy/rotating, fix `QFileDialog` default export dir (`DocumentsLocation`), and add schema downgrade guard (`version > CURRENT_SCHEMA_VERSION`).
- **Phase 7.3 — Frozen Scraper Subprocess & Interactive First-Auth Onboarding:**
  - Decouple `ScraperRunner` from `sys.executable + main.py` (companion CLI binary or `--run-scraper` mode), add non-blocking first-time Telegram session setup/terminal flow, and isolate `test_v2_migration_and_recovery.py` backup destination away from repo `data/state/backups/`.
- **Phase 7.4 — Dependency Pinning, Packaging Spec & Windows Installer:**
  - Pin dependency ranges/lockfile, fix `pyproject.toml` `[project.scripts]` / `config/` inclusion, build PyInstaller `--onedir` spec (stripping unused Qt QML/Quick modules), create Inno Setup installer script preserving `%LOCALAPPDATA%` on upgrade/uninstall, and update `build_distributable_zip.py` + `scan_secrets.py`.
- **Phase 7.5 — Clean-VM Smoke Validation, Upgrade/Rollback Test & Release Closure:**
  - Validate cold install on clean Windows 11 sandbox/VM (with & without system Python/Chrome/Playwright), verify existing `data/`/`sessions/` hash-safe migration, verify uninstall preserves user data, update `docs/`, and complete final Phase 7 acceptance audit.

---

## 10. Protected Baseline Opening / Closing Hash Verification

Verified read-only before inspecting repository state (`2026-12-03T12:38:17+05:30`), post-restart (`2026-12-07T08:59:16+05:30`), and at closing after generating this report:

| Protected Baseline | Expected Size (B) | Opening Size (B) | Closing Size (B) | Expected & Verified SHA-256 | Opening | Closing |
|---|---:|---:|---|---|---:|---:|
| `data/urls/udemy_links.txt` | 661,634 | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH** | **MATCH** |
| `data/urls/latest_run_links.txt` | 0 | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH** | **MATCH** |
| `data/checkpoints/seen_messages.json` | 129,853 | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH** | **MATCH** |
| `data/state/opened_links.sqlite3` | 106,496 | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **MATCH** | **MATCH** |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH** | **MATCH** |

---

## 11. Exact Files Inspected (Read-Only)

- **Entry Points & Config:** `main.py`, `open_link_manager.py`, `config/settings.py`, `.env.example`, `.env` *(key names and lengths only; values redacted)*, `.gitignore`, `pyproject.toml`, `requirements.txt`.
- **Scraper Engine (`src/udemy_scraper/`):** `config.py`, `cli.py`, `telegram_client.py`, `file_lock.py`, `logger.py`, `storage.py`, `checkpoint_manager.py`, `scanner.py`, `url_resolver.py`, `backup_manager.py` (plus AST scan across all `16` scraper files).
- **Link Manager (`src/udemy_link_manager/`):** `config.py`, `app.py`, `models.py`, `database/tracking_db.py`, `services/scraper_runner.py`, `services/browser_service.py`, `services/preferences_service.py`, `services/file_watcher.py`, `services/analytics_service.py`, `services/analytics_pdf_export_service.py`, `ui/main_window.py`, `ui/analytics_dialog.py`, `ui/analytics_charts.py`, `ui/dialogs.py`, `ui/scraper_dialog.py`, `workers/opening_worker.py` (plus AST/import scan across all `35` Link Manager files).
- **Maintenance, Docs & Artifacts:** `scripts/maintenance/build_distributable_zip.py`, `scripts/maintenance/scan_secrets.py`, `scripts/maintenance/create_backup.py`, `scripts/maintenance/verify_data_integrity.py`, `docs/INSTALLATION.md`, `docs/CONFIGURATION.md`, `docs/PROJECT_STRUCTURE.md`, `docs/BACKUP_AND_RECOVERY.md`, `sessions/README.md`, `logs/README.md`, `README.md`, `dist/udemy_coupon_scraper_hardened.zip` (metadata/namelist only), `logs/extractor.log` & `extractor.log` (masked secret scan only), and installed Python/PySide6-Essentials package metadata.

---

## 12. Explicit Confirmation of Prohibited Operations Not Performed

Confirmed via read-only execution and `1,181`-file opening vs closing repository snapshot:
- **No** production source edits, **no** test-code edits, **no** configuration or `.env` changes, and **no** database writes or schema migrations occurred.
- **No** real scraper execution, **no** Telegram network connections, **no** real browser launches, and **no** URL openings occurred.
- **No** packages were installed, upgraded, or uninstalled; **no** PyInstaller spec, executable, installer, or ZIP package was built; **no** legacy files or `data/state/backups/` artifacts were deleted.
- **No** CAND-10, CAND-11, Phase 7.2 implementation, or production deployment began, and zero actual secret values or `.session` contents were printed.

---

## 13. Limitations and Unverified Assumptions

1. **No Clean-VM Runtime Test Executed:** Because Phase 7.1 is strictly read-only without building an installer/executable, clean-machine installation without Python installed (e.g., Windows Defender SmartScreen behavior and VC++ Redistributable absence on a stripped Windows 11 VM) is assessed analytically rather than empirically tested.
2. **PyInstaller Binary Size & Hook Parity Unmeasured:** Exact bundled PySide6 `--onedir` size and any PyInstaller hidden-import edge cases (e.g., `zoneinfo` / `tzdata` on Windows if non-UTC IANA zones lack system TZ DB) are unmeasured pending Phase 7.4 build testing.
3. **Playwright `--no-sandbox` / Enterprise Proxy Behavior:** Untested under locked-down corporate proxies or restricted Windows Smart App Control environments because zero network/Playwright browser operations ran.
4. **Git State Unverifiable:** `.git` is absent (`GIT_DIR_EXISTS: False`); change-safety was verified via deterministic pre/post SHA-256 snapshots instead of `git`.

**Deliverable Verification:** Identical copies written to repository root `LINK_MANAGER_PHASE7_1_DEPLOYMENT_REQUIREMENTS_AND_ARCHITECTURE_AUDIT_REPORT.md` and the Antigravity artifact workspace (verified closing size, SHA-256, and byte equality in closing check).
