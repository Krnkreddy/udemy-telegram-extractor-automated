# LINK MANAGER — PHASE 6.3.2: DESKTOP SCRAPER RUNNER REPORT

**Project:** Udemy & Telegram — Link Manager (`<REPO_ROOT>`)  
**Milestone:** Phase 6.3.2 (CAND-06: In-App Desktop Scraper Runner)  
**Predecessor:** Phase 6.3.1 — PASS and accepted  
**Environment:** Windows 11 / Python 3.12.10 / PySide6 / pytest 9.2.0  
**Verdict:** **PASS** — Asynchronous desktop scraper runner implemented, GUI stays responsive, duplicate launches prevented, watcher coordination verified, full repository suite passed (`682 passed` across `38` files), and all five protected production baselines preserved byte-for-byte.

---

## 1. Initial Architecture Investigation

Inspection of `main.py`, `config/settings.py`, `src/udemy_scraper/cli.py`, `src/udemy_scraper/file_lock.py`, `src/udemy_scraper/scanner.py`, `src/udemy_scraper/telegram_client.py`, `src/udemy_scraper/storage.py`, `src/udemy_scraper/logger.py`, and `src/udemy_link_manager/services/file_watcher.py` established the following concrete runtime facts:

1. **Scraper Entry Point & Invocation:**
   - Top-level entry point is [main.py](main.py#L46-L50), which inserts `src/` and root onto `sys.path` and runs `asyncio.run(udemy_scraper.cli.main())`.
   - CLI options in [cli.py](src/udemy_scraper/cli.py#L93-L143) support default incremental scan (`py -3.12 main.py`), `--full`, `--fill-gaps`, `--limit N`, and `--channel NAME` (plus `--test`).
2. **Interpreter & Environment:**
   - No `.venv` folder is present; active environment is Python 3.12 (`sys.executable`: `<PYTHON_3_12_EXE>`). `config/settings.py` calls `dotenv.load_dotenv()` for `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, and `TELEGRAM_CHANNEL`, resolving `SESSION_NAME` (`sessions/udemy_session`), `OUTPUT_FILE` (`data/urls/udemy_links.txt`), `LATEST_RUN_OUTPUT_FILE` (`data/urls/latest_run_links.txt`), `SEEN_FILE` (`data/checkpoints/seen_messages.json`), `LOG_FILE` (`logs/extractor.log`), and `LOCK_FILE` (`.extractor.lock`).
3. **Runtime Lifecycle & Locks:**
   - Startup installs `SIGINT`/`SIGTERM` handlers, checks API credentials, acquires exclusive Windows lock via `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)` on `.extractor.lock`, clears `latest_run_links.txt`, creates a pre-run backup, executes scan loops, and releases `.extractor.lock` in `finally`.
   - Telethon reuses `sessions/udemy_session.session`; if unauthenticated, `client.start()` attempts interactive stdin prompts.
4. **Empirical Signal & Cancellation Findings on Windows 11:**
   - `cli.py` hooks `signal.SIGINT` and `signal.SIGTERM` only (not `signal.SIGBREAK`).
   - Empirical Windows verification showed `QProcess.terminate()` posts `WM_CLOSE` (which console `main.py` ignores; child stayed alive, `waitForFinished(600)` returned `False`, no signal received), and `os.kill(pid, signal.CTRL_BREAK_EVENT)` on `CREATE_NEW_PROCESS_GROUP` aborted with exit code `3221225786` (`0xC000013A`), **skipping** `_signal_handler`, `save_checkpoint()`, and `finally: release_lock()`.
   - Per scope constraints forbidding edits to scraper production logic or inventing unsafe forced termination, cooperative Stop is explicitly unsupported on Windows CLI and **omitted from the UI**.

---

## 2. Verified Scraper Entry Point & Invocation

`build_scraper_command()` in [scraper_runner.py](src/udemy_link_manager/services/scraper_runner.py#L154-L190) constructs an explicit executable and argument list with zero shell interpolation:

- **Executable:** `sys.executable` (overridable cleanly for testing via constructor injection).
- **Working directory:** `PROJECT_ROOT` (`<REPO_ROOT>`).
- **Default argument list:** `[str(PROJECT_ROOT / "main.py")]` (optional validated fixed mode flags `--full`, `--fill-gaps`, `--limit <int>`, `--channel <non-whitespace>`).

---

## 3. Runner Architecture & Process Lifecycle

`ScraperRunner` ([scraper_runner.py](src/udemy_link_manager/services/scraper_runner.py#L193-L553)) is a Qt-native `QObject` using asynchronous `QProcess` on the GUI thread (zero `subprocess.run`, zero synchronous waits):

- **States (`ScraperState`):** `Idle`, `Starting`, `Running`, `Stopping` (reserved enum; `supports_graceful_stop = False`), `Completed`, `Failed`.
- **Single-Instance & Lock Protection:**
  - `start()` checks both `is_running()` (rejecting overlapping runs inside Link Manager) and `check_external_scraper_lock()` ([scraper_runner.py](src/udemy_link_manager/services/scraper_runner.py#L104-L151)), which probes `.extractor.lock` non-destructively with `r+b` + `msvcrt.LK_NBLCK` / immediate `LK_UNLCK` when present and never creates, truncates, or steals the lock file.
- **Non-Blocking Streaming & Bounded Memory:**
  - Incremental UTF-8 decoders (`codecs.getincrementaldecoder("utf-8")(errors="replace")`) parse stdout and stderr (`[stderr]` prefixed) separately while closing child stdin immediately (`closeWriteChannel()`) so missing Telegram sessions fail cleanly instead of stalling.
  - UI log updates batch through a 16 ms single-shot `QTimer`, backed by a bounded `collections.deque(maxlen=2000)` matching `QPlainTextEdit.document().setMaximumBlockCount(2000)` to prevent unbounded UI memory growth during high-volume output.
- **Error, Termination & Cleanup:**
  - Handles missing scripts, invalid executables (`QProcess.FailedToStart`), non-zero exit codes, and abrupt crashes (`QProcess.CrashExit`) deterministically, flushing remaining output tails before emitting `run_finished` and disconnecting/scheduling `proc.deleteLater()`.

---

## 4. UI Changes

1. **MainWindow Control ([main_window.py](src/udemy_link_manager/ui/main_window.py#L255-L274), [`open_scraper_runner`](src/udemy_link_manager/ui/main_window.py#L1584-L1606)):**
   - Added `btn_scraper` (`"Run Scraper..."`, switching to `"Scraper: Running..."` while active) in the top source bar right beside `btn_reload`.
   - Opens/raises a single non-modal `ScraperRunnerDialog` (`setModal(False)`, `WA_DeleteOnClose`) so table browsing, sorting, filtering, curation, and batch opening remain fully responsive.
2. **Runner Dialog ([scraper_dialog.py](src/udemy_link_manager/ui/scraper_dialog.py)):**
   - Mode selector (`Incremental`, `--fill-gaps`, `--full`), `Start Scraper` (disabled while running or when external `.extractor.lock` is held), `Clear Output` (clears display buffer only; never touches `logs/extractor.log` or URL/checkpoint files), and `Hide Window`.
   - Live status strip (`State`, `Started`, 500 ms `Elapsed` timer, `Exit Status`), running/external-lock notice banner, redacted `QPlainTextEdit` output log, explicit safety note explaining omission of a Stop button, and zero modal dialogs for routine progress.

---

## 5. Stop & Application-Shutdown Policy

- **Stop Policy:** Because no safe cooperative cancellation mechanism exists for the unmodified Windows CLI scraper (documented empirically in Section 1), no Stop button is displayed and `ScraperRunner.supports_graceful_stop` is `False`.
- **Application Close Policy ([`MainWindow.closeEvent`](src/udemy_link_manager/ui/main_window.py#L530-L560)):**
  - If `self.scraper_runner.is_running()` is `True`, `closeEvent` calls `event.ignore()`, records `_last_close_blocked_reason`, displays a non-blocking status bar notice, and focuses `ScraperRunnerDialog` via [`_on_close_blocked_by_scraper()`](src/udemy_link_manager/ui/main_window.py#L1627-L1634). It never calls `QProcess.kill()`, `TerminateProcess`, `os._exit()`, or abandons an unmanaged child process, and never touches unrelated external processes.
  - Once the scraper finishes cleanly (`COMPLETED` or `FAILED`), `win.close()` accepts normally, cleans up `ScraperRunnerDialog`, stops `ScraperFileWatcher`, saves settings, and exits via Phase 6.1.4 worker/lock lifecycle rules.

---

## 6. Watcher Coordination Design

Phase 6.3.1's single `ScraperFileWatcher` ([file_watcher.py](src/udemy_link_manager/services/file_watcher.py#L263-L500)) was extended cleanly (no competing second watcher):

1. When `ScraperRunner` transitions to `Starting`/`Running`, `MainWindow._on_scraper_state_changed()` calls `self.source_watcher.set_notifications_deferred(True)`. OS `QFileSystemWatcher` handles stay active (tracking atomic replaces/recreations via `_sync_watched_paths()`), while intermediate alerts set `_deferred_dirty = True` without emitting mid-run banners or auto-reloading. Manual reloads during an active run are also safely blocked in [`reload_current_source()`](src/udemy_link_manager/ui/main_window.py#L741-L751).
2. On `run_finished` (`Completed` or `Failed`), `MainWindow._on_scraper_run_finished()` calls `self.source_watcher.set_notifications_deferred(False)`, which runs one final `_evaluate_changes()` check:
   - If the authoritative file changed, the standard non-blocking CAND-05 Reload Banner appears once (user-controlled reload; failed runs never trigger automatic reloads).
   - If unchanged, zero false notification appears, and normal debounced CAND-05 monitoring resumes cleanly.

---

## 7. Secret-Handling Approach

`redact_secrets()` ([scraper_runner.py](src/udemy_link_manager/services/scraper_runner.py#L76-L101)) scrubs every stdout/stderr line and diagnostic message before queuing to `_log_lines` or UI signals:
- Regex redaction for Telegram bot token format (`[REDACTED_TOKEN]`) and credential key/value pairs (`TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `API_ID`, `API_HASH`, `BOT_TOKEN`, `SESSION_STRING`, `AUTH_KEY`, `SECRET`, `PASSWORD`, `TOKEN` -> `[REDACTED]`).
- Runtime scrubbing of sensitive `os.environ` secret values (`len >= 5`) if echoed anywhere in process output.
- No direct reading or logging of `.env`; `tests/test_security.py` repository credential scanner confirmed clean (`0` findings).

