# PHASE 7.2 — RUNTIME PATH EXTERNALIZATION & CONFIG/LOGGING HARDENING REPORT

**Project:** Udemy Coupon Scraper + Telegram Link Manager  
**Repository:** `<REPO_ROOT>`  
**Phase:** 7.2 — Runtime Path Externalization & Config/Logging Hardening  
**Execution Environment:** Windows 11, Python `3.12.10`, PySide6-Essentials `6.12.0`, pytest `9.2.0`  
**Git Metadata:** `.git` directory is absent (`GIT_DIR_EXISTS: False`); branch/commit/worktree state cannot be verified via Git. Integrity was verified via deterministic `1,182`-file opening and closing SHA-256 snapshots.  

---

## 1. Executive Summary and Verdict

### **VERDICT: PASS**

Phase 7.2 runtime path externalization, configuration/credential hardening, lazy rotating secret-redacting logging, Qt Documents export defaults, and SQLite schema-downgrade protection have been implemented cleanly within authorized scope and verified without mutating any protected production file.

Key outcomes:
- Established a dependency-free, CWD-independent shared path resolver (`udemy_common.paths`) distinguishing `APP_ROOT` (install/source root), `BUNDLE_ROOT` (`_MEIPASS` / app root), `USER_DATA_ROOT` (`%LOCALAPPDATA%\UdemyLinkManager`), `PORTABLE_ROOT` (via explicit `portable.flag`), and `UDEMY_DATA_DIR` override.
- Unified runtime path consumption across `config/settings.py`, `udemy_scraper` (`config.py`, `file_lock.py`, `backup_manager.py`, `logger.py`), and `udemy_link_manager` (`config.py`, `tracking_db.py`, `scraper_runner.py`, `app.py`).
- Fixed `TELEGRAM_API_ID` placeholder import crashes, replaced CWD-dependent `load_dotenv()` with explicit path loading (`override=False`), and converted `udemy_scraper.logger` (plus `udemy_link_manager` app logging) to lazy rotating bounded logging with regex + live-env secret/phone/OTP redaction.
- Switched export/save dialogs (`AnalyticsDashboardDialog`, `ExportDialog`) to `QStandardPaths.DocumentsLocation` defaults (ignoring CWD) while preserving explicit destinations and export formats.
- Added strict read-only SQLite pre-check (`?mode=ro&immutable=1` when no `-wal`) rejecting schema versions `> CURRENT_SCHEMA_VERSION` (`2`) before any WAL/header/table mutation, plus isolated test-runner backup/log paths (`765` files in `data/state/backups/` unchanged).
- Executed full regression (`732/732` passing in final run, exit `0`), offline entry smoke checks (`main.py --test`, `open_link_manager.py --test`, exit `0`), and security scan (`scan_secrets.py`, `0` findings across `347` files and `121` ZIP entries).
- **Phase 7.3 and deployment work were NOT started.**

---

## 2. Opening Preservation Checkpoint

Verified read-only on `2026-12-07T09:08:51.511881+05:30` before any modifications:
- **Repository Root Confirmed:** `<REPO_ROOT>` (`TOTAL_NON_CACHE_FILES: 1,182`, `GIT_DIR_EXISTS: False`).
- **Existing Phase 7.1 Artifacts Identified:** `LINK_MANAGER_PHASE7_1_DEPLOYMENT_REQUIREMENTS_AND_ARCHITECTURE_AUDIT_REPORT.md` in repo root and artifact workspace; helper snapshot/scripts confined to artifact `scratch/`.

| Protected Production Baseline | Expected Size (B) | Opening Size (B) | Opening SHA-256 | Opening Status |
|---|---:|---:|---|---|
| `data/urls/udemy_links.txt` | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH** |
| `data/urls/latest_run_links.txt` | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH** |
| `data/checkpoints/seen_messages.json` | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH** |
| `data/state/opened_links.sqlite3` | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **MATCH** |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH** |

---

## 3. Architecture and Data-Root Precedence

### 3.1 Root Separation (`RuntimePaths`)
`resolve_runtime_paths()` in `src/udemy_common/paths.py` uses Python standard library only (`os`, `sys`, `pathlib`, `dataclasses`) — importing zero GUI (`PySide6`) or Telegram (`telethon`) modules and making zero calls to `Path.cwd()`.

| Symbol | Role | Resolution Rule |
|---|---|---|
| `APP_ROOT` / `PROJECT_ROOT` | Read-only application or source root | In frozen builds: `Path(sys.executable).parent`; in editable checkout: repo root (`pyproject.toml` + `main.py` + `src/`); in non-source Python installs: `Path(sys.executable).parent`. |
| `BUNDLE_ROOT` | Bundled read-only resources | `Path(sys._MEIPASS)` when frozen, otherwise `APP_ROOT`. |
| `USER_DATA_ROOT` | Default per-user writable root (installed mode) | Windows: `%LOCALAPPDATA%\UdemyLinkManager` (safe fallback `%USERPROFILE%` / `HOME` / temp if stripped); POSIX: `$XDG_DATA_HOME/UdemyLinkManager` or `~/.local/share/UdemyLinkManager`. |
| `PORTABLE_ROOT` | Opt-in self-contained portable root | Always `APP_ROOT` (keeps identical `data/`, `sessions/`, `logs/`, `backups/`, `.env` layout next to executable when portable marker is present). |
| `DATA_ROOT` | Active writable data root | Selected deterministically by precedence order below; **no directories or DBs are created on module import**. |

### 3.2 Authoritative Data-Root Precedence (Highest to Lowest)
1. **Explicit Environment Variable (`UDEMY_DATA_DIR` -> `mode="env_override"`):** Used whenever set and non-whitespace. Relative values are anchored to `APP_ROOT`, never `CWD`. Invalid values (regular file, whitespace-only) raise `PathConfigurationError` loudly instead of falling back.
2. **Explicit Portable Marker (`APP_ROOT / "portable.flag"` or `UDEMY_APP_MODE=portable` -> `mode="portable"`):** Resolves `DATA_ROOT = PORTABLE_ROOT`. Never silently switches to `USER_DATA_ROOT` if `PORTABLE_ROOT` is read-only.
   - *Design choice rationale (`portable.flag` over `--portable`):* Desktop GUI shortcuts and `QProcess`-launched scraper subprocesses reliably share a persistent adjacent `portable.flag` without brittle CLI argument propagation across subprocesses or accidental split-database launches if a user omits `--portable` on a later launch.
3. **Installed / Frozen Mode (`frozen=True`, `not is_source_checkout`, protected OS/site-packages dir, or `UDEMY_APP_MODE=installed` -> `mode="installed"`):** Resolves `DATA_ROOT = USER_DATA_ROOT` (`%LOCALAPPDATA%\UdemyLinkManager`), guaranteeing `Program Files` and `_MEI*` temp folders are never written to.
4. **Source-Development Checkout (`mode="source_dev"`):** When running non-frozen from an editable repo checkout outside OS/site-packages locations, resolves `DATA_ROOT = APP_ROOT` to preserve existing developer workflow and existing production data without creating a second empty DB.

### 3.3 Configuration & `.env` Precedence
- `UDEMY_ENV_FILE` (if set and non-whitespace; relative values anchored to `DATA_ROOT`) overrides `.env` file path; otherwise `ENV_FILE = DATA_ROOT / ".env"`.
- Loaded explicitly via `load_env_explicit(ENV_FILE, override=False)`: process/OS environment variables **always take precedence** over `.env` values, and `CWD` is never consulted.