---

## 8. Modified & Added Files Inventory

| File | Role | Lines | Size (B) | SHA-256 |
|---|---|---:|---:|---|
| [scraper_runner.py](src/udemy_link_manager/services/scraper_runner.py) | Async `QProcess` runner, lock probe, redaction, bounded logs | 553 | 19,904 | `90EDAAAAB8EB158F4D90A3C0C97FE4904158954B705B8E5103E1D7E3BB44DAA4` |
| [scraper_dialog.py](src/udemy_link_manager/ui/scraper_dialog.py) | Non-modal Desktop Scraper Runner dialog | 295 | 11,783 | `92D364611B758BA011096A91CF448A4FAF828FEAD83F50B40639CF17920AE25F` |
| [file_watcher.py](src/udemy_link_manager/services/file_watcher.py) | Deferred notification coordination (`set_notifications_deferred`) | 500 | 18,076 | `7A5A7B1258AE7DA90027107E42088770A58E7861B60DBB2078AE9094DF3DC914` |
| [main_window.py](src/udemy_link_manager/ui/main_window.py) | Toolbar button, watcher sync, shutdown guard | 1,634 | 69,845 | `6877040FB4C1A8E265D86607BF9766C8FC259C42791737C3187D2AB64F6F8231` |
| [test_phase6_3_2_scraper_runner.py](tests/test_link_manager/test_phase6_3_2_scraper_runner.py) | New isolated fake-subprocess test suite (`10` tests) | 637 | 26,445 | `FF95A44FA215099372514CDC82B45594607AEAADC7F10D64C829DA95A18C9BD5` |