### 3.4 Consumer Audit & Remaining Path Assumptions
- **Unified resolver used by every intended consumer:** Confirmed across `config/settings.py`, `src/udemy_scraper/config.py`, `src/udemy_scraper/file_lock.py`, `src/udemy_scraper/backup_manager.py`, `src/udemy_scraper/logger.py`, `src/udemy_scraper/cli.py`, `src/udemy_scraper/telegram_client.py`, `src/udemy_link_manager/config.py`, `src/udemy_link_manager/app.py`, `src/udemy_link_manager/database/tracking_db.py`, `src/udemy_link_manager/services/link_loader.py`, `src/udemy_link_manager/services/file_watcher.py`, and `src/udemy_link_manager/services/scraper_runner.py` (lock file unified via `SCRAPER_LOCK_FILE`).
- **Remaining intentional / out-of-scope path references:**
  - `src/udemy_link_manager/services/scraper_runner.py` L30 (`DEFAULT_SCRAPER_ENTRY_SCRIPT: Path = APP_ROOT / "main.py"`): intentionally unchanged because frozen subprocess / `--run-scraper` dispatch belongs to excluded Phase 7.3.
  - Legacy maintenance/utility CLI fallbacks in dev scripts (`scripts/utilities/open_links.py` L37 `PROJECT_ROOT / "udemy_links.txt"`, `scripts/diagnostics/inspect_telegram_buttons.py` L80 `_root / "udemy_session"`, `scripts/maintenance/verify_data_integrity.py` L99 `backups/2026-10-31_144734`): checked only as optional dev fallbacks after resolved `OUTPUT_FILE`/`SESSION_NAME`. Zero `Path.cwd()`, `os.getcwd()`, bare `load_dotenv()`, `basicConfig()`, or unrotated `FileHandler` calls remain in `src/` or `config/`.

---

## 4. Files Changed and Reasons

### Added Files (`6` during Phase 7.2 + this report)
| File | Purpose |
|---|---|
| `src/udemy_common/__init__.py` | Shared package exports for runtime paths, env config, and logging utilities. |
| `src/udemy_common/paths.py` | Unified `RuntimePaths` resolver (`APP_ROOT`/`USER_DATA_ROOT`/`PORTABLE_ROOT`) and opt-in `copy_data_root_non_destructive()`. |
| `src/udemy_common/env_config.py` | Explicit CWD-independent `load_env_explicit()`, non-crashing API ID/hash parsers, and strict runtime credential validation. |
| `src/udemy_common/logging_utils.py` | Lazy `LazyRotatingFileHandler`, idempotent `configure_rotating_logger()`, and secret/OTP/phone redaction filters/formatters. |
| `src/udemy_link_manager/ui/export_helpers.py` | Resolves default export directory via `QStandardPaths.DocumentsLocation` (Home fallback, never CWD). |
| `tests/test_phase7_2_runtime_paths_config_logging.py` | Comprehensive Phase 7.2 test suite covering all 20 required verification scenarios. |