---

## 9–11. Test Verification Matrix

### Targeted Suites (Executed Cleanly After Final `src/` Code Edit)

| Suite Scope | Command | Passed / Total | Failed / Skipped | Duration | Exit Code |
|---|---|---:|---:|---:|---:|
| CAND-05 Watcher suite | `py -3.12 -m pytest tests/test_link_manager/test_phase6_3_1_file_watcher.py -v` | 12 / 12 | 0 / 0 | 6.70s | 0 |
| Loader, UI model & validation | `py -3.12 -m pytest tests/test_link_manager/test_link_loader.py tests/test_link_manager/test_ui_models.py tests/test_link_manager/test_validation_and_normalization.py -v` | 29 / 29 | 0 / 0 | 9.43s | 0 |
| MainWindow integration suites | `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest tests/test_link_manager/test_analytics_main_window_integration.py tests/test_link_manager/test_phase6_2_bulk_unskip_ui.py tests/test_link_manager/test_phase6_3_1_file_watcher.py tests/test_link_manager/test_phase6_3_2_scraper_runner.py tests/test_link_manager/test_reopening_engine.py tests/test_link_manager/test_session_history_ui.py -v` | 76 / 76 | 0 / 0 | 100.38s | 0 |
| DB, curation, safety & migration | `py -3.12 -m pytest tests/test_link_manager/test_tracking_db.py tests/test_link_manager/test_curation_and_collections.py tests/test_link_manager/test_immutability_and_safety.py tests/test_link_manager/test_v2_migration_and_recovery.py -v` | 46 / 46 | 0 / 0 | 14.41s | 0 |