### Modified Files (`17`)
| File | Reason |
|---|---|
| `config/settings.py` | Replaced bare `load_dotenv()`, root-coupled data paths, and import-time `int(TELEGRAM_API_ID)` with `resolve_runtime_paths()`, explicit `.env` loading, and safe lazy credential parsing. |
| `config/__init__.py` | Re-exported new path/env constants and `LATEST_RUN_OUTPUT_FILE` / `SCRAPER_BACKUPS_DIR` / `TelegramConfigurationError`. |
| `src/udemy_scraper/config.py` | Re-exported added configuration/runtime symbols from `config.settings`. |
| `src/udemy_scraper/logger.py` | Replaced import-time `basicConfig(FileHandler)` with `_LazyLoggerProxy` and bounded idempotent `setup_logging()`. |
| `src/udemy_scraper/cli.py` | Validated Telegram credentials via `validate_telegram_credentials()` before runs and initialized `setup_logging()` lazily for real scans (bypassed cleanly on `--test`/`--help`). |
| `src/udemy_scraper/telegram_client.py` | Validated credentials upfront inside `connect()` prior to creating `sessions/` or constructing `TelegramClient`. |
| `src/udemy_scraper/file_lock.py` | Ensured `path.parent.mkdir(parents=True, exist_ok=True)` inside `acquire_lock()` for clean data roots. |
| `src/udemy_scraper/backup_manager.py` | Routed default scraper backups to `SCRAPER_BACKUPS_DIR` (`DATA_ROOT / "backups"`). |
| `src/udemy_link_manager/config.py` | Derived all mutable Link Manager paths (`DATA_DIR`, DB, locks, URLs, backups, logs) from `resolve_runtime_paths()`. |
| `src/udemy_link_manager/database/__init__.py` | Exported `DatabaseSchemaDowngradeError`. |
| `src/udemy_link_manager/database/tracking_db.py` | Added read-only schema-downgrade pre-check (`DatabaseSchemaDowngradeError` across `_init_db()`, `migrate_to_v2()`, and `restore_database()`) and isolated custom DB backup defaults away from production `BACKUPS_DIR`. |
| `src/udemy_link_manager/services/scraper_runner.py` | Unified `DEFAULT_SCRAPER_LOCK_FILE` with `SCRAPER_LOCK_FILE` (`DATA_ROOT / ".extractor.lock"`). |
| `src/udemy_link_manager/ui/analytics_dialog.py` | Switched `_prompt_save_destination()` default start path from `Path.cwd()` to `default_export_file_path()` (`DocumentsLocation`). |
| `src/udemy_link_manager/ui/dialogs.py` | Switched `ExportDialog._do_export()` start path from bare relative filename to `default_export_file_path()` (`DocumentsLocation`). |
| `src/udemy_link_manager/ui/main_window.py` | Added `DocumentsLocation` fallback in `_browse_custom_file()` when archive dir does not yet exist. |
| `src/udemy_link_manager/app.py` | Configured lazy rotating secret-redacting logger for `udemy_link_manager` on `run_app()` and closed managed handlers cleanly on shutdown. |
| `tests/conftest.py` | Extended autouse `isolate_production_data` to isolate `LOG_FILE`, `LOCK_FILE`, `BACKUPS_DIR`, `SCRAPER_BACKUPS_DIR`, `LINK_MANAGER_LOG_FILE`, and `SESSION_NAME`, and clean up log handlers in teardown. |

---

## 5. Task Implementation Details (7.2.1 – 7.2.7)

- **Task 7.2.1 & 7.2.2 (Path Resolver & Cross-App Consistency):** Implemented `RuntimePaths` + `resolve_runtime_paths()` (`src/udemy_common/paths.py`) and updated both `config/settings.py` and `src/udemy_link_manager/config.py`. Confirmed `ScraperRunner` default lock file matches scraper `LOCK_FILE`, `backup_manager` uses `SCRAPER_BACKUPS_DIR`, and `TrackingDatabase.backup_database()` uses `self.db_path.parent / "backups"` for non-default custom/test databases unless `BACKUPS_DIR` is explicitly overridden.
- **Task 7.2.3 (API ID Placeholder Handling):** `parse_telegram_api_id()` and `parse_telegram_api_hash()` (`src/udemy_common/env_config.py`) store `(0, reason)` / `("", reason)` cleanly on import even with `.env.example` placeholder strings (`your_telegram_api_id_here`), allowing `cli.py --test` / `--help` and non-Telegram imports to succeed without `ValueError`. Both `cli.main()` and `telegram_client.connect()` enforce strict positive-integer & non-placeholder validation via `validate_telegram_credentials()`, raising `TelegramConfigurationError` (`SystemExit` in CLI) without echoing any credential string.
- **Task 7.2.4 (Explicit `.env` Resolution):** Replaced bare `load_dotenv()` with `load_env_explicit(ENV_FILE, override=False)`, loading only the resolved `DATA_ROOT / ".env"` (or `UDEMY_ENV_FILE`) when present as a regular file while ignoring decoy `.env` files in `CWD`.
- **Task 7.2.5 (Lazy, Rotating Secret-Redacting Logging):** `src/udemy_scraper/logger.py` exports `_LazyLoggerProxy`, deferring handler creation (`delay=True`, `LazyRotatingFileHandler`, `maxBytes=5 MiB`, `backupCount=5`) until `setup_logging()` or first log emission. Idempotent handler management avoids duplicates on repeated initialization. `SecretRedactingFilter` + `RedactingFormatter` + safe `handleError` override prevent raw credential, bot token, OTP/login code, phone number, or stack-frame leaks even when log destinations fail (`PermissionError`/`FileNotFoundError`).
- **Task 7.2.6 (Export Dialog Defaults):** Added `src/udemy_link_manager/ui/export_helpers.py` (`QStandardPaths.DocumentsLocation` -> `HomeLocation` -> `Path.home()`, never `Path.cwd()`). Updated both `AnalyticsDashboardDialog._prompt_save_destination()` (CSV ZIP, JSON, PDF) and `ExportDialog._do_export()` (TXT, CSV). Verified explicit user-chosen paths remain unaltered.
- **Task 7.2.7 (SQLite Schema Downgrade Guard):** Added `DatabaseSchemaDowngradeError(DatabaseMigrationError)` in `tracking_db.py`. `_inspect_existing_schema_version_ro()` inspects `schema_meta` using a read-only SQLite URI (`?mode=ro&immutable=1` when no `-wal` exists, `?mode=ro` otherwise) **prior to opening read-write or issuing `PRAGMA journal_mode=WAL`**. Further guarded inside `_init_db()`, `migrate_to_v2()`, and `restore_database()`, ensuring newer-schema databases (`version > 2`) remain bit-for-bit untouched with zero WAL sidecars created.