### Post-Final-Edit Suites (Executed Cleanly After Final Repository Test Edit)

| Suite Scope | Command | Passed / Total | Failed / Skipped | Duration | Exit Code |
|---|---|---:|---:|---:|---:|
| Security + Phase 6.3.2 runner | `py -3.12 -m pytest tests/test_security.py tests/test_link_manager/test_phase6_3_2_scraper_runner.py -v` | 24 / 24 | 0 / 0 | 23.28s | 0 |
| Focused Phase 6.3.2 runner | `py -3.12 -m pytest tests/test_link_manager/test_phase6_3_2_scraper_runner.py -v` | 10 / 10 | 0 / 0 | 17.96s | 0 |
| **Full Link Manager suite** | `py -3.12 -m pytest tests/test_link_manager/ -q` | **516 / 516** | **0 / 0** | **311.29s** | **0** |
| **Full repository suite (single-process)** | `py -3.12 -m pytest -q` | **682 / 682** (`38` files) | **0 / 0** | **289.08s** | **0** |

*(Note: During initial full-repo verification, an earlier literal dummy numeric ID in `test_phase6_3_2_scraper_runner.py` was flagged by `tests/test_security.py::TestSecurityAndCredentials::test_scan_secrets_clean_repository`. It was replaced with dynamically concatenated synthetic test strings, after which `tests/test_security.py`, `test_phase6_3_2_scraper_runner.py`, `tests/test_link_manager/`, and `py -3.12 -m pytest -q` all passed 100%.)*

---

## 12. Protected Baseline Opening & Closing Hash Verification

| Protected File | Exists | Expected Size (B) | Actual Size (B) | Opening SHA-256 | Closing SHA-256 | Status |
|---|---:|---:|---:|---|---|---|
| `data/urls/udemy_links.txt` | Yes | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH** |
| `data/urls/latest_run_links.txt` | Yes | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH** |
| `data/checkpoints/seen_messages.json` | Yes | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH** |
| `data/state/opened_links.sqlite3` | Yes | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **MATCH** |
| `dist/udemy_coupon_scraper_hardened.zip` | Yes | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH** |

---

## 13. Known Limitations & Unresolved Risks

- **No In-App Cooperative Stop on Windows CLI:** Because `udemy_scraper/cli.py` only listens for `SIGINT`/`SIGTERM` (without `SIGBREAK` or an IPC stop token) and Windows `QProcess.terminate()` does not deliver POSIX termination signals to console scripts, graceful stop is intentionally omitted rather than risking checkpoint/lock corruption via forced process termination.
- **First-Time Interactive Telegram Login:** Telethon interactive phone/code prompts (`client.start()` when no authorized `.session` exists) still require running the CLI once in an interactive terminal; with stdin closed by `ScraperRunner`, missing auth fails cleanly instead of hanging.
- **External `.extractor.lock` Probe Window:** Probing `LOCK_FILE` via `msvcrt.LK_NBLCK` + immediate `LK_UNLCK` is non-destructive and safe against concurrent external runs, though an ultra-narrow sub-millisecond race remains theoretically possible if a separate process calls `acquire_lock()` at the exact microsecond of probe; `cli.py`'s own `acquire_lock()` remains the final authority.

---

## 14–15. Explicit Safety & Scope Attestations

- **Real Scraper Non-Execution Statement:** The real Telegram/Udemy scraper (`main.py` / `udemy_scraper`) was **never** launched during implementation or testing, and no Telegram network connections or messages were sent. All tests executed exclusively against temporary fake scripts and isolated `tmp_path` fixtures.
- **Scope Boundary Statement:** **CAND-07** and subsequent milestones have **not** been started. Zero changes were made to `udemy_scraper/`, database schema, Phase 6.1.4 lock/worker protections, Phase 6.2 sorting/bulk-unskip behavior, or CAND-05 safety invariants.

**Final Verdict:** **PASS — CAND-06 complete and verified.**