---

## 6. Data Migration Safety and Compatibility Analysis

- **Zero Automatic Migration / Zero Silent Creation:** Starting in installed/override/portable mode does not copy `data/`, `sessions/`, `.env`, or `opened_links.sqlite3` automatically from another root, and module imports create zero directories or empty databases.
- **Opt-In Verification Helper (`copy_data_root_non_destructive()` in `src/udemy_common/paths.py`):**
  1. Validates distinct existing source directory and refuses to run if active `.extractor.lock` or `opened_links.oslock` locks exist on source or destination (`DataMigrationError`).
  2. Enumerates known mutable runtime artifacts (`udemy_links.txt`, `latest_run_links.txt`, `seen_messages*.json`, `opened_links.sqlite3*`, `sessions/*.session`, `.env`, and optional backups/logs).
  3. Checks for destination conflicts up front; refuses overwrites unless `overwrite_existing=True` (`FileExistsError`).
  4. Copies via `shutil.copy2`, **never deleting or modifying source files**, compares exact byte sizes and SHA-256 checksums for every copied file, and runs read-only `PRAGMA integrity_check` on standalone copied SQLite databases.
- **Recommended Manual Upgrade / Migration Procedure:** Stop Link Manager and Scraper completely -> verify no locks held -> invoke `copy_data_root_non_destructive(old_root, new_root)` -> confirm `report.verified is True` -> retain `old_root` intact as cold backup.

---

## 7. Tests Executed and Exact Results

| Run | Command | Result Summary | Exit Code | Notes |
|---|---|---|---:|---|
| 1 (Focused initial) | `py -3.12 -m pytest tests/test_phase7_2_runtime_paths_config_logging.py tests/test_link_manager/test_v2_migration_and_recovery.py tests/test_security.py tests/test_link_manager/test_analytics_export_ui.py -v` | 55 passed, 5 failed (out of 60) | 1 | Caught stripped-env `Path.home()` crash, `handleError` raw line leak, `+1` phone KV regex order, `code=NNNNNN` pattern, and WAL `mode=ro` sidecar creation. |
| 2 (Focused post-fix) | Same focused command (`... -v`) | **60 passed**, 0 failed, 0 skipped | **0** | Verified fixes cleanly across all 60 focused tests. |
| 3 (Full initial) | `py -3.12 -m pytest tests/ -v` | 731 passed, 1 failed (out of 732; `283.78s`) | 1 | Pre-existing Phase 6.4 timing sensitivity in `test_phase6_4_end_to_end_workflow.py::test_scenario_d_failures_secrets_large_output_and_post_failure_recovery` (`stdout` flush after `stderr` under load evicted `[stderr] FAILING_NOW` from 400-line deque). |
| 4 (Phase 6.4 standalone) | `py -3.12 -m pytest tests/test_link_manager/test_phase6_4_end_to_end_workflow.py -v` | **5 passed**, 0 failed (`3.29s`) | **0** | Confirmed `test_scenario_d` passes cleanly outside heavy suite load. |
| 5 (Offline smoke) | `py -3.12 main.py --test` and `py -3.12 open_link_manager.py --test` | **25 self-tests passed**; **GUI offline test OK** | **0 / 0** | Zero network calls, zero production DB mutation. |
| 6 (Full final regression) | `py -3.12 -m pytest tests/ -v` | **732 passed**, 0 failed, 0 skipped (`284.92s`) | **0** | Includes all 15 parameterized cases in `test_phase7_2_runtime_paths_config_logging.py` + all 717 pre-existing tests. |
| 7 (Closing audit + security scan) | Inline verification + `scan_secrets.run_all_scans()` | `0` secret findings across `347` repo files and `121` ZIP entries; 5/5 baselines matched | **0** | `data/state/backups/` count remained `765` (test isolation verified). |

*Note:* The temporary failure tests ran zero live scraper runs, zero Telegram connections, zero real browsers, and zero package changes.

---

## 8. Closing Preservation Checkpoint

Verified read-only on `2026-12-07T09:32:31.221724+05:30` after all edits and test executions completed:

| Protected Production Baseline | Expected Size (B) | Closing Size (B) | Closing SHA-256 | Matches Expected & Opening |
|---|---:|---:|---|---|
| `data/urls/udemy_links.txt` | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH** |
| `data/urls/latest_run_links.txt` | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH** |
| `data/checkpoints/seen_messages.json` | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH** |
| `data/state/opened_links.sqlite3` | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **MATCH** |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH** |

- **Repository Snapshot Diff (`OLD_COUNT: 1182` -> `CUR_COUNT: 1188` prior to report write; `+1` with this report):** Zero files deleted (`REMOVED_COUNT: 0`), `17` modified files listed in Section 4, `6` added source/test files listed in Section 4 + this report.
- **Test-Generated Artifacts:** All test temporary files (`sqlite3`, logs, checkpoints, mock `.env`, mock backups) were written strictly under OS/pytest temporary directories (`%TEMP%\pytest-of-...`, `mkdtemp`) or cleaned up on test exit. Repository `data/state/backups/` remained strictly at `765` files.

---

## 9. Known Limitations and Unresolved Issues

1. **Frozen Scraper Dispatch Deferred to Phase 7.3:** `ScraperRunner` still references `DEFAULT_SCRAPER_ENTRY_SCRIPT = APP_ROOT / "main.py"` and `sys.executable`; supporting bundled/frozen execution (`--run-scraper` or companion binary) and first-time interactive Telegram login without `closeWriteChannel()` blocking remain Phase 7.3 deliverables.
2. **Legacy Utility Fallback Paths:** Non-production CLI utilities (`scripts/utilities/open_links.py`, `scripts/diagnostics/inspect_telegram_buttons.py`, `scripts/maintenance/verify_data_integrity.py`) retain read-only legacy fallback probes alongside `OUTPUT_FILE`/`SESSION_NAME` for developer backward compatibility.
3. **Pre-existing Intermittent Phase 6.4 Log-Window Timing Sensitivity:** Under heavy CPU load during full-suite execution (Run 3), pre-existing `test_scenario_d_failures_secrets_large_output_and_post_failure_recovery` hit a 400-line deque eviction ordering difference between buffered `stdout` flush at exit and `stderr` delivery; it passed cleanly in standalone verification (Run 4) and in the final full suite run (`732/732`, Run 6).
4. **Git Metadata Absent:** Because `.git` does not exist in this workspace, VCS history checks were substituted with pre/post full-repository SHA-256 file snapshots.

---

## 10. Scope Boundary Confirmation

Confirmed strictly **NOT STARTED**:
- No Phase 7.3 work (frozen scraper subprocess dispatch, `--run-scraper`, companion `.exe`, interactive Telegram first-auth onboarding).
- No PyInstaller spec/EXE builds, Inno Setup / WiX installers, distribution ZIP regeneration, code signing, dependency changes, production data migrations, real scraper runs, Telegram connections, or real browser launches.

**STOP CONDITION MET — Waiting for independent review and user instruction before Phase 7.3.**
